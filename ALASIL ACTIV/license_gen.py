#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ALASIL — أداة إصدار رموز التفعيل AL2 (للبائع فقط).

- توقيع Ed25519: المفتاح الخاص حصراً خارج المستودع
  (المسار الافتراضي ~/.alasil_vendor/ed25519_private.pem — يُنشأ بأمان0600).
- المفتاح العام فقط يُضمَّن في license.py (PUBLIC_KEYS).
- الخطط: تجربة / سنوي / سنوات / مدى الحياة — ربط جهاز العميل بـ machine_id.
- لا يُعرض المفتاح الخاص ولا يُنسخ؛ الأداة تُصدَّر كـ ALASIL_License_Gen.
"""

import sys
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QLineEdit, QPushButton, QComboBox,
    QSpinBox, QFormLayout, QVBoxLayout, QHBoxLayout,
)
from PySide6.QtCore import Qt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import license as license_mod  # noqa: E402

VENDOR_DIR = Path.home() / ".alasil_vendor"
VENDOR_KEY = VENDOR_DIR / "ed25519_private.pem"

PLAN_LABELS = [
    ("تجربة", "trial"),
    ("سنوي", "annual"),
    ("سنوات", "multi_year"),
    ("مدى الحياة", "lifetime"),
]


def _load_vendor_key(key_path=None):
    """يقرأ مفتاح البائع من خارج المستودع (لا مفاتيح داخل المستودع)."""
    from cryptography.hazmat.primitives import serialization

    path = Path(key_path) if key_path else VENDOR_KEY
    if not path.exists():
        return None, path
    try:
        key = serialization.load_pem_private_key(
            path.read_bytes(), password=None)
        return key, path
    except Exception:
        return None, path


def ensure_vendor_key(key_path=None):
    """ينشئ مفتاح البائع أول مرة خارج المستودع (0600) ويعيده."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )
    from cryptography.hazmat.primitives import serialization

    key, path = _load_vendor_key(key_path)
    if key is not None:
        return key, path
    # Never replace an unreadable/corrupted vendor key: losing it would make
    # existing registrations unusable. Creation is explicit and exclusive.
    if path.exists():
        raise RuntimeError("ملف مفتاح البائع موجود لكنه غير قابل للقراءة — استعد النسخة الآمنة")
    import os
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    raw = key.private_bytes(serialization.Encoding.PEM,
                            serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key, path


def public_key_b64(key):
    """المفتاح العام (b64url) — يُضمَّن في license.py فقط."""
    import base64

    from cryptography.hazmat.primitives import serialization

    pub = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.urlsafe_b64encode(pub).rstrip(b"=").decode("ascii")


def kid_for_key(key):
    """يرجع kid المفتاح العام المسجَّل المطابق لهذا المفتاح الخاص، أو None.

    يربط الإصدار بالمفتاح الفعلي: الرمز لا يُصدر أبداً باسم kid لا
    يطابق مفتاحه العام المسجَّل في license.PUBLIC_KEYS (§4 تدوير2026).
    """
    if key is None:
        return None
    try:
        pub = public_key_b64(key)
    except Exception:
        return None
    for kid, pub_b64 in license_mod.PUBLIC_KEYS.items():
        if str(pub_b64) == pub:
            return kid
    return None


def expiry_for(plan, years=1, today=None):
    today = today or date.today()
    if plan == "lifetime":
        return None
    if plan == "annual":
        return (today + timedelta(days=365)).isoformat()
    if plan == "multi_year":
        return (today + timedelta(days=365 * max(1, int(years)))).isoformat()
    if plan == "trial":
        return (today + timedelta(days=license_mod.TRIAL_DAYS)).isoformat()
    return None


def issue_token(machine, plan, years=1, licensee="", key_path=None,
                today=None, key=None):
    """يُصدر رمز AL2 موقَّعاً. يُرجع (token, error).

    الـkid يُشتق من المفتاح الفعلي (kid_for_key) — إن لم يكن مفتاح
    العام مسجَّلاً في PUBLIC_KEYS يُمنع الإصدار كلياً.
    """
    import base64
    import json

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    machine = (machine or "").strip().upper()
    if not machine:
        return None, "أدخل معرّف الجهاز (machine id)"
    if plan not in license_mod.PLANS:
        return None, "خطة غير معروفة"
    if key is None:
        key, _ = _load_vendor_key(key_path)
    if not isinstance(key, Ed25519PrivateKey):
        return None, "مفتاح البائع غير موجود — أنشئه أولاً"
    # منع الإصدار غير المطابق: kid = المفتاح المسجَّل لهذا المفتاح حصراً
    kid = kid_for_key(key)
    if not kid:
        return None, ("المفتاح غير مسجَّل في PUBLIC_KEYS — "
                      "سجّل مفتاحه العام في license.py أولاً")

    payload = {
        "fmt": license_mod.FORMAT,
        "kid": kid,
        "plan": plan,
        "device": machine,
        "issued": (today or date.today()).isoformat(),
        "expires": expiry_for(plan, years, today=today),
        "licensee": (licensee or "").strip(),
    }
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")
    signature = key.sign(body)
    token = ".".join([
        license_mod.FORMAT,
        base64.urlsafe_b64encode(body).rstrip(b"=").decode("ascii"),
        base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii"),
    ])
    # تحقق فوري قبل التسليم
    v_payload, status, msg = license_mod.verify_token(
        token, device=machine, today=today)
    if status != "valid":
        return None, f"فشل التحقق بعد الإصدار: {msg}"
    return token, None


class LicenseGenWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ALASIL - إصدار رموز التفعيل (AL2)")
        self.setMinimumWidth(620)

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.machine_edit = QLineEdit()
        self.machine_edit.setPlaceholderText("معرّف جهاز العميل (16 خانة)")
        form.addRow("معرّف الجهاز:", self.machine_edit)

        self.plan_combo = QComboBox()
        for label, _ in PLAN_LABELS:
            self.plan_combo.addItem(label)
        form.addRow("الخطة:", self.plan_combo)

        self.years_spin = QSpinBox()
        self.years_spin.setRange(1, 10)
        self.years_spin.setValue(1)
        self.years_row_label = QLabel("عدد السنوات:")
        form.addRow(self.years_row_label, self.years_spin)

        self.licensee_edit = QLineEdit()
        self.licensee_edit.setPlaceholderText("اسم العميل (اختياري)")
        form.addRow("المرخَّص له:", self.licensee_edit)

        lay.addLayout(form)

        self.out_edit = QLineEdit()
        self.out_edit.setReadOnly(True)
        self.out_edit.setPlaceholderText("رمز AL2 سيظهر هنا")
        lay.addWidget(self.out_edit)

        btns = QHBoxLayout()
        self.gen_btn = QPushButton("إصدار الرمز")
        self.gen_btn.clicked.connect(self.generate)
        btns.addWidget(self.gen_btn)
        self.copy_btn = QPushButton("نسخ")
        self.copy_btn.clicked.connect(self.copy_token)
        btns.addWidget(self.copy_btn)
        lay.addLayout(btns)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        lay.addWidget(self.status_lbl)

        self.plan_combo.currentIndexChanged.connect(self._plan_changed)
        self._plan_changed()
        self._refresh_status()

    def _plan_changed(self):
        is_multi = PLAN_LABELS[self.plan_combo.currentIndex()][1] == "multi_year"
        self.years_spin.setVisible(is_multi)
        self.years_row_label.setVisible(is_multi)

    def _refresh_status(self):
        key, path = _load_vendor_key()
        if key is None:
            self.status_lbl.setText(
                "مفتاح البائع غير موجود. سيُنشأ في: "
                f"{path} (خارج المستودع) عند أول إصدار.")
        else:
            self.status_lbl.setText(f"مفتاح البائع جاهز: {path}")

    def generate(self):
        plan = PLAN_LABELS[self.plan_combo.currentIndex()][1]
        # إنشاء المفتاح عند الحاجة (خارج المستودع فقط)
        try:
            key, path = ensure_vendor_key()
        except (OSError, RuntimeError):
            self.status_lbl.setText("تعذر تجهيز مفتاح البائع — افحص الملف أو استعد نسخته الآمنة")
            return
        token, err = issue_token(
            self.machine_edit.text(), plan,
            years=self.years_spin.value(),
            licensee=self.licensee_edit.text(),
            key=key)
        if err:
            self.status_lbl.setText(f"خطأ: {err}")
            return
        self.out_edit.setText(token)
        self.status_lbl.setText(
            f"تم إصدار الرمز ({path.name}) — انسخه وأرسله للعميل.")

    def copy_token(self):
        QApplication.clipboard().setText(self.out_edit.text())

    # توافق مع الاسم القديم (اختبارات سابقة)
    def copy_key(self):
        self.copy_token()


# توافق: الاسم القديم للنافذة
ActivationKeyWindow = LicenseGenWindow


def _main():
    app = QApplication(sys.argv)
    win = LicenseGenWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    _main()
