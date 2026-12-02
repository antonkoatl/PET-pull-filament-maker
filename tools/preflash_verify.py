"""Read and verify the installed image before updating the flash guard."""
from pathlib import Path
import hashlib
import json
from stm8_link import STM8Link

root = Path(__file__).resolve().parent.parent
previous = root / 'backups' / '20261130-104314-008879'
report = json.loads((previous / 'flash-report.json').read_text())
reference = (previous / 'flash-readback.bin').read_bytes()
assert report['verified'] and hashlib.sha256(reference).hexdigest() == report['sha256']
image = (root / 'heater.bin').read_bytes()
assert hashlib.sha256(image).hexdigest() == 'c0c8c30e81780eec17f36fcc32b25865b3605c8e975f47049f93f6df6adcb7a1'
link = STM8Link()
try:
    link.enter()
    actual = link.read(0x8000, 8192)
    assert actual == link.read(0x8000, 8192), 'Unstable Flash read'
    assert actual == reference, 'Target differs from last verified Flash'
    print(json.dumps({'installed_sha256': hashlib.sha256(actual).hexdigest(),
                      'matches_previous_readback': True,
                      'new_binary_sha256': hashlib.sha256(image).hexdigest(),
                      'flash_written': False}, indent=2))
finally:
    link.reset()
    link.close()
