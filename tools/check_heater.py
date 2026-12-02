"""Read-only runtime diagnostics, attaches without resetting the application."""
from pathlib import Path
from datetime import datetime
import json
import re
import time
from stm8_link import STM8Link


_REQUIRED_SYMBOLS = (
    '_tm_ack_mask', '_tm_idle_lines', '_display_value', '_frame_count',
    '_heater', '_buttons_raw', '_pwm_compare',
)


def load_symbols(map_path):
    """Read global RAM symbol addresses from the current SDCC linker map."""
    map_text = Path(map_path).read_text(encoding='utf-8')
    symbols = {name: int(address, 16) for address, name in re.findall(
        r'^\s*([0-9a-fA-F]{8})\s+(_\w+)\s+main\s*$', map_text, re.M)}
    missing = [name for name in _REQUIRED_SYMBOLS if name not in symbols]
    if missing:
        raise ValueError(f'Missing symbols in linker map: {", ".join(missing)}')
    return symbols


def snapshot(link, symbols):
    # Resolve each RAM field from the map instead of relying on stale offsets.
    data_start = min(symbols[name] for name in _REQUIRED_SYMBOLS)
    data_end = max(symbols[name] + size for name, size in (
        ('_tm_ack_mask', 1), ('_tm_idle_lines', 1),
        ('_display_value', 2), ('_frame_count', 2),
        ('_heater', 6), ('_buttons_raw', 1), ('_pwm_compare', 2)))
    data = link.read(data_start, data_end - data_start)

    def byte_at(symbol):
        return data[symbols[symbol] - data_start]

    def word_at(symbol):
        offset = symbols[symbol] - data_start
        return int.from_bytes(data[offset:offset + 2], 'big')

    pd = link.read(0x500F, 5)
    timer = link.read(0x5300, 19)
    heater_offset = symbols['_heater'] - data_start
    return {
        'ack_mask': byte_at('_tm_ack_mask'),
        'idle_lines': byte_at('_tm_idle_lines'),
        'display_value': word_at('_display_value'),
        'frame_count': word_at('_frame_count'),
        'power_percent': data[heater_offset],
        'buttons_armed': data[heater_offset + 1],
        'buttons_raw': byte_at('_buttons_raw'),
        'pwm_compare_variable': word_at('_pwm_compare'),
        'pd4_output_high': bool(pd[0] & 0x10),
        'pd4_configured_output': bool(pd[2] & 0x10),
        'pd4_push_pull': bool(pd[3] & 0x10),
        'timer_running': bool(timer[0] & 1),
        'timer_channel_enabled': bool(timer[10] & 1),
        'timer_arr': int.from_bytes(timer[15:17], 'big'),
        'timer_compare': int.from_bytes(timer[17:19], 'big'),
    }


def main():
    root = Path(__file__).resolve().parent.parent
    symbols = load_symbols(root / 'heater.map')
    link = STM8Link()
    try:
        link.enter(reset_target=False)
        first = snapshot(link, symbols)
        time.sleep(0.35)
        second = snapshot(link, symbols)
    finally:
        link.close()
    report = {
        'time': datetime.now().isoformat(), 'first': first, 'second': second,
        'firmware_running': first['frame_count'] != second['frame_count'],
        'power_is_zero_and_output_low': all(
            s['power_percent'] == 0 and s['timer_compare'] == 0
            and not s['timer_channel_enabled'] and not s['pd4_output_high']
            and s['pd4_configured_output'] for s in (first, second)),
        'display_ack_and_idle_valid': all(
            s['ack_mask'] == 0x7F and s['idle_lines'] == 0xC0
            for s in (first, second)),
    }
    (root / 'runtime-check.json').write_text(
        json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
