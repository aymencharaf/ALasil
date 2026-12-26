#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""D3 — استرداد/ربط/تسوية الدفع (TPE) بعد فشل حفظ الفاتورة.

السيناريوهات الإلزامية:
· اعتماد الدفع ثم فشل حفظ الفاتورة → دفعة معتمدة غير مرتبطة (لا فاتورة
  وهمية · لا حذف · السلة محفوظة)
· إعادة تشغيل → الاسترداد يرى الدفعة المعتمدة غير المرتبطة
· رؤية الاسترداد (list_recovery يشمل approved-unlinked)
· لا إعادة إرسال تلقائية
· منع دفعة جديدة مكررة لنفس العملية قبل التسوية
· ربط لاحق ناجح بالفاتورة الصحيحة
· السلة محفوظة · لا فواتير مكررة

عزل: APPDATA=tempfile قبل import database · tpe_payments.db معزول ·
Qt offscreen · QMessageBox مُزوَّض (لا منبثقات حقيقية).
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_d3_")))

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
    from payment_terminal.simulator import SimulatorAdapter

    import main as main_mod

    captured = {"info": [], "warn": [], "crit": [], "ask": []}
    main_mod.QMessageBox.information = staticmethod(
        lambda *a, **k: captured["info"].append(str(a[2] if len(a) > 2 else a)))
    main_mod.QMessageBox.warning = staticmethod(
        lambda *a, **k: captured["warn"].append(str(a[2] if len(a) > 2 else a)))
    main_mod.QMessageBox.critical = staticmethod(
        lambda *a, **k: captured["crit"].append(str(a[2] if len(a) > 2 else a)))
    # تأكيد الدفعة الجديدة — الافتراضي No (منع) حتى يُقرر الاختبار
    main_mod.QMessageBox.question = staticmethod(
        lambda *a, **k: captured["ask"].append(str(a[2] if len(a) > 2 else a))
        or main_mod.QMessageBox.No)
    main_mod.receipt_mod.show_and_print = lambda *a, **k: None
    main_mod.receipt_mod.print_thermal_receipt = lambda *a, **k: None

    app_dir = db.APP_DIR
    tpe_cfg = ConfigStore(app_dir / "tpe_settings.json")
    tpe_cfg.set_many({
        "pterm.enabled": True, "pterm.adapter": "simulator",
        "pterm.production_mode": False, "pterm.currency": "DZD",
        "pterm.timeout_s": 30.0, "pterm.terminal_id": "SIM-D3",
    })

    user = {"id": 1, "username": "admin", "display_name": "مدير النظام",
            "role": "admin", "permissions": "all"}
    user = db.apply_role_permissions(user)
    win = main_mod.MainWindow(user)
    win.resize(1280, 800)
    win.show()
    app.processEvents()

    pid = db.upsert_product({"sku": "D3P", "barcode": "D3P",
                             "name_ar": "منتج D3", "name_fr": "prod d3",
                             "category_id": 1, "price": 10.0, "cost": 4.0,
                             "stock": 20, "unit": "قطعة", "emoji": "📦"})

    # تنفيذ متزامن لـ TpePayDialog (لا تعليق مودالي)
    orig_tpe_exec = main_mod.TpePayDialog.exec

    def sync_exec(self):
        if self.mgr.adapter.payment_source != "manual":
            self._start_device()
        return self.result()

    main_mod.TpePayDialog.exec = sync_exec

    class FakePay:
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

    # عداد رسوم الجهاز (للتحقق من عدم التكرار)
    charge = {"n": 0}
    orig_purchase = SimulatorAdapter.purchase

    def counting(self, request):
        charge["n"] += 1
        return orig_purchase(self, request)

    SimulatorAdapter.purchase = counting

    store = tpe_co.payments_store(app_dir)

    def cart_one():
        win.cart = [{"id": pid, "name": "منتج D3", "qty": 2, "price": 10.0,
                     "cost": 4.0}]
        win.refresh_cart()

    def sales_count():
        return len(db.recent_sales(limit=50))

    try:
        # ================= 1) اعتماد ثم فشل حفظ الفاتورة =================
        print("[1] اعتماد الدفع ثم فشل حفظ الفاتورة")
        orig_save = main_mod.db.save_sale
        main_mod.db.save_sale = (
            lambda *a, **k: (_ for _ in ()).throw(
                ValueError("تعذّر حفظ الفاتورة اختبارياً")))
        n0 = sales_count()
        cart_one()
        try:
            win.do_pay()
            app.processEvents()
        finally:
            main_mod.db.save_sale = orig_save
        n1 = sales_count()
        check(n1 == n0, f"لا فاتورة جديدة عند فشل الحفظ ({n1} == {n0})")
        check(charge["n"] == 1, f"الدفعة اُعتمدت مرة واحدة (charge={charge['n']})")
        rows = store.rows()
        approved_unlinked = [r for r in rows
                             if r["status"] == "approved"
                             and not (r.get("invoice_no") or "")]
        check(len(approved_unlinked) == 1,
              f"دفعة معتمدة غير مرتبطة واحدة (وجد {len(approved_unlinked)})")
        check(len(win.cart) == 1, "السلة محفوظة بعد فشل الحفظ")
        check(any("معتمدة غير مرتبطة" in m for m in
                  [win.statusBar().currentMessage()] + captured["warn"]),
              "رسالة توضح الدفعة المعتمدة غير المرتبطة")
        ok("[1] اعتماد+فشل حفظ: دفعة معتمدة غير مرتبطة · لا فاتورة · السلة محفوظة")

        # ================= 2) إعادة تشغيل: الاسترداد يرى الدفعة =================
        print("[2] إعادة تشغيل — رؤية الاسترداد")
        key = approved_unlinked[0]["idempotency_key"] if approved_unlinked else ""
        # مدير جديد من نفس الملف (يعكس إعادة تشغيل)
        store2 = tpe_co.payments_store(app_dir)
        recovery = store2.list_recovery()
        check(any(r["idempotency_key"] == key and
                  r.get("recovery_group") == "approved_unlinked"
                  for r in recovery),
              "list_recovery يرى approved-unlinked بعد إعادة التشغيل")
        check(any(r["idempotency_key"] == key for r in
                  store2.list_approved_unlinked()),
              "list_approved_unlinked يعزل الموافقة غير المرتبطة")
        ok("[2] إعادة تشغيل: الاسترداد يرى الدفعة المعتمدة غير المرتبطة")

        # ================= 3) رؤية الاسترداد في الفحص =================
        print("[3] فحص الاسترداد إعلان فقط")
        captured["warn"].clear()
        win._tpe_recovery_check()
        app.processEvents()
        joined = "".join(captured["warn"])
        check(key[:10] in joined, "الفحص يعلن الدفعة المعتمدة غير المرتبطة")
        check("لا إعادة إرسال تلقائية" in joined,
              "الفحص ينص على غياب إعادة الإرسال التلقائية")
        check("معتمدة بلا فاتورة" in joined,
              "الفحص يفرق الموافقة غير المرتبطة بوضوح")
        ok("[3] فحص الاسترداد: إعلان + لا إعادة إرسال تلقائية")

        # ================= 4) منع دفعة جديدة مكررة قبل التسوية =================
        print("[4] منع دفعة جديدة مكررة")
        c_before = charge["n"]
        captured["ask"].clear()
        cart_one()
        try:
            win.do_pay()
            app.processEvents()
        except Exception:
            pass
        check(charge["n"] == c_before,
              f"لا دفعة جديدة قبل التسوية (charge={charge['n']} == {c_before})")
        check(len(captured["ask"]) >= 1,
              "التأكيد عُرض على المشغّل قبل دفعة جديدة")
        check(sales_count() == n1, "لا فاتورة جديدة عند المنع")
        check(len(win.cart) == 1, "السلة محفوظة عند المنع")
        ok("[4] منع دفعة جديدة مكررة قبل التسوية (تأكيد صريح فقط)")

        # ================= 5) ربط لاحق ناجح بالفاتورة =================
        print("[5] ربط لاحق ناجح")
        # إنشاء فاتورة صحيحة لاحقاً (بيع عادي بدون جهاز) وربط الدفعة بها
        inv = db.save_sale(user["id"], [{"id": pid, "name": "منتج D3",
                                         "qty": 2, "price": 10.0, "cost": 4.0}],
                           20.0, 0, 0.0, 20.0, 20.0, 0.0, "cash")
        mgr2 = tpe_co.build_manager(
            dict(pt.PTERM_DEFAULTS, **{"pterm.adapter": "simulator",
                                        "pterm.production_mode": False}),
            store2)
        sess = mgr2.get(key)
        check(sess is not None and sess.status is PaymentStatus.APPROVED,
              "الدفعة المعاد تشغيلها ما زالت معتمدة")
        mgr2.link_invoice(key, inv)   # ربط لاحق ناجح
        row = store2.get(key)
        check(row["invoice_no"] == inv,
              f"الربط اللاحق نجح (invoice_no={row['invoice_no']})")
        check(len([r for r in store2.rows()
                   if r["status"] == "approved"
                   and r.get("invoice_no") == inv]) == 1,
              "فاتورة واحدة مرتبطة بالدفعة (لا تكرار)")
        ok("[5] ربط لاحق ناجح بالفاتورة الصحيحة · فاتورة واحدة")

        # ================= 6) لا فواتير مكررة =================
        print("[6] لا فواتير مكررة")
        invs = [s.get("invoice_no") for s in db.recent_sales(limit=50)]
        check(len(invs) == len(set(invs)),
              f"لا فواتير مكررة ({len(invs)} فواتير، {len(set(invs))} فريدة)")
        ok("[6] لا فواتير مكررة")

        print(f"\nRESULT: FAIL={len(errors)}")
        print("ALL OK" if not errors else "HAS FAILURES")
        return 1 if errors else 0
    finally:
        SimulatorAdapter.purchase = orig_purchase
        main_mod.TpePayDialog.exec = orig_tpe_exec
        main_mod.PayDialog = orig_paydlg
        win.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(2)
