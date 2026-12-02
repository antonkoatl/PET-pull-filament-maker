"""Exercise compiled motor firmware in uCsim. No USB or hardware access.
Writes only motor-sim.cmd, motor-sim.log, and motor-sim.json beside this file.
"""
from pathlib import Path
import hashlib
import json
import re
import subprocess

ROOT = Path(__file__).resolve().parent.parent
SIM = Path(r"C:\Program Files\SDCC\bin\ucsim_stm8.exe")
RATES = [0, 25, 50, 75, 100, 125, 200, 250, 333, 400, 500,
         750, 1000, 1250, 1500, 1750, 2000, 2250, 2500,
         3000, 4000, 5000, 6000, 7500, 10000]


def main():
    map_text = (ROOT / "heater.map").read_text(encoding="utf-8")
    symbols = {name: int(address, 16) for address, name in re.findall(
        r"^\s*([0-9a-fA-F]{8})\s+(_\w+)\s+main\s*$", map_text, re.M)}
    for name in ("_motor_speed_index", "_motor_steps_per_second", "_heater",
                 "_pwm_compare", "_display_value", "_frame_count", "_motor_timer_isr"):
        if name not in symbols:
            raise AssertionError(f"Missing linker symbol: {name}")

    def byte(address):
        return f"rom[0x{address:x}]"

    def word(address):
        return f"({byte(address)}*256+{byte(address + 1)})"

    fields = {
        "index": byte(symbols["_motor_speed_index"]),
        "rate": word(symbols["_motor_steps_per_second"]),
        "display": word(symbols["_display_value"]),
        **{f"segment_{i}": byte(symbols["_display_segments"] + i) for i in range(4)},
        "frames": word(symbols["_frame_count"]),
        "heater_percent": byte(symbols["_heater"]),
        "pwm_compare": word(symbols["_pwm_compare"]),
        "tim1_cr1": byte(0x5250), "tim1_ier": byte(0x5254),
        "tim1_psc": word(0x5260), "tim1_arr": word(0x5262),
        "tim2_cr1": byte(0x5300), "tim2_ier": byte(0x5303),
        "tim2_ccer1": byte(0x530A), "tim2_psc": byte(0x530E),
        "tim2_arr": word(0x530F), "tim2_ccr1": word(0x5311),
        "pd_odr": byte(0x500F), "pd_ddr": byte(0x5011),
        "clock_enable": byte(0x50C7),
    }
    commands = ["set memory rom 0x500b 0xff", "step 120 ms"]
    expected = []

    def snapshot(label, index):
        marker = 900000 + len(expected)
        expected.append((marker, label, index))
        commands.append(f"expression /d {marker}")
        commands.extend(f"expression /d {expr}" for expr in fields.values())

    def press(value):
        commands.extend([f"set memory rom 0x500b 0x{value:02x}", "step 120 ms",
                         "set memory rom 0x500b 0xff", "step 120 ms"])

    snapshot("boot", 0)
    press(0xDF)
    snapshot("motor_mode", 0)
    for index in range(1, len(RATES)):
        press(0xEF)
        snapshot(f"up_{RATES[index]}", index)
    press(0xEF)
    snapshot("upper_saturation", len(RATES) - 1)
    # Use synchronous stepping. Bare run lets a file console interrupt execution.
    # Absolute CPU timestamps include both main-loop and ISR execution.
    commands.append("break rom w 0x500f")
    for _ in range(13):
        commands.extend(["step 1000000", "state",
                         "expression /d 990000", "expression /d rom[0x500f]"])
    commands.append("delete 1")
    for index in range(len(RATES) - 2, -1, -1):
        press(0xF7)
        snapshot(f"down_{RATES[index]}", index)
    press(0xF7)
    snapshot("lower_saturation", 0)
    commands.extend(["step 120 ms"])
    snapshot("stopped_after_wait", 0)
    commands.extend(["info hardware itc", "quit"])
    (ROOT / "motor-sim.cmd").write_text("\n".join(commands) + "\n", encoding="ascii")
    log_path = ROOT / "motor-sim.log"
    with log_path.open("w", encoding="utf-8") as stream:
        completed = subprocess.run(
            [str(SIM), "-t", "S103", "-X", "16M", "-b", "-q", "-c",
             "motor-sim.cmd", "heater.ihx"], cwd=ROOT, stdout=stream,
            stderr=subprocess.STDOUT, timeout=120)
    text = log_path.read_text(encoding="utf-8")
    numbers = [int(line) for line in text.splitlines() if re.fullmatch(r"-?\d+", line)]
    results = []
    failures = []
    assertions = 0

    def check(condition, message):
        nonlocal assertions
        assertions += 1
        if not condition:
            failures.append(message)

    check(completed.returncode == 0, f"Simulator exited {completed.returncode}")
    for marker, label, index in expected:
        try:
            pos = numbers.index(marker)
            values = numbers[pos + 1:pos + 1 + len(fields)]
            if len(values) != len(fields) or any(v >= 900000 for v in values):
                raise ValueError("Truncated snapshot")
        except ValueError as exc:
            failures.append(f"{label}: missing or incomplete snapshot: {exc}")
            continue
        result = dict(zip(fields, values))
        result["label"] = label
        results.append(result)
        rate = RATES[index]
        check(result["index"] == index, f"{label}: speed index {result['index']} != {index}")
        check(result["rate"] == rate, f"{label}: rate {result['rate']} != {rate}")
        check(result["display"] == rate, f"{label}: display {result['display']} != {rate}")
        digits = [0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F]
        segments = [digits[int(d)] for d in f"{rate:04d}"]
        if label == "boot":
            segments[0] = 0x74
        elif rate < 1000:
            segments[0] = 0x50  # r, distinct from digit 5
        elif rate == 10000:
            segments = [0, 0x06, 0xBF, 0x3F]  # 10.0 thousand STEP/s
        check([result[f"segment_{i}"] for i in range(4)] == segments,
              f"{label}: wrong display segments")
        check(result["tim1_psc"] == 15, f"{label}: TIM1 prescaler is not 15")
        check(bool(result["tim1_cr1"] & 1) == bool(rate), f"{label}: TIM1 CEN")
        check(bool(result["tim1_ier"] & 1) == bool(rate), f"{label}: TIM1 UIE")
        if rate:
            ticks = (500000 + rate // 2) // rate
            check(result["tim1_arr"] == ticks - 1,
                  f"{label}: ARR {result['tim1_arr']} != {ticks - 1}")
        else:
            check(result["pd_odr"] & 4 == 0, f"{label}: STEP not low at stop")
        check(result["heater_percent"] == result["pwm_compare"] == 0,
              f"{label}: heater diagnostic changed from off")
        check(result["tim2_ccer1"] == result["tim2_ccr1"] == 0,
              f"{label}: heater peripheral is not off")
        # uCsim 0.8.15 reads TIM2 CR1 as 0x01 after firmware writes 0x81.
        # Check CEN and preserve the observed boot value rather than testing ARPE.
        check(result["tim2_cr1"] & 1 and result["tim2_cr1"] == results[0]["tim2_cr1"]
              and result["tim2_ier"] == 0 and result["tim2_psc"] == 0
              and result["tim2_arr"] == 15999,
              f"{label}: TIM2 configuration changed")
        check(result["pd_odr"] & 0x18 == 0, f"{label}: DIR or heater GPIO high")
        check(result["pd_ddr"] & 0x1C == 0x1C, f"{label}: motor/heater GPIO direction")
        check(result["clock_enable"] & 0xB0 == 0xB0, f"{label}: timer clock disabled")
    check(len(results) == len(expected), "Not all UI snapshots were captured")
    check(len(results) > 1 and results[-1]["frames"] > results[0]["frames"],
          "Main-loop display refresh did not progress")
    register_ui_passed = not failures
    edge_timestamps = [int(value) for value in re.findall(
        r'Total time since last reset=[^\r\n]*\((\d+) clks\)', text)]
    edge_clocks = [b - a for a, b in zip(edge_timestamps, edge_timestamps[1:])]
    edge_values = [numbers[i + 1] & 4 for i, value in enumerate(numbers[:-1])
                   if value == 990000]
    check(len(edge_clocks) == 12, f"Captured {len(edge_clocks)} rather than 12 edge intervals")
    check(len(edge_values) == 13, f"Captured {len(edge_values)} rather than 13 STEP states")
    check(all(a != b for a, b in zip(edge_values, edge_values[1:])),
          "Consecutive PD_ODR writes did not toggle STEP")
    check(bool(edge_clocks) and all(abs(value - 800) <= 16 for value in edge_clocks),
          f"10000 steps/s edge intervals differ from 800 clocks: {edge_clocks}")
    report = {
        "passed": not failures, "register_ui_passed": register_ui_passed,
        "absolute_timing_passed": bool(edge_clocks) and len(edge_clocks) == 12
                                   and all(abs(value - 800) <= 16 for value in edge_clocks),
        "assertions": assertions, "failures": failures,
        "simulator": str(SIM), "cpu": "S103", "clock_hz": 16000000,
        "image_sha256": hashlib.sha256((ROOT / "heater.ihx").read_bytes()).hexdigest(),
        "binary_sha256": hashlib.sha256((ROOT / "heater.bin").read_bytes()).hexdigest(),
        "edge_timestamps_clocks": edge_timestamps,
        "symbols": symbols, "snapshots": results,
        "edge_intervals_clocks": edge_clocks,
        "edge_intervals_us": [value / 16 for value in edge_clocks],
        "step_states": edge_values, "hardware_accessed": False,
        "limitations": ["Display numeric diagnostic checked; TM1637 wire bytes not decoded.",
                        "uCsim reads TIM2 CR1 as 0x01 after firmware writes 0x81; CEN and boot baseline checked.",
                        "Absolute IRQ timing discrepancy remains unresolved; simulator model is suspected, not proven.",
                        "Simulator timing does not measure physical HSI accuracy or driver limits."]
    }
    (ROOT / "motor-sim.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in
                      ("passed", "register_ui_passed", "absolute_timing_passed", "assertions",
                       "failures", "edge_intervals_us")}, indent=2))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
