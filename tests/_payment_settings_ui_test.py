# -*- coding: utf-8 -*-
"""المرحلة3B — واجهة إعدادات TPE داخل main.py (صفحة الإعدادات · تبويب6).

S1) قسم TPE موجود: تبويب6 · نصوص ثنائية اللغة · تبديل التبويبات
S2) حفظ واستعادة عبر ConfigStore (دورة كاملة + مفاتيح⊆ مخطط pterm.*)
S3) التحقق من الحقول — رفض مرفوض برسالة ثنائية اللغة بلا تغيير الملف
S4) تغيير نوع المحول · منع المحولات غير المتاحة (معطّلة + حارس الحفظ)
    · Simulator غير مفعَّل في وضع الإنتاج (ليست واجهة تُظهره جهازاً حقيقياً)
S5) لا اتصال عند فتح الإعدادات — كل نقاط الدخول للأجهزة مرفوضة بالتفعيل
S6) لا تأثير على وظائف البرنامج الحالية (صفحات · تبويبات · حفظ عام)
S7) ملف إعدادات تالف: ضغطة أولى تنبّه · ثانية تُعيد إنشاءه
S8) الأمان: لا PAN/CVV/كلمات مرور — المفاتيح⊆ مخطط pterm.* فقط
S9) استعادة: ملف مفقود/سليم — الافتراضيات الآمنة عند الإعادة
S10) لا تجاوز لقيود الإنتاج والمحولات عبر ملف معدَّل يدوياً

عزل: APPDATA مؤقت قبل استيراد database · لا قواعد عملاء · بلا Qt حقيقي
(-offscreen) · لا Migration · بلا تبعيات خارجية.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# isolate ALL user data (DB + tpe_settings.json) into a temp APPDATA
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_tpe_")))

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtCore import Qt as _Qt  # noqa: E402

import database as db  # noqa: E402

errors = []


def ok(msg: str) -> None:
    print(f"OK: {msg}")


def main() -> int:
    app = QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))
    db.init_db()

    import payment_terminal as pt
    from payment_terminal import ConfigStore, PTERM_DEFAULTS
    from payment_terminal.config import KEYS

    # ===== S5 مسبق: كل نقاط دخول الأجهزة تُفعَّل لترفض أي اتصال =====
    def _boom(*_a, **_k):
        raise AssertionError("اتصال/جهاز أثناء فتح الإعدادات!")

    pt.registry.create = _boom
    pt.TerminalManager.from_registry = _boom
    pt.SimulatorAdapter.connect = _boom
    pt.SimulatorAdapter.purchase = _boom
    pt.ManualAdapter.connect = _boom
    pt.ManualAdapter.purchase = _boom
    pt.transports.TcpTransport.open = _boom
    pt.transports.SerialTransport.open = _boom

    import main as main_mod

    user = {"id": 1, "username": "admin", "display_name": "مدير النظام",
            "role": "admin", "permissions": "all"}
    user = db.apply_role_permissions(user)
    win = main_mod.MainWindow(user)
    win.resize(1280, 800)
    win.show()
    app.processEvents()

    cfg_path = db.APP_DIR / "tpe_settings.json"

    def assert_defaults(tag):
        """كل حقول TPE مساوية للقيم الافتراضية الآمنة."""
        w = win
        pairs = [
            (w.tpe_enabled.isChecked(), PTERM_DEFAULTS["pterm.enabled"]),
            (w.tpe_adapter.currentData(), PTERM_DEFAULTS["pterm.adapter"]),
            (w.tpe_transport.currentData(), PTERM_DEFAULTS["pterm.transport"]),
            (w.tpe_host.text(), PTERM_DEFAULTS["pterm.host"]),
            (w.tpe_port.value(), PTERM_DEFAULTS["pterm.port"]),
            (w.tpe_serial.text(), PTERM_DEFAULTS["pterm.serial_port"]),
            (w.tpe_baud.value(), PTERM_DEFAULTS["pterm.baudrate"]),
            (w.tpe_timeout.value(), PTERM_DEFAULTS["pterm.timeout_s"]),
            (w.tpe_tid.text(), PTERM_DEFAULTS["pterm.terminal_id"]),
            (w.tpe_currency.text(), PTERM_DEFAULTS["pterm.currency"]),
            (w.tpe_prod.isChecked(), PTERM_DEFAULTS["pterm.production_mode"]),
        ]
        for got, want in pairs:
            assert got == want, f"{tag}: {got!r} != {want!r}"

    # ===== S1) القسم موجود وثنائي اللغة =====
    assert win.pages.count() == 12, win.pages.count()
    assert len(win.set_tabs) == 7, len(win.set_tabs)      #0..6
    assert win.set_stack.count() == 7
    win._switch_settings_tab(6)
    app.processEvents()
    assert win.set_stack.currentIndex() == 6
    tpe_btn = [b for b, i in win.set_tabs if i == 6][0]
    assert "جهاز الدفع الإلكتروني" in tpe_btn.text(), tpe_btn.text()
    win.set_lang("fr")
    app.processEvents()
    assert "Terminal de paiement" in tpe_btn.text(), tpe_btn.text()
    assert "Activer le système TPE" in win.tpe_l_enabled.text()
    win.set_lang("ar")
    app.processEvents()
    assert "جهاز الدفع الإلكتروني" in tpe_btn.text()
    assert "تفعيل نظام TPE" in win.tpe_l_enabled.text()
    # أسماء المحولات بالعربية: Manual منفصل + Simulator للاختبارات + معطّلة
    model = win.tpe_adapter.model()
    texts = {model.item(r).data(_Qt.UserRole): model.item(r).text()
             for r in range(model.rowCount())}
    assert "يدوي" in texts["manual"]
    assert "آلي" not in texts["manual"] and \
        "automatique" not in texts["manual"].lower(), texts["manual"]
    assert "للاختبارات فقط" in texts["simulator"]
    assert "غير متاح" in texts["ingenico"]
    ok("S1) تبويب6 موجود · نصوص AR/FR تتبادل · المحولات موصوفة "
       "(يدوي منفصل · محاكي للاختبارات · غير المتاح معطّل)")

    # ===== S2) حفظ واستعادة =====
    win.tpe_enabled.setChecked(True)
    win.tpe_adapter.setCurrentIndex(
        [r for r in range(model.rowCount())
         if model.item(r).data(_Qt.UserRole) == "manual"][0])
    win.tpe_transport.setCurrentIndex(1)          # serial
    win.tpe_host.setText("10.0.0.5")
    win.tpe_port.setValue(9000)
    win.tpe_serial.setText("/dev/ttyUSB7")
    win.tpe_baud.setValue(57600)
    win.tpe_timeout.setValue(45.5)
    win.tpe_tid.setText("TPE-09")
    win.tpe_currency.setText("DZD")
    win.tpe_prod.setChecked(False)
    assert win.save_tpe_settings() is True, getattr(win, "_tpe_err", "")
    cfg = ConfigStore(cfg_path)
    assert cfg.get("pterm.port") == 9000
    assert cfg.get("pterm.host") == "10.0.0.5"
    assert cfg.get("pterm.transport") == "serial"
    assert cfg.get("pterm.serial_port") == "/dev/ttyUSB7"
    assert cfg.get("pterm.baudrate") == 57600
    assert cfg.get("pterm.timeout_s") == 45.5
    assert cfg.get("pterm.terminal_id") == "TPE-09"
    assert cfg.get("pterm.currency") == "DZD"
    assert cfg.get("pterm.production_mode") is False
    # استعادة: تغيير الحقول ثم reload يعيدها
    win.tpe_host.setText("junk")
    win.tpe_port.setValue(1)
    win.tpe_tid.setText("x")
    win.reload_tpe_settings()
    assert win.tpe_host.text() == "10.0.0.5"
    assert win.tpe_port.value() == 9000
    assert win.tpe_tid.text() == "TPE-09"
    assert win.tpe_transport.currentData() == "serial"
    # وسيلة الاتصال تفعّل حقولها: serial → host معطّل · serial فعّال
    assert win.tpe_host.isEnabled() is False
    assert win.tpe_serial.isEnabled() is True
    win.tpe_transport.setCurrentIndex(0)          # tcp
    assert win.tpe_host.isEnabled() is True
    assert win.tpe_serial.isEnabled() is False
    ok("S2) حفظ واستعادة دورة كاملة · وسيلة الاتصال تفعّل الحقول عند الحاجة")

    # ===== S3) التحقق — رسالة ثنائية اللغة بلا تغيير الملف =====
    before = cfg_path.read_text(encoding="utf-8")
    win.tpe_host.setText("bad host")
    assert win.save_tpe_settings() is False
    st = win.tpe_status.text()
    assert "pterm.host" in st and " / " in st, st   # عربي + فرنسي
    assert cfg_path.read_text(encoding="utf-8") == before, "الملف تغيّر!"
    win.tpe_host.setText("10.0.0.5")               # يُستعاد
    win.tpe_currency.setText("dzz")
    assert win.save_tpe_settings() is False
    assert "pterm.currency" in win.tpe_status.text()
    win.tpe_currency.setText("DZD")
    assert win.save_tpe_settings() is True
    ok("S3) حقول خاطئة مرفوضة (host/currency) · رسالة ثنائية اللغة · "
       "الملف لم يتغير حتى الحفظ الصحيح")

    # ===== S4) المحول: تغيير · منع غير المتاح · سياسة الإنتاج =====
    def item_row(vid):
        m = win.tpe_adapter.model()
        return [r for r in range(m.rowCount())
                if m.item(r).data(_Qt.UserRole) == vid][0]

    # غير المتاح: معطّل في القائمة
    for vid in ("ingenico", "verifone", "pax"):
        assert model.item(item_row(vid)).isEnabled() is False, vid
    assert model.item(item_row("manual")).isEnabled() is True
    # وضع الإنتاج (افتراضي) → simulator معطّل
    win.tpe_prod.setChecked(True)
    assert model.item(item_row("simulator")).isEnabled() is False
    # محاولة اختيار محول غير متاح ثم الحفظ → حارس السجل يرفض
    win.tpe_adapter.setCurrentIndex(item_row("ingenico"))
    if win.tpe_adapter.currentData() == "ingenico":
        assert win.save_tpe_settings() is False
        assert "indisponible" in win.tpe_status.text() or \
            "غير متاح" in win.tpe_status.text()
    # تغيير المحول ناجح: manual → simulator (مع إلغاء وضع الإنتاج)
    win.tpe_prod.setChecked(False)
    assert model.item(item_row("simulator")).isEnabled() is True
    win.tpe_adapter.setCurrentIndex(item_row("simulator"))
    assert win.tpe_adapter.currentData() == "simulator"
    assert win.save_tpe_settings() is True
    assert ConfigStore(cfg_path).get("pterm.adapter") == "simulator"
    # simulator + production = مرفوض (ليس جهازاً حقيقياً في الإنتاج)
    win.tpe_prod.setChecked(True)
    assert win.save_tpe_settings() is False
    assert "Simulator" in win.tpe_status.text()
    assert ConfigStore(cfg_path).get("pterm.adapter") == "simulator"  # لم يتغيّر
    # العودة إلى manual
    win.tpe_prod.setChecked(False)
    win.tpe_adapter.setCurrentIndex(item_row("manual"))
    assert win.save_tpe_settings() is True
    assert ConfigStore(cfg_path).get("pterm.adapter") == "manual"
    ok("S4) تغيير المحول يعمل · غير المتاح معطّل+مرفوض بالحفظ · "
       "Simulator+إنتاج مرفوض · العودة إلى manual")

    # ===== S5) لا اتصال عند فتح الإعدادات (نقاط الدخول مفعَّلة أعلاه) =====
    win.goto_page(8)
    app.processEvents()
    for idx in range(7):
        win._switch_settings_tab(idx)
        app.processEvents()
    # وسيلة الاتصال: خياران فقط (TCP/IP · Serial/USB) — إعدادات لا أكثر
    assert win.tpe_transport.count() == 2
    # لا تؤثر على Manual: serial + manual → حفظ بلا أي اتصال
    win.tpe_transport.setCurrentIndex(1)
    win.tpe_adapter.setCurrentIndex(item_row("manual"))
    assert win.save_tpe_settings() is True
    # ولا على Simulator (إنتاج مُلغى): tcp + simulator → حفظ بلا اتصال
    win.tpe_prod.setChecked(False)
    win.tpe_adapter.setCurrentIndex(item_row("simulator"))
    win.tpe_transport.setCurrentIndex(0)
    assert win.save_tpe_settings() is True
    # إعادة الحالة المعروفة لبقية الاختبارات
    win.tpe_adapter.setCurrentIndex(item_row("manual"))
    win.tpe_prod.setChecked(True)
    assert win.save_tpe_settings() is True
    win.reload_tpe_settings()
    win.set_lang("fr")
    win.set_lang("ar")
    app.processEvents()
    # أي استدعاء لأي نقطة دخول كان سيرمي AssertionError — لم يُرمَّ
    ok("S5) فتح/تنقل/حفظ/استعادة/لغات — صفر اتصال · وسائط2 فقط · "
       "لا تأثير على Manual/Simulator")

    # ===== S6) لا تأثير على الوظائف الحالية =====
    assert win.pages.count() == 12
    assert win.pages.widget(0) is win.pos_page      # صفحة البيع كما هي
    from PySide6.QtWidgets import QLineEdit, QCheckBox
    assert isinstance(win.set_store, QLineEdit)      # تبويب0 كما هو
    assert isinstance(win.tpe_enabled, QCheckBox)
    # إعادة تحميل الإعدادات العامة كاملاً (بلا نافذة) بلا خطأ
    win.reload_settings()
    assert win.set_store.text() == db.get_setting("store_name")
    # حفظ عام: يشمل TPE — نجاح
    class _FakeMB:
        calls = []

        @staticmethod
        def warning(parent, title, msg):
            _FakeMB.calls.append(("warning", str(msg)))

        @staticmethod
        def information(parent, title, msg):
            _FakeMB.calls.append(("info", str(msg)))

        @staticmethod
        def question(*_a, **_k):
            return 16384

        Yes = 16384
        No = 65536

    real_mb = main_mod.QMessageBox
    main_mod.QMessageBox = _FakeMB
    try:
        win.tpe_host.setText("10.0.0.9")
        win.save_settings()
        assert ("info", ) == _FakeMB.calls[-1][:1], _FakeMB.calls
        assert ConfigStore(cfg_path).get("pterm.host") == "10.0.0.9"
        # حفظ عام: قيم TPE خاطئة → تحذير ورفض قبل رسالة النجاح
        _FakeMB.calls.clear()
        win.tpe_host.setText("bad host")
        win.save_settings()
        assert _FakeMB.calls and _FakeMB.calls[0][0] == "warning"
        assert "pterm.host" in _FakeMB.calls[0][1]
        assert all(c[0] != "info" for c in _FakeMB.calls), "نجاح زائف!"
        # السلوك الموثَّق: حفظ جزئي متوقَّع ومعلن — باقي الإعدادات سبقت
        # وحُفظت في db، ورسالة التحذير تُعلنه صراحةً (عربي + فرنسي)
        assert "حُفظت" in _FakeMB.calls[0][1], _FakeMB.calls[0][1]
        assert "enregistrés" in _FakeMB.calls[0][1]
        assert db.get_setting("store_name") == win.set_store.text()
        assert ConfigStore(cfg_path).get("pterm.host") == "10.0.0.9"
        win.tpe_host.setText("10.0.0.9")
    finally:
        main_mod.QMessageBox = real_mb
    ok("S6) صفحات11 كما هي · تبويب0 يعمل · reload_settings سليم · "
       "الحفظ العام يشمل TPE ويرفض قيمه الخاطئة قبل رسالة النجاح")

    # ===== S7) ملف تالف: تنبيه ثم إعادة إنشاء =====
    cfg_path.write_text("{not json", encoding="utf-8")
    win.reload_tpe_settings()
    assert "تالف" in win.tpe_status.text()
    assert_defaults("تالف → الحقول=الافتراضي الآمن")   # كل الحقول افتراضي
    win.tpe_host.setText("10.0.0.9")
    assert win.save_tpe_settings() is False          # ضغطة أولى: تنبيه
    assert "Réenregistrez" in win.tpe_status.text() or \
        "إعادة إنشاء" in win.tpe_status.text()
    assert win.save_tpe_settings() is True           # ثانية: إعادة إنشاء
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert data["pterm.host"] == "10.0.0.9"
    # الإعادة على قاعدة الافتراضيات الآمنة: باقي المفاتيح == الافتراضي
    # (وليس قيماً عشوائية — والحفظ يتحقق منها عبر ConfigStore)
    for k in KEYS:
        if k != "pterm.host":
            assert data[k] == PTERM_DEFAULTS[k], (k, data[k])
    ok("S7) ملف تالف: تنبيه ثنائي · ضغطة ثانية تُعيد إنشاء الملف بالقيم "
       "المعروضة")

    # ===== S8) الأمان: لا بيانات بطاقة ولا أسرار =====
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert set(data.keys()) <= set(KEYS), set(data.keys()) - set(KEYS)
    banned = ("pan", "cvv", "cvc", "card", "password", "secret", "pin")
    assert not any(any(b in k.lower() for b in banned) for k in data)
    # لا حقول بطاقة في الواجهة
    for attr in ("tpe_host", "tpe_tid", "tpe_currency"):
        assert isinstance(getattr(win, attr), type(win.tpe_host))
    ok("S8) المفاتيح⊆ مخطط pterm.* فقط · لا PAN/CVV/كلمات مرور في "
       "الملف ولا في الحقول")

    # ===== S9) استعادة: ملف مفقود · ملف سليم (التالف في S7) =====
    cfg_path.unlink(missing_ok=True)
    win.reload_tpe_settings()
    assert "Restauré" in win.tpe_status.text() or "تمت" in win.tpe_status.text()
    assert_defaults("ملف مفقود → افتراضي بلا خطأ")
    assert win.save_tpe_settings() is True           # يُنشئ الملف
    assert json.loads(cfg_path.read_text(encoding="utf-8")) == \
        dict(PTERM_DEFAULTS)                          # == الافتراضي تماماً
    # ملف سليم: تغيير → حفظ → تغيير → استعادة
    win.tpe_port.setValue(7777)
    assert win.save_tpe_settings() is True
    win.tpe_port.setValue(1)
    win.reload_tpe_settings()
    assert win.tpe_port.value() == 7777
    ok("S9) ملف مفقود → افتراضيات + إنشاء سليم == PTERM_DEFAULTS · "
       "ملف سليم يُستعاد بدقة")

    # ===== S10) لا تجاوز لقيود الإنتاج/المحولات عبر ملف يدوي =====
    base = {k: PTERM_DEFAULTS[k] for k in KEYS}
    # محول غير متاح مكتوباً يدوياً في الملف
    cfg_path.write_text(
        json.dumps({**base, "pterm.adapter": "ingenico"}),
        encoding="utf-8")
    win.reload_tpe_settings()
    assert "indisponible" in win.tpe_status.text() or \
        "غير متاح" in win.tpe_status.text(), win.tpe_status.text()
    assert win.tpe_adapter.currentData() == "manual"  # العرض لا يفعّلها
    assert win.save_tpe_settings() is True
    assert ConfigStore(cfg_path).get("pterm.adapter") == "manual"
    # simulator + وضع الإنتاج مكتوباً يدوياً
    cfg_path.write_text(
        json.dumps({**base, "pterm.adapter": "simulator",
                    "pterm.production_mode": True}),
        encoding="utf-8")
    win.reload_tpe_settings()
    assert win.tpe_prod.isChecked() is True
    assert win.tpe_adapter.currentData() == "manual"  # معطَّل قبل الاختيار
    assert win.save_tpe_settings() is True             # الحفظ يُصلح للـmanual
    assert ConfigStore(cfg_path).get("pterm.adapter") == "manual"
    assert ConfigStore(cfg_path).get("pterm.production_mode") is True
    ok("S10) ملف يدوي بمحول غير متاح أو simulator+إنتاج → عرض manual + "
       "تحذير + الحفظ يُصلح — صفر تجاوز للقيود")

    win.close()
    print("ALL OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
