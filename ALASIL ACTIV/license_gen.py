import sys
import json
import base64
import re
from pathlib import Path
from datetime import date, timedelta
from getpass import getpass

from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QLineEdit, QPushButton,
    QVBoxLayout, QHBoxLayout, QSpinBox, QComboBox,
    QMessageBox, QInputDialog
)
from PySide6.QtCore import Qt

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

# الوصول إلى license.py في جذر المشروع: نفس خوارزمية machine_id()
# ونفس دالة التحقق — توحيد كامل بين المولّد وبرنامج العميل.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import license as license_mod  # noqa: E402


def app_folder():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def private_key_candidates():
    folder = app_folder()
    return [
        folder / "license_private.pem",
        folder / "ALASIL ACTIV" / "license_private.pem",
        folder.parent / "ALASIL ACTIV" / "license_private.pem",
    ]


def private_key_path():
    for path in private_key_candidates():
        if path.exists():
            return path
    return private_key_candidates()[0]


def key_not_found_message():
    searched = "\n".join(f"• {p}" for p in private_key_candidates())
    return (
        "لم يتم العثور على license_private.pem في أي من:\n"
        f"{searched}\n\n"
        "1) انسخ الملف license_private.pem إلى مجلد البرنامج "
        "بجانب ALASIL_License_Gen.exe ثم أعد التشغيل.\n"
        "2) هذا الملف لا يأتي مع تنزيل GitHub لأسباب أمنية — "
        "احتفظ به في مكان آمن ولا ترسله لعميلك."
    )


