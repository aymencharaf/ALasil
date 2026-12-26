#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""D3 نواة — استرداد/ربط/تسوية الدفع بدون Qt (معزول).

يغطي الجوهر الذي يعتمده حاجز do_pay وفحص الاسترداد، بلا PySide6:
· approved → غير مرتبط (invoice_no NULL) → list_recovery يشمل approved-unlinked
· list_approved_unlinked يعزله
· لا إعادة إرسال تلقائية: إعادة نفس المفتاح = replay بلا خصم جديد
· ربط لاحق ناجح بالفاتورة الصحيحة · فاتورة واحدة (لا تكرار)
· فشل حفظ الفاتورة = تراجع كامل داخلي (لا فاتورة جزئية)
· التمييز: Simulator (device) vs Manual (يدوي) محفوظ

عزل: SQLite مؤقت · لا قواعد عملاء · لا Qt.
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_d3core_")))

import database as db          # noqa: E402
import migrations              # noqa: E402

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
    db.init_db()
    res = migrations.run_migrations(db.DB_PATH)
    check(not res.get("error") and not res.get("deferred"),
          "الترحيلات0000–0010: لا أخطاء ولا تأجيل")

    import payment_terminal as pt
    from payment_terminal import checkout as tpe_co
    from payment_terminal import PaymentStatus
    from payment_terminal.simulator import SimulatorAdapter
    from payment_terminal.manual import ManualAdapter
    from payment_terminal.manager import TerminalManager
    from payment_terminal.storage import PaymentStore, create_table

    work = Path(tempfile.mkdtemp(prefix="d3core_"))
    p = work / "tpe.db"
    conn = sqlite3.connect(str(p))
    create_table(conn)
    conn.close()
    store = PaymentStore(p)

    # ================= 1) اعتماد → غير مرتبط → الاسترداد =================
    print("[1] اعتماد → غير مرتبط → الاسترداد")
    sim = SimulatorAdapter(behavior="approve")
    mgr = TerminalManager(sim, allow_non_production=True, store=store)
    from payment_terminal.base import PaymentRequest
    req = PaymentRequest(amount_minor=1999, idempotency_key="d3-k1",
                         currency="DZD")
    sess = mgr.purchase(req)
    check(sess.status is PaymentStatus.APPROVED, "المحاكي وافق")
    row = store.get("d3-k1")
    check(row["status"] == "approved", "الصف approved في المتجر")
    check(not (row.get("invoice_no") or ""),
          "الدفعة المعتمدة غير مرتبطة (invoice_no NULL)")
    recovery = store.list_recovery()
    check(any(r["idempotency_key"] == "d3-k1" and
              r.get("recovery_group") == "approved_unlinked"
              for r in recovery),
          "list_recovery يشمل approved-unlinked")
    check(any(r["idempotency_key"] == "d3-k1" for r in
              store.list_approved_unlinked()),
          "list_approved_unlinked يعزل الموافقة غير المرتبطة")
    check(not any(r["idempotency_key"] == "d3-k1" for r in
                  store.list_non_final()),
          "list_non_final لا يشمل approved (منتهية)")
    ok("[1] اعتماد → غير مرتبط → list_recovery/list_approved_unlinked")

    # ================= 2) لا إعادة إرسال تلقائية =================
    print("[2] لا إعادة إرسال تلقائية")
    charge_before = sim.charge_count
    sess2 = mgr.purchase(req)          # نفس المفتاح + نفس النية → replay
    check(sess2.status is PaymentStatus.APPROVED, "إعادة التقديم تعيد النتيجة")
    check(sim.charge_count == charge_before,
          "replay بلا خصم جديد (لا إعادة إرسال تلقائي)")
    ok("[2] إعادة المفتاح = replay بلا خصم جديد")

    # ================= 3) ربط لاحق ناجح =================
    print("[3] ربط لاحق ناجح")
    mgr.link_invoice("d3-k1", "INV-D3-1")
    check(store.get("d3-k1")["invoice_no"] == "INV-D3-1",
          "الربط اللاحق نجح (invoice_no)")
    # الربط المكرر بنفس الفاتورة = إعادة عرض آمنة
    mgr.link_invoice("d3-k1", "INV-D3-1")
    check(store.get("d3-k1")["invoice_no"] == "INV-D3-1",
          "ربط مكرر بنفس الفاتورة آمن (لا تغيير)")
    # بعد الربط، لا يظهر في الاسترداد كـ unlinked
    check(not any(r["idempotency_key"] == "d3-k1" for r in
                  store.list_approved_unlinked()),
          "الدفعة المرتبطة لا تظهر في approved-unlinked")
    ok("[3] ربط لاحق ناجح · ربط مكرر آمن · لا يظهر في الاسترداد")

    # ================= 4) فشل حفظ الفاتورة = تراجع كامل =================
    print("[4] فشل حفظ الفاتورة = تراجع كامل")
    pid = db.upsert_product({"sku": "D3C", "barcode": "D3C",
                             "name_ar": "منتج D3C", "name_fr": "p d3c",
                             "category_id": 1, "price": 10.0, "cost": 4.0,
                             "stock": 5, "unit": "قطعة", "emoji": "📦"})
    stock_before = float(db.get_product(pid)["stock"])
    n0 = len(db.recent_sales(limit=50))
    try:
        # كمية تفوق المخزون → save_sale يرفع ValueError ويتراجع كاملاً
        db.save_sale(1, [{"id": pid, "name": "منتج D3C", "qty": 999,
                          "price": 10.0, "cost": 4.0}],
                     9990.0, 0, 0.0, 9990.0, 9990.0, 0.0, "cash")
        check(False, "save_sale فوق المخزون لم يُرفض")
    except ValueError:
        check(True, "save_sale فوق المخزون → ValueError")
    n1 = len(db.recent_sales(limit=50))
    check(n1 == n0, f"لا فاتورة جزئية عند الرفض ({n1} == {n0})")
    check(float(db.get_product(pid)["stock"]) == stock_before,
          "المخزون لم يتغير عند الرفض (تراجع كامل)")
    ok("[4] فشل حفظ الفاتورة = تراجع كامل (لا فاتورة جزئية · لا تغيير مخزون)")

    # ================= 5) تميز Simulator/Manual محفوظ =================
    print("[5] تميز Simulator/Manual")
    man = ManualAdapter()
    mgr_m = TerminalManager(man, store=store)
    check(mgr_m.adapter.payment_source == "manual",
          "ManualAdapter = يدوي")
    check(sim.payment_source == "device", "SimulatorAdapter = device")
    ok("[5] Simulator=device · Manual=manual محفوظ")

    print(f"\nRESULT: FAIL={len(errors)}")
    print("ALL OK" if not errors else "HAS FAILURES")
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(2)
