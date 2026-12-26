"""Fail-closed client-bundle hygiene checks (stdlib only, no secret output).

Used by the client PyInstaller spec on Analysis TOCs and by the Windows build
script on the collected directory. This does NOT inspect/decrypt PYZ contents
or certify Windows execution: module exclusions + Analysis checks are separate.
"""
from pathlib import Path
import re
import sys

_PRIVATE_MATERIAL = re.compile(
    rb'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----\s+'
    rb'[A-Za-z0-9+/=]{20,}'
)


def forbidden_name(name):
    value = str(name).replace('\\', '/').lower()
    parts = value.split('/')
    filename = parts[-1]
    return (any(p in {'alasil activ', '.alasil_vendor', 'tests', 'fixtures', '.git',
                       '_stubs', '_shots', '__pycache__'} for p in parts)
            or 'license_gen' in value or 'ed25519_private' in value
            or filename in {'license.json', '.env', 'activation_log.txt'}
            or filename.endswith(('.db', '.db-wal', '.db-shm', '.key', '.pass'))
            or (filename.endswith('.pem') and 'private' in filename))


def _has_private_material(path):
    # Inspect bundled input bytes, not just extensions. Public certs and library
    # implementations of private-key APIs are not actual private-key material.
    tail = b''
    with Path(path).open('rb') as stream:
        while True:
            block = stream.read(1024 * 1024)
            if not block:
                return False
            data = tail + block
            if _PRIVATE_MATERIAL.search(data):
                return True
            tail = data[-256:]


def assert_client_entries(entries):
    for entry in entries:
        dest, source = str(entry[0]), str(entry[1])
        if forbidden_name(dest) or forbidden_name(source):
            raise RuntimeError('Client bundle rejected: vendor/test/customer data entry')
        if Path(source).is_file() and _has_private_material(source):
            raise RuntimeError('Client bundle rejected: private-key material')


def check_directory(root):
    root = Path(root)
    if not root.is_dir():
        raise RuntimeError('Client bundle directory missing')
    entries = [(str(p.relative_to(root)), str(p), 'DATA')
               for p in root.rglob('*') if p.is_file()]
    assert_client_entries(entries)
    return len(entries)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python tools/release_guard.py <client-dist-directory>')
    try:
        count = check_directory(sys.argv[1])
    except (OSError, RuntimeError):
        raise SystemExit('FAIL: client-bundle hygiene (details intentionally redacted)')
    print(f'PASS: client-bundle hygiene, {count} files checked; not a runtime certification')
