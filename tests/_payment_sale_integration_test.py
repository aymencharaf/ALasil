#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""تكامل الدفع مع البيع (المرحلةD) — اختبار التكامل الكامل.

S1) المتجر المعزول: tpe_payments.db داخل APPDATA · لا لمس alasil.db ·
    إنشاء صريح idempotent · لا جدول payment_transactions في قاعدة العميل
S2) بوابات build_manager: محول غير مسجّل/غير متاح مرفوض · المحاكي
    ممحوج في وضع الإنتاج · simulator خارج الإنتاج يعمل · manual يعمل
S3) amounts: وحدات صغرى صحيحة · المبلغ الصفري مرفوض
S4) write-ahead: الصف pending موجود **قبل** عودة الجهاز · لا إرسال بلا سجل
S5) موافقة → ربط الفاتورة (المطابقة) · إعادة المفتاح بلا خصم جديد
S6) رفض = بلا بيع · مجهول (انقطاع) = غير نهائي في المتجر + استعلام قبل إعادة
    (timeout_after_approve: الاستعلام يكشف الموافقة الحقيقية)
S7) قرار يدوي: write-ahead ثم APPROVED بمرجع · بدون مرجع = رفض الواجهة
S8) E2E عبر MainWindow: بطاقة+محاكي → فاتورة + مخزون − وربط invoice_no ·
    بلا أي نقل شبكة (TcpTransport مُعطَّل)
S9) E2E رفض: لا فاتورة · السلة تبقى · لا ربط
S10) تجاوز «غير متصل» صريح: بيع بلا جلسة (سلوك اليوم القديم الموثّق)
S11) TPE معطّل = skip: البيع بلا أي نافذة TPE
S12) استرداد بعد الانهيار: جلسة غير منتهية → إعلان عند الفحص (بلا إعادة)

عزل: APPDATA=tempfile قبل import database · بلا قاعدة عميل · Qt offscreen.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_tpe_sale_")))

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402

import database as db  # noqa: E402

