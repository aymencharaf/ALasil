#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ALASIL — أداة كود التفعيل (للبائع فقط).

تعرض الكود الثابت (ACTIVATION_KEY) لنسخه وإرساله للعميل.
بدون مفاتيح ولا توقيع رقمي: البرنامج يُفعَّل بكود واحد لكل النسخ،
والفترة التجريبية3 أيام من أول تشغيل.
"""

import sys
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QLineEdit, QPushButton,
    QVBoxLayout, QHBoxLayout, QMessageBox,
)
from PySide6.QtCore import Qt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import license as license_mod  # noqa: E402


class ActivationKeyWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ALASIL - كود التفعيل")
        self.setMinimumWidth(540)

        lay = QVBoxLayout(self)

        title = QLabel("كود تفعيل ALASIL")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size:22px;font-weight:bold;padding:12px;")
        lay.addWidget(title)

        info = QLabel(
            "• الفترة التجريبية3 أيام من أول تشغيل — البرنامج يعمل بدون تفعيل.\n"
            "• بعد انتهاء المدة تظهر صفحة التفعيل — أدخل هذا الكود (للمدير).\n"
            "• يمكن إدخاله مبكراً من: الإعدادات ←5) الحساب والترخيص.\n"
            "• الكود واحد وثابت لكل النسخ — أرسله للعميل مرة واحدة فقط.\n"
            "• لا تُرسل ملفات المفتاح مع الكود — الكود فقط يكفي."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color:#475569;")
        lay.addWidget(info)

        lay.addWidget(QLabel("كود التفعيل:"))
        row = QHBoxLayout()
        self.key_edit = QLineEdit(license_mod.ACTIVATION_KEY)
        self.key_edit.setReadOnly(True)
        self.key_edit.setStyleSheet(
            "font-family:monospace;font-size:18px;font-weight:bold;"
            "letter-spacing:2px;padding:10px;"
        )
        copy_btn = QPushButton("نسخ الكود")
        copy_btn.setStyleSheet(
            "background:#2563eb;color:white;font-weight:bold;"
            "border:none;border-radius:8px;padding:10px 20px;"
        )
        copy_btn.clicked.connect(self.copy_key)
        row.addWidget(self.key_edit)
        row.addWidget(copy_btn)
        lay.addLayout(row)

        self.status = QLabel("جاهز — انسخ الكود وأرسله للعميل.")
        self.status.setStyleSheet("color:#64748b;")
        lay.addWidget(self.status)
        lay.addStretch()

    def copy_key(self):
        QApplication.clipboard().setText(self.key_edit.text())
        self.status.setText("تم نسخ كود التفعيل.")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = ActivationKeyWindow()
    window.show()
    sys.exit(app.exec())
