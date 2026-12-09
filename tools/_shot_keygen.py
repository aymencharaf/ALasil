"""Capture offscreen screenshots of ALASIL_KeyGen (initial + result states)."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "/usr/share/fonts/truetype/dejavu")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ALASIL ACTIV"))
ROOT = Path(__file__).resolve().parents[1]  # repo root

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import keygen  # noqa: E402

app = QApplication(sys.argv)

# --- state 1: initial window
win = keygen.KeyGenWindow()
win.resize(640, 520)
win.show()
app.processEvents()
os.makedirs(ROOT / "_shots", exist_ok=True)
p1 = str(ROOT / "_shots" / "keygen_initial.png")
win.grab().save(p1)

# --- state 2: result panel filled (SAFE: temp folder, non-blocking dialogs)
tmp = Path(tempfile.mkdtemp(prefix="keygen_shot_"))
keygen.app_folder = lambda: tmp


class FakeMB:
    Yes = QMessageBox.Yes
    No = QMessageBox.No

    @staticmethod
    def question(*_a, **_k):
        return QMessageBox.Yes

    @staticmethod
    def information(*_a, **_k):
        pass

    @staticmethod
    def critical(*_a, **_k):
        pass

    @staticmethod
    def warning(*_a, **_k):
        pass


keygen.QMessageBox = FakeMB
win.do_generate()
win.resize(640, 760)
app.processEvents()
p2 = str(ROOT / "_shots" / "keygen_result.png")
win.grab().save(p2)

print("saved:", p1, p2)
print("tmp folder (sample key, not the real one):", tmp)