errors = []


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def ok(msg):
    print(f"OK: {msg}")


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))
    db.init_db()

    import payment_terminal as pt
    from payment_terminal import checkout as tpe_co
    from payment_terminal import PaymentStatus, ConfigStore
    from payment_terminal.base import (AdapterNotAvailableError,
                                       PaymentRequest)
    from payment_terminal.manager import TerminalManager
    from payment_terminal.simulator import SimulatorAdapter
    from payment_terminal.storage import PaymentStore

    app_dir = db.APP_DIR
    main_db = Path(db.DB_PATH)

    # ================================================================
    # S1) المتجر المعزول
    # ================================================================
    before_tables = set()
    import sqlite3
    c = sqlite3.connect(str(main_db))
    before_tables = {r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    c.close()

    store = tpe_co.payments_store(app_dir)
    pfile = app_dir / tpe_co.PAYMENTS_FILE
    check(pfile.exists(), "S1: ملف سجل الدفع أُنشئ داخل APPDATA")
    store2 = tpe_co.payments_store(app_dir)   # idempotent
    check(store2.rows() == [], "S1: إعادة الإنشاء آمنة (جدول موجود)")
    c = sqlite3.connect(str(main_db))
    after_tables = {r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    c.close()
    check("payment_transactions" not in after_tables,
          "S1: لا جدول دفعات في قاعدة العميل (معزول تماماً)")
    check(after_tables == before_tables, "S1: مخطط قاعدة العميل Identical")

    # ================================================================
    # S2) بوابات بناء المدير
    # ================================================================
    def cfg(**over):
        base = dict(pt.PTERM_DEFAULTS)
        base.update(over)
        return base

    try:
        tpe_co.build_manager(cfg(**{"pterm.adapter": "nope"}), store)
        check(False, "S2: محول غير مسجّل لم يُرفض")
    except AdapterNotAvailableError:
        check(True, "S2: محول غير مسجّل → AdapterNotAvailableError")
    try:
        tpe_co.build_manager(cfg(**{"pterm.adapter": "ingenico"}), store)
        check(False, "S2: ingenico غير متاح لم يُرفض")
    except AdapterNotAvailableError as e:
        check("غير متاح" in str(e), "S2: ingenico مرفوض برسالة ثنائية")
    try:
        tpe_co.build_manager(
            cfg(**{"pterm.adapter": "simulator",
                   "pterm.production_mode": True}), store)
        check(False, "S2: المحاكي في وضع الإنتاج لم يُحجب")
    except AdapterNotAvailableError as e:
        check("الإنتاج" in str(e) or "production" in str(e).lower(),
              "S2: المحاكي ممحوج في وضع الإنتاج")
    m = tpe_co.build_manager(
        cfg(**{"pterm.adapter": "simulator",
               "pterm.production_mode": False}), store)
    check(isinstance(m.adapter, SimulatorAdapter), "S2: simulator خارج الإنتاج")
    m2 = tpe_co.build_manager(
        cfg(**{"pterm.adapter": "manual",
               "pterm.production_mode": True}), store)
    check(m2.adapter.payment_source == "manual", "S2: manual مسموح في الإنتاج")
    ok("S2) بوابات الإنتاج: غير المسجّل/غير المتاح/المحاكي-في-الإنتاج مرفوضة")

    # ================================================================
    # S3) المبالغ
    # ================================================================
    check(tpe_co.amount_minor(19.99) == 1999, "S3: 19.99 → 1999")
    check(tpe_co.amount_minor(0.4) == 40, "S3: 0.4 → 40")
    try:
        tpe_co.amount_minor(0.001)
        check(False, "S3: المبلغ الصفري/الأدنى لم يُرفض")
    except ValueError:
        check(True, "S3: ≤0 مرفوض بـValueError")
    ok("S3) وحدات صغرى صحيحة بلا floats في الطلب")

    # ================================================================
    # S4) write-ahead: pending قبل عودة الجهاز
    # ================================================================
    cfg_dev = cfg(**{"pterm.adapter": "simulator",
                     "pterm.production_mode": False})
    mgr = tpe_co.build_manager(cfg_dev, store)
    seen = {}
    orig_purchase = SimulatorAdapter.purchase

    def spy(self, request):
        row = store.get(request.idempotency_key)
        seen["status_before"] = row["status"] if row else None
        return orig_purchase(self, request)

    SimulatorAdapter.purchase = spy
    try:
        req = tpe_co.make_request(250.0, cfg_dev)
        sess = mgr.purchase(req)
    finally:
        SimulatorAdapter.purchase = orig_purchase
    check(seen.get("status_before") == "pending",
          f"S4: الصف pending موجود قبل الجهاز (وجد {seen.get('status_before')})")
    check(sess.status is PaymentStatus.APPROVED, "S4: المحاكي وافق")
    row = store.get(req.idempotency_key)
    check(row["status"] == "approved", "S4: الصف أصبح approved في المتجر")
    ok("S4) write-ahead: لا إرسال بلا سجل — pending يسبق الجهاز")

    # ================================================================
    # S5) ربط الفاتورة + replay بلا خصم جديد
    # ================================================================
    mgr.link_invoice(req.idempotency_key, "INV-TPE-1")
    check(store.get(req.idempotency_key)["invoice_no"] == "INV-TPE-1",
          "S5: invoice_no مرتبط في المتجر (المطابقة)")
    charge_before = mgr.adapter.charge_count
    sess2 = mgr.purchase(req)   # نفس المفتاح + نفس النية → replay
    check(sess2 is not sess or sess2.status is PaymentStatus.APPROVED,
          "S5: إعادة التقديم تعيد النتيجة")
    check(mgr.adapter.charge_count == charge_before,
          "S5: replay بلا خصم جديد (idempotent)")
    ok("S5) الموافقة تُربط بالفاتورة · إعادة المفتاح بلا تأثير على الجهاز")

    # ================================================================
    # S6) رفض · مجهول · استعلام قبل إعادة
    # ================================================================
    # رفض
    dec_cfg = cfg(**{"pterm.adapter": "simulator",
                     "pterm.production_mode": False})
    dec_store = tpe_co.payments_store(app_dir)   # نفس الملف
    # محاكي برفض: نبني مديراً بمحاكي decline عبر registry مؤقت
    from payment_terminal import registry as pt_reg
    orig_create = pt_reg.create

    def create_decline(adapter_id, **kw):
        if adapter_id == "simulator":
            return SimulatorAdapter(behavior="decline")
        return orig_create(adapter_id, **kw)

    pt_reg.create = create_decline
    try:
        mgr_d = tpe_co.build_manager(dec_cfg, dec_store)
        req_d = tpe_co.make_request(100.0, dec_cfg)
        sess_d = mgr_d.purchase(req_d)
    finally:
        pt_reg.create = orig_create
    check(sess_d.status is PaymentStatus.DECLINED, "S6: الرفض موثوق")
    check(dec_store.get(req_d.idempotency_key)["status"] == "declined",
          "S6: صف الرفض نهائي في المتجر")

    # مجهول (انقطاع أثناء العملية)
    def create_drop(adapter_id, **kw):
        if adapter_id == "simulator":
            return SimulatorAdapter(behavior="drop")
        return orig_create(adapter_id, **kw)

    pt_reg.create = create_drop
    try:
        mgr_u = tpe_co.build_manager(dec_cfg, dec_store)
        req_u = tpe_co.make_request(75.0, dec_cfg)
        sess_u = mgr_u.purchase(req_u)
    finally:
        pt_reg.create = orig_create
    check(sess_u.status is PaymentStatus.UNKNOWN,
          "S6: انقطاع بعد بدء الإرسال → UNKNOWN (لا CANCELLED)")
    check(sess_u.reconciliation_required and not sess_u.retryable,
          "S6: تتطلب تسوية + ممنوع إعادة الإرسال")
    nonfinal = dec_store.list_non_final()
    check(any(r["idempotency_key"] == req_u.idempotency_key
              for r in nonfinal),
          "S6: الجلسة المجهولة ظاهرة في list_non_final (الاسترداد)")

    # استكشف قبل إعادة: timeout_after_approve → الاستعلام يكشف الموافقة
    def create_taa(adapter_id, **kw):
        if adapter_id == "simulator":
            return SimulatorAdapter(behavior="timeout_after_approve")
        return orig_create(adapter_id, **kw)

    pt_reg.create = create_taa
    try:
        mgr_t = tpe_co.build_manager(dec_cfg, dec_store)
        req_t = tpe_co.make_request(55.0, dec_cfg)
        sess_t = mgr_t.purchase(req_t)   # مهلة بعد خصم فعلي
        check(sess_t.status is PaymentStatus.UNKNOWN,
              "S6: مهلة بعد خصم → UNKNOWN (مجهولة)")
        sess_q = mgr_t.query(req_t.idempotency_key)
        check(sess_q.status is PaymentStatus.APPROVED,
              "S6: الاستكشف قبل إعادة يكشف الموافقة الحقيقية")
        check(not sess_q.reconciliation_required,
              "S6: بعد الحسم تُرفع علامة التسوية")
    finally:
        pt_reg.create = orig_create
    ok("S6) رفض نهائي · مجهول=تسوية · الاستعلام قبل أي إعادة يحسم")

    # ================================================================
    # S7) القرار اليدوي
    # ================================================= mano
    man_cfg = cfg(**{"pterm.adapter": "manual"})
    mgr_man = tpe_co.build_manager(man_cfg, store)
    req_m = tpe_co.make_request(30.0, man_cfg)
    sess_m0 = mgr_man.purchase(req_m)   # write-ahead (ERROR مؤقت بلا قرار)
    check(not sess_m0.is_final, "S7: قبل القرار الجلسة غير نهائية")
    try:
        mgr_man.register_manual_decision(
            req_m.idempotency_key, PaymentStatus.APPROVED,
            auth_code="", message="")
        check(False, "S7: APPROVED بلا مرجع تفويض لم يُرفض")
    except ValueError:
        check(True, "S7: APPROVED بلا auth_code مرفوض")
    sess_m = mgr_man.register_manual_decision(
        req_m.idempotency_key, PaymentStatus.APPROVED,
        auth_code="REF-778", message="دفع يدوي")
    check(sess_m.is_final and sess_m.status is PaymentStatus.APPROVED,
          "S7: القرار النهائي محفوظ (استمرارية عبر المتجر)")
    check(store.get(req_m.idempotency_key)["auth_code"] == "REF-778",
          "S7: مرجع التفويض بقي بعد الحفظ")
    ok("S7) قرار يدوي بمرجع تفويض · بدون مرجع = لا تأكيد")

    # —— S7b) نافذة القرار اليدوي نفسها (form → قرار → موافقة) ——
    import main as _main_for_dlg
    man_dlg = _main_for_dlg.TpePayDialog(30.0, "ar", man_cfg, mgr_man)
    check(not man_dlg.result(), "S7b: النافذة مفتوحة بلا نتيجة بعد")
    man_dlg.m_auth.setText("")           # فارغ → يجب أن يُرفض
    man_dlg._manual_decide()
    check(not man_dlg.result(), "S7b: بدون مرجع لا يُعتمد التأكيد")
    man_dlg.m_auth.setText("REF-901")
    man_dlg._manual_decide()
    check(man_dlg.result() == QDialog.Accepted
          and man_dlg.session is not None
          and man_dlg.session.status is PaymentStatus.APPROVED,
          "S7b: بمرجع → موافقة + إغلاق")
    ok("S7b) نافذة اليدوي: form يرفض بلا مرجع ويعتمد بمرجع")

    # ================================================================
    # S8–S12) E2E عبر MainWindow
    # =================================================
    import main as main_mod

    # عزل: لا رسائل منبثقة تمنع · لا طباعة · لا نقل شبكة
    captured = {"info": [], "warn": [], "crit": []}
    main_mod.QMessageBox.information = staticmethod(
        lambda *a, **k: captured["info"].append(str(a[2] if len(a) > 2 else a)))
    main_mod.QMessageBox.warning = staticmethod(
        lambda *a, **k: captured["warn"].append(str(a[2] if len(a) > 2 else a)))
    main_mod.QMessageBox.critical = staticmethod(
        lambda *a, **k: captured["crit"].append(str(a[2] if len(a) > 2 else a)))
    main_mod.receipt_mod.show_and_print = lambda *a, **k: None
    main_mod.receipt_mod.print_thermal_receipt = lambda *a, **k: None
    orig_tcp_open = pt.transports.TcpTransport.open
    pt.transports.TcpTransport.open = lambda *a, **k: (
        (_ for _ in ()).throw(AssertionError("نقل شبكة أثناء التحصيل!")))

    user = {"id": 1, "username": "admin", "display_name": "مدير النظام",
            "role": "admin", "permissions": "all"}
    user = db.apply_role_permissions(user)
    win = main_mod.MainWindow(user)
    win.resize(1280, 800)
    win.show()
    app.processEvents()

    # منتج للبيع
    pid = db.upsert_product({"sku": "TPE1", "barcode": "TPE1",
                             "name_ar": "منتج TPE", "name_fr": "prod tpe",
                             "category_id": 1, "price": 10.0, "cost": 4.0,
                             "stock": 20, "unit": "قطعة", "emoji": "📦"})

    # إعداد: مفعّل + خارج الإنتاج (المحاكي)
    tpe_cfg = ConfigStore(app_dir / "tpe_settings.json")
    tpe_cfg.set_many({
        "pterm.enabled": True, "pterm.adapter": "simulator",
        "pterm.production_mode": False, "pterm.currency": "DZD",
        "pterm.timeout_s": 30.0, "pterm.terminal_id": "SIM-TEST",
    })

    class FakePay:
        """PayDialog مُزوَّد: بطاقة + مبلغ مطابق — بلا نافذة حقيقية."""
        _method = "card"

        def __init__(self, total, lang, parent=None, customer=None):
            self.total = total
            self.method = FakePay._method

        def exec(self):
            return QDialog.Accepted

        def values(self):
            return (self.total, self.method)

    orig_paydlg = main_mod.PayDialog
    main_mod.PayDialog = FakePay

    # —— S8) موافقة → فاتورة + مخزون + ربط ——
    n_sales_before = len(db.recent_sales(limit=50))
    win.cart = [{"id": pid, "name": "منتج TPE", "qty": 2, "price": 10.0,
                 "cost": 4.0}]
    win.refresh_cart()
    stock_before = float(db.get_product(pid)["stock"])
    win.do_pay()
    app.processEvents()
    check(len(db.recent_sales(limit=50)) == n_sales_before + 1,
          "S8: بيع واحد سُجِّل")
    inv = win.last_invoice
    check(bool(inv), f"S8: last_invoice = {inv}")
    if inv:
        sale, items = db.get_sale_by_invoice(inv)
        check(sale and sale["payment_method"] == "card",
              "S8: الفاتورة بطريقه بطاقة")
        check(float(db.get_product(pid)["stock"]) == stock_before - 2,
              "S8: المخزون −2")
        rows = tpe_co.payments_store(app_dir).rows()
        linked = [r for r in rows if r.get("invoice_no") == inv]
        check(len(linked) == 1 and linked[0]["status"] == "approved",
              "S8: صف موافقة مرتبط بالفاتورة (المطابقة)")
    check(win.cart == [], "S8: السلة فُرغت بعد النجاح")
    ok("S8) E2E بطاقة+محاكي: فاتورة + مخزون + ربط invoice_no · صفر نقل شبكة")

    # —— S9) رفض → لا فاتورة + السلة تبقى ——
    # تنفيذ متزامن للنافذة (بلا حلقة أحداث): يُشغّل المسار فعلياً ويعيد
    # النتيجة (موافقة→Accepted · رفض→بانتظار قرار→Rejected) بلا تعليق
    orig_tpe_exec = main_mod.TpePayDialog.exec

    def sync_exec(self):
        if self.mgr.adapter.payment_source != "manual":
            self._start_device()
        return self.result()

    main_mod.TpePayDialog.exec = sync_exec

    def create_decline2(adapter_id, **kw):
        if adapter_id == "simulator":
            return SimulatorAdapter(behavior="decline")
        return orig_create(adapter_id, **kw)

    pt_reg.create = create_decline2
    captured["warn"].clear()
    n_before9 = len(db.recent_sales(limit=10))
    win.cart = [{"id": pid, "name": "منتج TPE", "qty": 1, "price": 10.0,
                 "cost": 4.0}]
    win.refresh_cart()
    try:
        win.do_pay()
        app.processEvents()
    finally:
        pt_reg.create = orig_create
    n_after9 = len(db.recent_sales(limit=10))
    check(n_after9 == n_before9, "S9: الرفض = بلا فاتورة جديدة")
    check(len(win.cart) == 1, "S9: السلة تبقى كما هي")
    main_mod.TpePayDialog.exec = orig_tpe_exec   # استعادة النافذة الحقيقية
    ok("S9) رفض المحاكي: لا بيع · لا ربط · السلة محفوظة")

    # —— S10) تجاوز غير المتصل الصريح ——
    class OfflinePay(FakePay):
        def exec(self):
            return QDialog.Accepted

    # نافذة TPE حقيقية تُضغط زر «غير متصل» عبر تركيب direct:
    orig_tpe_dlg = main_mod.TpePayDialog

    class OfflineTpe:
        def __init__(self, *a, **k):
            self.offline = True
            self.session = None

        def exec(self):
            return QDialog.Accepted

    main_mod.TpePayDialog = OfflineTpe
    n_before10 = len(db.recent_sales(limit=10))
    win.cart = [{"id": pid, "name": "منتج TPE", "qty": 1, "price": 10.0,
                 "cost": 4.0}]
    try:
        win.do_pay()
        app.processEvents()
    finally:
        main_mod.TpePayDialog = orig_tpe_dlg
    check(len(db.recent_sales(limit=10)) == n_before10 + 1,
          "S10: تجاوز غير المتصل يُسجّل البيع (سلوك اليوم الموثّق)")
    rows10 = tpe_co.payments_store(app_dir).rows()
    check(not any(r.get("invoice_no") == win.last_invoice for r in rows10),
          "S10: بلا جلسة دفع للتجاوز الصريح")
    ok("S10) زر «غير متصل»: تجاوز صريح موثّق — بلا جلسة ولا ادعاء تأكيد")

    # —— S11) TPE معطّل = skip ——
    tpe_cfg.set_many({"pterm.enabled": False})

    class BoomTpe:
        def __init__(self, *a, **k):
            raise AssertionError("نافذة TPE رغم التعطيل!")

    orig_tpe_dlg2 = main_mod.TpePayDialog
    main_mod.TpePayDialog = BoomTpe
    n_before11 = len(db.recent_sales(limit=10))
    win.cart = [{"id": pid, "name": "منتج TPE", "qty": 1, "price": 10.0,
                 "cost": 4.0}]
    try:
        win.do_pay()
        app.processEvents()
    finally:
        main_mod.TpePayDialog = orig_tpe_dlg2
        tpe_cfg.set_many({"pterm.enabled": True,
                          "pterm.adapter": "simulator",
                          "pterm.production_mode": False})
    check(len(db.recent_sales(limit=10)) == n_before11 + 1,
          "S11: معطّل = بيع عادي بلا نافذة TPE (skip)")
    ok("S11) TPE معطّل: skip كامل — لا نافذة ولا جلسة (سلوك اليوم)")

    # —— S12) استرداد بعد الانهيار ——
    # جلسة مجهولة جديدة عبر المتجر نفسه + فحص الاسترداد
    pt_reg.create = create_drop
    try:
        store_rec = tpe_co.payments_store(app_dir)
        mgr_r = tpe_co.build_manager(
            cfg(**{"pterm.adapter": "simulator",
                   "pterm.production_mode": False}), store_rec)
        req_r = tpe_co.make_request(33.0, cfg(**{
            "pterm.adapter": "simulator", "pterm.production_mode": False}))
        mgr_r.purchase(req_r)
    finally:
        pt_reg.create = orig_create
    captured["warn"].clear()
    win._tpe_recovery_check()
    app.processEvents()
    check(any(req_r.idempotency_key[:10] in w for w in captured["warn"]),
          "S12: الجلسة غير المنتهية أُعلِنت عند الفحص")
    check("لا إعادة إرسال تلقائية" in "".join(captured["warn"]),
          "S12: الرسالة تنص على غياب إعادة الإرسال التلقائية")
    ok("S12) استرداد بعد الانهيار: إعلان فقط — بلا إعادة إرسال")

    # تنظيف
    main_mod.PayDialog = orig_paydlg
    pt.transports.TcpTransport.open = orig_tcp_open
    win.close()

    print()
    if errors:
        print(f"=== {len(errors)} FAILURES ===")
        for e in errors:
            print(" -", e)
        return 1
    print("ALL OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
