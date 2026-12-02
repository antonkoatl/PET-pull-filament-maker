"""Validate Intel HEX/BIN and execute the compiled controller on STM8 uCsim.
No USB access and no target writes.
"""
from pathlib import Path
import hashlib
import json
import re
import subprocess

ROOT = Path(__file__).resolve().parent.parent
SIM = Path(r'C:\Program Files\SDCC\bin\ucsim_stm8.exe')
image = (ROOT / 'heater.bin').read_bytes()
assert 4 <= len(image) <= 8192 and image[0] == 0x82
seen = {}
eof = False
for line in (ROOT / 'heater.ihx').read_text(encoding='ascii').splitlines():
    assert not eof and line.startswith(':')
    raw = bytes.fromhex(line[1:])
    assert len(raw) == raw[0] + 5 and sum(raw) % 256 == 0
    address = int.from_bytes(raw[1:3], 'big')
    if raw[3] == 0:
        for offset, value in enumerate(raw[4:-1]):
            addr = address + offset
            assert 0x8000 <= addr <= 0x9FFF
            assert addr not in seen or seen[addr] == value
            assert image[addr - 0x8000] == value
            seen[addr] = value
    else:
        assert raw[3] == 1 and raw[0] == 0
        eof = True
assert eof and seen and len(image) == max(seen) - 0x8000 + 1

map_text = (ROOT / 'control_test.map').read_text()
match = re.search(r'^\s*([0-9A-Fa-f]{8})\s+_tests_done\b', map_text, re.M)
assert match, 'Test end symbol is missing'
commands = ROOT / 'test-sim.cmd'
commands.write_text(f'run 0x8000 0x{int(match[1], 16):x}\ndump rom 0x03f0 0x03f3\nquit\n', encoding='ascii')
log = ROOT / 'test-sim.log'
with log.open('w', encoding='utf-8') as stream:
    completed = subprocess.run([str(SIM), '-t', 'S103', '-b', '-q', '-c', commands.name, 'control_test.ihx'], cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT, timeout=20)
assert completed.returncode == 0
text = log.read_text(encoding='utf-8')
match = re.search(r'0x003f0\s+([0-9a-f]{2})\s+([0-9a-f]{2})\s+([0-9a-f]{2})\s+([0-9a-f]{2})', text, re.I)
assert match, text
result = bytes(int(value, 16) for value in match.groups())
assert result[0] == 0xA5 and result[2] == 0 and result[3] == 0x5A, f'Controller test failed: {result.hex()}'
report = {
    'firmware': 'heater.ihx', 'binary_size': len(image),
    'binary_sha256': hashlib.sha256(image).hexdigest(),
    'intel_hex_checksums_and_bin': True,
    'controller_simulator': 'uCsim STM8S103',
    'controller_assertions_passed': result[1],
    'flashed_to_target': False,
    'physical_pwm_and_heater_tested': False,
}
(ROOT / 'verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(json.dumps(report, indent=2))
