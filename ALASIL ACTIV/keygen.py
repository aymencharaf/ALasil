#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ALASIL Key Generator — أداة خارجية مستقلة لتوليد أزواج مفاتيح Ed25519.

تولّد license_private.pem (مشفّر) + license_private.pem.pass بجانب نفسها،
وتعرض المفتاح العام (base64) جاهزاً للنسخ إلى license.py وlicense_public.txt.
مستقلة تماماً: لا تقرأ أي ملفات من المشروع — تعمل من أي مجلد (USB مثلاً).
"""

import base64
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QLineEdit, QPushButton,
    QVBoxLayout, QHBoxLayout, QGroupBox, QMessageBox,
)
from PySide6.QtCore import Qt

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

#28 حرفاً، بلا محارف ملتبسة (0/O/1/l/I)
PASSWORD_ALPHABET = (
    "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789%_+-=@#"
)


def app_folder():
    """مجلد البرنامج: بجانب الـ EXE عند التجميد، أو بجانب السكربت في التطوير."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def generate_keypair(folder, overwrite=False):
    """تولّد زوج مفاتيح Ed25519 مشفّراً داخل folder.

    تعيد dict بالمفاتيح: pem, pass, public, password.
    ترفض الاستبدال ما لم يكن overwrite=True (يُنسخ القديم أولاً إلى .bak_<timestamp>).
    """
    folder = Path(folder)
    key_path = folder / "license_private.pem"
    pass_path = folder / "license_private.pem.pass"

    if key_path.exists() and not overwrite:
        raise FileExistsError(str(key_path))

    if key_path.exists():
        ts = time.strftime("%Y%m%d_%H%M%S")
        key_path.rename(folder / f"license_private.pem.bak_{ts}")
        if pass_path.exists():
            pass_path.rename(folder / f"license_private.pem.pass.bak_{ts}")

    password = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(28))
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password.encode("utf-8")),
    )
    key_path.write_bytes(pem)
    pass_path.write_text(password + "\n", encoding="utf-8")
    for p in (key_path, pass_path):
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass  # Windows لا يدعم POSIX modes

    pub = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return {
        "pem": key_path,
        "pass": pass_path,
        "public": base64.b64encode(pub).decode("ascii"),
        "password": password,
    }


class KeyGenWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ALASIL Key Generator - توليد المفاتيح")
        self.setMinimumWidth(560)
        self._result = None

        lay = QVBoxLayout(self)

        title = QLabel("مولّد مفاتيح ALASIL (Ed25519)")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size:20px;font-weight:bold;padding:10px;")
        lay.addWidget(title)

        warn = QGroupBox("تحذير أمني")
        warn.setStyleSheet("color:#b45309;font-weight:bold;")
        wl = QVBoxLayout(warn)
        wl.addWidget(QLabel(
            "• شغّل هذا البرنامج على جهاز آمن تملكه فقط.\n"
            "• license_private.pem هو هوية النظام: لا ترسله لأحد ولا ترفعه إلى GitHub.\n"
            "• إذا فقدت الملفين لن يمكن إصدار تراخيص جديدة أبداً."
        ))
        lay.addWidget(warn)

        self.gen_btn = QPushButton("توليد زوج مفاتيح جديد")
        self.gen_btn.setMinimumHeight(44)
        self.gen_btn.setStyleSheet(
            "background:#2563eb;color:white;font-size:16px;font-weight:bold;"
            "border:none;border-radius:10px;padding:10px;"
        )
        self.gen_btn.clicked.connect(self.do_generate)
        lay.addWidget(self.gen_btn)

        self.result_group = QGroupBox("النتيجة")
        self.result_group.hide()
        rl = QVBoxLayout(self.result_group)

        rl.addWidget(QLabel("المفتاح العام — الصقه في license.py و license_public.txt:"))
        prow = QHBoxLayout()
        self.pub_edit = QLineEdit()
        self.pub_edit.setReadOnly(True)
        self.pub_edit.setStyleSheet("font-family:monospace;font-size:14px;")
        pub_copy = QPushButton("نسخ")
        pub_copy.clicked.connect(self.copy_pub)
        prow.addWidget(self.pub_edit)
        prow.addWidget(pub_copy)
        rl.addLayout(prow)

        rl.addWidget(QLabel("كلمة المرور (محفوظة أيضاً في license_private.pem.pass):"))
        crow = QHBoxLayout()
        self.pass_edit = QLineEdit()
        self.pass_edit.setReadOnly(True)
        self.pass_edit.setEchoMode(QLineEdit.Password)
        self.pass_edit.setStyleSheet("font-family:monospace;font-size:14px;")
        pass_copy = QPushButton("نسخ")
        pass_copy.clicked.connect(self.copy_pass)
        crow.addWidget(self.pass_edit)
        crow.addWidget(pass_copy)
        rl.addLayout(crow)

        frow = QHBoxLayout()
        self.folder_edit = QLineEdit(str(app_folder()))
        self.folder_edit.setReadOnly(True)
        open_btn = QPushButton("فتح المجلد")
        open_btn.clicked.connect(self.open_folder)
        frow.addWidget(self.folder_edit)
        frow.addWidget(open_btn)
        rl.addLayout(frow)

        rl.addWidget(QLabel(
            "الخطوات التالية:\n"
            "1) حدّث المفتاح العام في license.py (أول عنصر في _PUBLIC_KEYS_B64) وفي license_public.txt.\n"
            "2) أعد بناء ALASIL POS.exe — الـ EXE القديم لا يعرف المفتاح الجديد.\n"
            "3) احتفظ بـ license_private.pem + .pass في مكان آمن (لا نسخة أخرى)."
        ))
        lay.addWidget(self.result_group)

        self.status = QLabel("جاهز.")
        self.status.setStyleSheet("color:#64748b;")
        lay.addWidget(self.status)
        lay.addStretch()

    # ---------------------------------------------------------------- actions
    def do_generate(self):
        folder = Path(app_folder())
        key_path = folder / "license_private.pem"
        overwrite = False
        if key_path.exists():
            ans = QMessageBox.question(
                self,
                "المفتاح موجود",
                "يوجد license_private.pem بجانب البرنامج.\n\n"
                "هل تريد نسخ الملف القديم احتياطياً (.bak) ثم توليد زوج جديد؟\n\n"
                "ملاحظة: التراخيص الصادرة تبقى صالحة فقط إذا أبقيت المفتاح "
                "العام القديم في license.py.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                self.status.setText("أُلغي التوليد — الملف القديم كما هو.")
                return
            overwrite = True

        try:
            res = generate_keypair(folder, overwrite=overwrite)
        except OSError as exc:
            QMessageBox.critical(self, "خطأ في الكتابة", f"تعذّر حفظ الملفات:\n{exc}")
            self.status.setText("فشل التوليد.")
            return

        self._result = res
        self.pub_edit.setText(res["public"])
        self.pass_edit.setText(res["password"])
        self.folder_edit.setText(str(res["pem"].parent))
        self.result_group.show()
        self.status.setText("تم التوليد بنجاح — انسخ المفتاح العام واتبع الخطوات.")
        QMessageBox.information(
            self,
            "تم",
            "تم إنشاء:\n"
            f"  {res['pem'].name}\n"
            f"  {res['pass'].name}\n\n"
            "انسخ المفتاح العام أعلاه وحدّث license.py وlicense_public.txt، "
            "ثم أعد بناء ALASIL POS.exe.",
        )

    def copy_pub(self):
        if not self.pub_edit.text():
            return
        QApplication.clipboard().setText(self.pub_edit.text())
        self.status.setText("تم نسخ المفتاح العام.")

    def copy_pass(self):
        if not self.pass_edit.text():
            return
        QApplication.clipboard().setText(self.pass_edit.text())
        self.status.setText("تم نسخ كلمة المرور.")

    def open_folder(self):
        folder = str(app_folder())
        try:
            if sys.platform == "win32":
                os.startfile(folder)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except OSError:
            self.status.setText(f"المجلد: {folder}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = KeyGenWindow()
    window.show()
    sys.exit(app.exec())