def b64url(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


class LicenseGenerator(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ALASIL - Ed25519 License Generator")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)

        title = QLabel("ALASIL License Generator")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size:22px;font-weight:bold;padding:12px")
        layout.addWidget(title)

        layout.addWidget(QLabel("اسم العميل"))
        self.customer = QLineEdit()
        self.customer.setPlaceholderText("Customer name")
        layout.addWidget(self.customer)

        layout.addWidget(QLabel("معرف الجهاز Machine ID"))
        mrow = QHBoxLayout()
        self.machine = QLineEdit()
        self.machine.setPlaceholderText("16 characters, e.g. A1B2C3D4E5F60718")
        mrow.addWidget(self.machine, 1)
        mid_btn = QPushButton("هذا الجهاز")
        mid_btn.setToolTip(
            "ملء Machine ID الخاص بهذا الجهاز — نفس خوارزمية "
            "license.machine_id() المستخدمة في ALASIL POS"
        )
        mid_btn.clicked.connect(self.fill_local_machine)
        mrow.addWidget(mid_btn)
        layout.addLayout(mrow)

        layout.addWidget(QLabel("مدة الترخيص"))
        self.period = QComboBox()
        self.period.addItem("30 يوم", 30)
        self.period.addItem("90 يوم", 90)
        self.period.addItem("365 يوم", 365)
        self.period.addItem("730 يوم", 730)
        self.period.addItem("مدى الحياة", 0)
        self.period.addItem("مدة مخصصة", -1)
        layout.addWidget(self.period)

        self.custom_days = QSpinBox()
        self.custom_days.setRange(1, 36500)
        self.custom_days.setValue(30)
        self.custom_days.setEnabled(False)
        layout.addWidget(self.custom_days)

        self.period.currentIndexChanged.connect(self.period_changed)

        self.generate_button = QPushButton("إنشاء رمز التفعيل")
        self.generate_button.clicked.connect(self.generate)
        layout.addWidget(self.generate_button)

        layout.addWidget(QLabel("رمز التفعيل الناتج"))
        self.output = QLineEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("AL2 token")
        layout.addWidget(self.output)

        layout.addWidget(QLabel("تاريخ انتهاء الترخيص"))
        self.expiry = QLabel("—")
        self.expiry.setStyleSheet("font-weight:bold; color:#1a7f37;")
        layout.addWidget(self.expiry)

        buttons = QHBoxLayout()
        copy_button = QPushButton("نسخ الرمز")
        copy_button.clicked.connect(self.copy_token)
        buttons.addWidget(copy_button)

        clear_button = QPushButton("مسح")
        clear_button.clicked.connect(self.clear)
        buttons.addWidget(clear_button)

        layout.addLayout(buttons)

        self.status = QLabel("يجب إدخال Machine ID الخاص بجهاز العميل.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def period_changed(self):
        self.custom_days.setEnabled(self.period.currentData() == -1)

    def generate(self):
        customer = self.customer.text().strip()
        machine = self.machine.text().strip().upper()

        if not customer:
            QMessageBox.warning(self, "تنبيه", "أدخل اسم العميل.")
            return

        if not re.fullmatch(r"[0-9A-F]{16}", machine):
            QMessageBox.warning(
                self, "تنبيه",
                "أدخل Machine ID صحيحاً مكوناً من 16 خانة Hex."
            )
            return

        days = self.period.currentData()
        if days == -1:
            days = self.custom_days.value()

        path = private_key_path()
        if not path.exists():
            QMessageBox.critical(
                self, "المفتاح الخاص غير موجود",
                key_not_found_message()
            )
            return

        password, ok = QInputDialog.getText(
            self,
            "كلمة مرور المفتاح الخاص",
            "أدخل كلمة مرور license_private.pem:",
            QLineEdit.Password
        )

        if not ok:
            return

        try:
            private_key = serialization.load_pem_private_key(
                path.read_bytes(),
                password=password.encode("utf-8")
            )

            if not isinstance(private_key, Ed25519PrivateKey):
                raise ValueError("المفتاح الخاص ليس Ed25519")

            payload = {
                "v": 2,
                "customer": customer,
                "machine": machine,
                "issued": date.today().isoformat(),
                "days": int(days),
            }

            payload_bytes = json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":")
            ).encode("utf-8")

            signature = private_key.sign(payload_bytes)

            token = (
                "AL2."
                + b64url(payload_bytes)
                + "."
                + b64url(signature)
            )

            # تحقق ذاتي: نفس دالة التحقق المستخدمة في ALASIL POS
            record, error = license_mod.verify_token(token)
            if error:
                raise ValueError(f"فشل التحقق الذاتي بعد الإنشاء: {error}")

            if int(days) == 0:
                self.expiry.setText("مدى الحياة (Lifetime)")
            else:
                exp = date.today() + timedelta(days=int(days))
                self.expiry.setText(exp.isoformat())

            self.output.setText(token)
            QApplication.clipboard().setText(token)
            self.status.setText(
                "تم إنشاء الترخيص والتحقق منه ونسخه إلى الحافظة. "
                f"العميل: {record['customer']} — انتهاء: {record['expiry']}."
            )

            QMessageBox.information(
                self, "نجاح",
                "تم إنشاء رمز التفعيل والتحقق منه ونسخه إلى الحافظة."
            )

        except Exception as exc:
            QMessageBox.critical(
                self, "خطأ",
                "تعذر إنشاء الترخيص.\n"
                "تحقق من كلمة المرور وملف المفتاح الخاص.\n\n"
                + str(exc)
            )

    def fill_local_machine(self):
        self.machine.setText(license_mod.machine_id())
        self.status.setText(
            "تم إدخال Machine ID الخاص بهذا الجهاز "
            "(نفس القيمة التي يعرضها إعدادات ALASIL)."
        )

    def copy_token(self):
        token = self.output.text().strip()
        if not token:
            QMessageBox.warning(self, "تنبيه", "لا يوجد رمز لنسخه.")
            return

        QApplication.clipboard().setText(token)
        QMessageBox.information(self, "نسخ", "تم نسخ الرمز.")

    def clear(self):
        self.customer.clear()
        self.machine.clear()
        self.output.clear()
        self.expiry.setText("—")
        self.status.setText("تم مسح الحقول.")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = LicenseGenerator()
    window.show()
    sys.exit(app.exec())
