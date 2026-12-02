"""One-time update from the verified heater firmware currently on the STM8.
Disconnect the heater's 12 V supply before programming.
Run with --program to write. No mass erase, EEPROM or option-byte writes.
"""
from datetime import datetime
from pathlib import Path
import hashlib
import json
import sys
import time
from stm8_link import STM8Link

ROOT = Path(__file__).resolve().parent.parent
BASELINE_SHA256 = '264fc5cf2beca06e2e4695ec66d219b8ee114530f8005640d4c6be006a12b766'
EXPECTED_OPTIONS = bytes.fromhex('00 00 ff 00 ff 00 ff 00 ff 00 ff')


def firmware():
    image = (ROOT / 'heater.bin').read_bytes()
    if not 4 <= len(image) <= 8192 or image[0] != 0x82:
        raise RuntimeError('Invalid firmware image')
    found = {}
    eof = False
    for line in (ROOT / 'heater.ihx').read_text(encoding='ascii').splitlines():
        if eof or not line.startswith(':'):
            raise RuntimeError('Invalid Intel HEX')
        record = bytes.fromhex(line[1:])
        if len(record) != record[0] + 5 or sum(record) % 256:
            raise RuntimeError('Intel HEX checksum/length error')
        address = int.from_bytes(record[1:3], 'big')
        if record[3] == 0:
            for offset, value in enumerate(record[4:-1]):
                addr = address + offset
                if not 0x8000 <= addr <= 0x9FFF:
                    raise RuntimeError('Firmware address outside application Flash')
                if (addr in found and found[addr] != value) or addr - 0x8000 >= len(image) or image[addr - 0x8000] != value:
                    raise RuntimeError('HEX/BIN mismatch')
                found[addr] = value
        elif record[3] == 1 and record[0] == 0:
            eof = True
        else:
            raise RuntimeError('Unsupported Intel HEX record')
    if not eof or not found or len(image) != max(found) - 0x8000 + 1:
        raise RuntimeError('Incomplete image')
    return image


def main():
    if sys.argv[1:] != ['--program']:
        raise SystemExit('No target access. Disconnect heater 12 V, then use: python flash_heater.py --program')
    image = firmware()
    link = STM8Link()
    unlocked = False
    report = {'verified': False, 'reset_sent': False, 'changed_blocks': []}
    backup = None
    try:
        link.enter()
        snapshots = {}
        for name, address, size in [('flash', 0x8000, 8192), ('eeprom', 0x4000, 640), ('options', 0x4800, 11)]:
            data = link.read(address, size)
            if data != link.read(address, size):
                raise RuntimeError(f'Unstable {name} read')
            snapshots[name] = data
        if hashlib.sha256(snapshots['flash']).hexdigest() != BASELINE_SHA256:
            raise RuntimeError('Target differs from the verified installed heater firmware; nothing was written')
        if snapshots['options'] != EXPECTED_OPTIONS:
            raise RuntimeError('Unexpected option bytes; nothing was written')
        backup = ROOT / 'backups' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        backup.mkdir(parents=True, exist_ok=False)
        manifest = {}
        for name, data in snapshots.items():
            path = backup / (name + '.bin')
            path.write_bytes(data)
            if path.read_bytes() != data:
                raise RuntimeError('Backup verification failed')
            manifest[name] = {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        (backup / 'backup.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        expected = bytearray(snapshots['flash'])
        expected[:len(image)] = image
        (backup / 'expected-flash.bin').write_bytes(expected)
        report['backup'] = str(backup)
        report['firmware_size'] = len(image)
        link.write_reg(0x50C6, 0)
        link.write_reg(0x5062, 0x56)
        link.write_reg(0x5062, 0xAE)
        unlocked = True
        if not link.read(0x505F, 1)[0] & 2:
            raise RuntimeError('Flash unlock failed')
        for offset in range(0, 8192, 64):
            block = bytes(expected[offset:offset + 64])
            if block == snapshots['flash'][offset:offset + 64]:
                continue
            address = 0x8000 + offset
            link.write_reg(0x7F99, link.read(0x7F99, 1)[0] | 8)
            link.write_reg(0x505B, 1)
            link.write_reg(0x505C, 0xFE)
            link.program_block(address, block)
            for _ in range(30):
                time.sleep(0.01)
                status = link.read(0x505F, 1)[0]
                if status & 1:
                    raise RuntimeError(f'Write protection error at 0x{address:04X}')
                if status & 4:
                    break
            else:
                raise RuntimeError('Flash programming timeout')
            if link.read(address, 64) != block:
                raise RuntimeError('Flash block verification failed')
            report['changed_blocks'].append(f'0x{address:04X}')
        actual = link.read(0x8000, 8192)
        if actual != bytes(expected):
            raise RuntimeError('Full Flash verification failed')
        for name, address, size in [('eeprom', 0x4000, 640), ('options', 0x4800, 11)]:
            if link.read(address, size) != snapshots[name]:
                raise RuntimeError(f'{name} changed unexpectedly')
        (backup / 'flash-readback.bin').write_bytes(actual)
        report.update(verified=True, sha256=hashlib.sha256(actual).hexdigest(), eeprom_unchanged=True, options_unchanged=True)
        link.write_reg(0x505F, link.read(0x505F, 1)[0] & ~0x0A)
        unlocked = False
        link.reset()
        report['reset_sent'] = True
    finally:
        if unlocked:
            try:
                link.write_reg(0x505F, link.read(0x505F, 1)[0] & ~0x0A)
            except Exception as exc:
                report['relock_error'] = str(exc)
        link.close()
        if backup is not None:
            (backup / 'flash-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
