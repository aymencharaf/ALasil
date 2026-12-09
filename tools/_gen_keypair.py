#!/usr/bin/env python3
"""Generate the ALASIL Ed25519 keypair: encrypted PEM + password file (mode 600).

Refuses to overwrite an existing key unless FORCE=1.
Prints the raw-32-byte public key, standard base64 (same format as
license.py _PUBLIC_KEYS_B64 and license_public.txt).
"""
import base64
import os
import pathlib
import secrets
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

ROOT = pathlib.Path(__file__).resolve().parents[1]  # repo root (this file lives in tools/)
KEY = ROOT / "ALASIL ACTIV" / "license_private.pem"
PASS = ROOT / "ALASIL ACTIV" / "license_private.pem.pass"

if KEY.exists() and "FORCE" not in os.environ:
    sys.exit(f"refusing to overwrite {KEY} (set FORCE=1 to replace)")

#28 chars, unambiguous alphabet (no 0/O/1/l/I), + strong symbols
ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789%_+-=@#"
password = "".join(secrets.choice(ALPHABET) for _ in range(28))

key = ed25519.Ed25519PrivateKey.generate()
pem = key.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.BestAvailableEncryption(password.encode("utf-8")),
)
KEY.write_bytes(pem)
os.chmod(KEY, 0o600)
PASS.write_text(password + "\n", encoding="utf-8")
os.chmod(PASS, 0o600)

pub = key.public_key().public_bytes(
    serialization.Encoding.Raw, serialization.PublicFormat.Raw
)
print(base64.b64encode(pub).decode("ascii"))
print(f"wrote {KEY} and {PASS} (mode 600)")
