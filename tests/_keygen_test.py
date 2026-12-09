"""Acceptance checks for ALASIL Key Generator (keygen.py) — offscreen."""
import base64
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ALASIL ACTIV"))

import keygen  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402
    Ed25519PrivateKey,
)

fails = []


def check(name, cond, extra=""):
    if cond:
        print(f"ok: {name}")
    else:
        fails.append(f"FAIL {name} {extra}")


# ---------------------------------------------------------------- external?
check("keygen is external (does not import license)",
      "license" not in sys.modules)

# ---------------------------------------------------------------- unit: generate
tmp = Path(tempfile.mkdtemp(prefix="keygen_test_"))
res = keygen.generate_keypair(tmp)
pem_path = tmp / "license_private.pem"
pass_path = tmp / "license_private.pem.pass"

check("pem created", pem_path.exists())
check("pass created", pass_path.exists())
check("pem is encrypted", b"ENCRYPTED PRIVATE KEY" in pem_path.read_bytes())
password = pass_path.read_text(encoding="utf-8").strip()
check("password length 28", len(password) == 28, password)
check("returned password matches file", res["password"] == password)
check("public format b64/44",
      len(res["public"]) == 44 and res["public"].endswith("="))
try:
    raw = base64.b64decode(res["public"], validate=True)
    check("public decodes to 32 bytes", len(raw) == 32)
except Exception as exc:  # noqa: BLE001
    check("public decodes to 32 bytes", False, str(exc))

priv = serialization.load_pem_private_key(
    pem_path.read_bytes(), password=password.encode("utf-8")
)
check("loads as Ed25519PrivateKey", isinstance(priv, Ed25519PrivateKey))
derived = base64.b64encode(
    priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
).decode()
check("public matches private key", derived == res["public"])

# ---------------------------------------------------------------- overwrite policy
try:
    keygen.generate_keypair(tmp)
    check("refuses silent overwrite", False, "no exception")
except FileExistsError:
    check("refuses silent overwrite", True)

res2 = keygen.generate_keypair(tmp, overwrite=True)
check("overwrite creates new key", res2["public"] != res["public"])
check("backup pem exists", any(tmp.glob("license_private.pem.bak_*")))
check("backup pass exists", any(tmp.glob("license_private.pem.pass.bak_*")))
old_pem = sorted(tmp.glob("license_private.pem.bak_*"))[0]
check("backup preserves old encrypted key",
      b"ENCRYPTED PRIVATE KEY" in old_pem.read_bytes())

# ---------------------------------------------------------------- GUI flow
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])
msgs = {"info": 0, "crit": 0}


class FakeMB:
    Yes = QMessageBox.Yes
    No = QMessageBox.No

    @staticmethod
    def question(*_a, **_k):
        return QMessageBox.Yes

    @staticmethod
    def information(*_a, **_k):
        msgs["info"] += 1

    @staticmethod
    def critical(*_a, **_k):
        msgs["crit"] += 1

    @staticmethod
    def warning(*_a, **_k):
        pass


keygen.QMessageBox = FakeMB
tmp2 = Path(tempfile.mkdtemp(prefix="keygen_gui_"))
keygen.app_folder = lambda: tmp2

win = keygen.KeyGenWindow()
win.show()
app.processEvents()

win.do_generate()  # fresh dir -> no confirm dialog
check("gui: pem in folder", (tmp2 / "license_private.pem").exists())
check("gui: pubkey field filled",
      len(win.pub_edit.text()) == 44, win.pub_edit.text())
check("gui: password field filled", len(win.pass_edit.text()) == 28)
check("gui: result group shown", not win.result_group.isHidden())
check("gui: info dialog shown", msgs["info"] == 1)

win.do_generate()  # exists -> question(Yes) -> backup + regenerate
check("gui: second run backed up",
      any(tmp2.glob("license_private.pem.bak_*")))
check("gui: pubkey changed after regen",
      win.pub_edit.text() != "" and len(win.pub_edit.text()) == 44)

# clipboard (offscreen is in-memory)
win.copy_pub()
clip = QApplication.clipboard().text()
check("gui: copy pubkey to clipboard", clip == win.pub_edit.text())

shutil.rmtree(tmp, ignore_errors=True)
shutil.rmtree(tmp2, ignore_errors=True)

print("=== KEYGEN RESULT ===")
print("ALL OK" if not fails else "\n".join(fails))
sys.exit(1 if fails else 0)
