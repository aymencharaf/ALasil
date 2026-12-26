#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""التزامن في طبقة المخازن (D1/D2) — خيطان حقيقيان + Barrier.

D1) send_transfer: خيطان متزامنان على نفس التحويل — بالضبط واحد ينجح
    (True) والآخر يُرفض، وحركة مخزون واحدة فقط لكل منتج.
D2) approve_inventory: خيطان متزامنان على نفس جلسة الجرد — واحد ينجح
    والآخر يُرفض، والفرق يُطبّق مرة واحدة فقط.
D2) receive_po: خيطان متزامنان على نفس أمر الشراء — واحد ينجح والآخر
    يُرفض، والاستلام يُطبّق مرة واحدة فقط.

التزام حقيقي: Barrier يُطلِق الخيطين معاً على نفس الحالة، كل نتيجة
تُجمع وتُحقَق (نجاح/رفض/عدد الحركات). عزلة تامة (SQLite مع APPDATA
مؤقت) — لا قواعد عملاء.
"""
import os
import sqlite3
import sys
import tempfile
import threading
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_wconc_")))

import database as db      # noqa: E402
import migrations          # noqa: E402
import warehouses as wh    # noqa: E402

errors = []


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def ok(msg):
    print(f"OK: {msg}")


def _run_two(fn_a, fn_b):
    """خيطان يُطلِقهما Barrier معاً — يُعيد [(res_a), (res_b)]."""
    barrier = threading.Barrier(2, timeout=10)
    out = [None, None]

    def _wrap(idx, fn):
        try:
            barrier.wait()
            out[idx] = ("ok", fn())
        except Exception as e:                      # الرفض = ValueError/RuntimeError
            out[idx] = ("raise", type(e).__name__, str(e))

    ths = [threading.Thread(target=_wrap, args=(0, fn_a)),
           threading.Thread(target=_wrap, args=(1, fn_b))]
    for t in ths:
        t.start()
    for t in ths:
        t.join(timeout=30)
    return out


def main():
    db.init_db()
    res = migrations.run_migrations(db.DB_PATH)
    check(not res.get("error") and not res.get("deferred"),
          "الترحيلات0000–0010: لا أخطاء ولا تأجيل")

    # ================= D1) send_transfer متزامن =================
    print("[D1] send_transfer — خيطان متزامنان")
    db.upsert_product({"sku": "WC1", "barcode": "6130000000901",
                       "name_ar": "منتج تزامن", "name_fr": "sync p",
                       "category_id": 1, "price": 10, "cost": 5,
                       "stock": 30, "unit": "قطعة", "emoji": "📦"})
    conn = db.get_conn()
    pid = conn.execute("SELECT id FROM products WHERE sku='WC1'").fetchone()[0]
    conn.close()
    conn = db.get_conn()
    main_id = wh.get_main_id(conn)
    conn.close()

    wid_extra = wh.create_warehouse("STO-C", "مخزن تزامن", user_id=1)
    tno = wh.create_transfer(main_id, wid_extra, [{"id": pid, "qty": 4}],
                              user_id=1, username="admin")
    r1, r2 = _run_two(lambda: wh.send_transfer(tno, user_id=1, username="a"),
                      lambda: wh.send_transfer(tno, user_id=1, username="b"))
    succ = [r for r in (r1, r2) if r[0] == "ok"]
    rais = [r for r in (r1, r2) if r[0] == "raise"]
    check(len(succ) == 1 and len(rais) == 1,
          f"بالضبط واحد نجح والآخر رُفض (succ={len(succ)} raise={len(rais)})")
    if rais:
        check(rais[0][1] in ("ValueError", "RuntimeError"),
              f"الرفض بواسطة ValueError/RuntimeError ({rais[0][1]})")

    conn = db.get_conn()
    p_stock = float(conn.execute("SELECT stock FROM products WHERE id=?",
                                 (pid,)).fetchone()[0])
    conn.close()
    check(abs(p_stock - 26) < 1e-9,
          f"products.stock خُصم 4 مرة واحدة فقط (={p_stock}, المتوقع 26)")
    mv = 0
    conn = db.get_conn()
    for row in conn.execute(
            "SELECT qty FROM stock_moves WHERE product_id=? AND note=?",
            (pid, tno)):
        mv += 1
    conn.close()
    check(mv == 2,
          f"حركات مخزون واحدة فقط للتحويل (صادر+وارد = 2، وجد {mv})")
    st = wh.list_transfers(status="sent")
    check(len(st) == 1 and st[0]["transfer_no"] == tno,
          "حالة التحويل sent مرة واحدة")
    ok("D1) send_transfer: خيطان → نجاح واحد · رفض واحد · حركة واحدة")

    # ================= D2) approve_inventory متزامن =================
    print("[D2] approve_inventory — خيطان متزامنان")
    db.upsert_product({"sku": "WC2", "barcode": "6130000000902",
                       "name_ar": "منتج جرد تزامن", "name_fr": "sync p2",
                       "category_id": 1, "price": 10, "cost": 5,
                       "stock": 30, "unit": "قطعة", "emoji": "📦"})
    conn = db.get_conn()
    pid2 = conn.execute("SELECT id FROM products WHERE sku='WC2'").fetchone()[0]
    conn.close()
    sno = wh.create_inventory(warehouse_id=None, user_id=1, username="admin")
    wh.add_inventory_item(sno, pid2, 20)   # diff = −10 → stock 30→20
    r1, r2 = _run_two(lambda: wh.approve_inventory(sno, user_id=1, username="a"),
                      lambda: wh.approve_inventory(sno, user_id=1, username="b"))
    succ = [r for r in (r1, r2) if r[0] == "ok"]
    rais = [r for r in (r1, r2) if r[0] == "raise"]
    check(len(succ) == 1 and len(rais) == 1,
          f"بالضبط واحد نجح والآخر رُفض (succ={len(succ)} raise={len(rais)})")
    if rais:
        check(rais[0][1] in ("ValueError", "RuntimeError"),
              f"الرفض بواسطة ValueError/RuntimeError ({rais[0][1]})")
    conn = db.get_conn()
    p_stock = float(conn.execute("SELECT stock FROM products WHERE id=?",
                                 (pid2,)).fetchone()[0])
    mv = conn.execute(
        "SELECT COUNT(*) FROM stock_moves WHERE product_id=? AND note=?",
        (pid2, sno)).fetchone()[0]
    conn.close()
    check(abs(p_stock - 20) < 1e-9,
          f"الفرق طُبّق مرة واحدة فقط (stock={p_stock}, المتوقع 20)")
    check(mv == 1, f"حركة جرد واحدة (وجد {mv})")
    ok("D2) approve_inventory: خيطان → نجاح واحد · رفض واحد · فرق واحد")

    # ================= D2) receive_po متزامن =================
    print("[D2+] receive_po — خيطان متزامنان")
    db.upsert_product({"sku": "WC3", "barcode": "6130000000903",
                       "name_ar": "منتج استلام تزامن", "name_fr": "sync p3",
                       "category_id": 1, "price": 10, "cost": 5,
                       "stock": 0, "unit": "قطعة", "emoji": "📦"})
    conn = db.get_conn()
    pid3 = conn.execute("SELECT id FROM products WHERE sku='WC3'").fetchone()[0]
    conn.close()
    po = wh.create_purchase_order(None, [{"id": pid3, "qty": 10, "cost": 5}],
                                  user_id=1, note="تزامن")
    r1, r2 = _run_two(lambda: wh.receive_po(po, user_id=1, username="a"),
                      lambda: wh.receive_po(po, user_id=1, username="b"))
    succ = [r for r in (r1, r2) if r[0] == "ok"]
    rais = [r for r in (r1, r2) if r[0] == "raise"]
    check(len(succ) == 1 and len(rais) == 1,
          f"بالضبط واحد نجح والآخر رُفض (succ={len(succ)} raise={len(rais)})")
    if rais:
        check(rais[0][1] in ("ValueError", "RuntimeError"),
              f"الرفض بواسطة ValueError/RuntimeError ({rais[0][1]})")
    conn = db.get_conn()
    p_stock = float(conn.execute("SELECT stock FROM products WHERE id=?",
                                 (pid3,)).fetchone()[0])
    mv = conn.execute(
        "SELECT COUNT(*) FROM stock_moves WHERE product_id=? AND kind='شراء'",
        (pid3,)).fetchone()[0]
    conn.close()
    check(abs(p_stock - 10) < 1e-9,
          f"الاستلام طُبّق مرة واحدة فقط (stock={p_stock}, المتوقع 10)")
    check(mv == 1, f"حركة شراء واحدة (وجد {mv})")
    ok("D2+) receive_po: خيطان → نجاح واحد · رفض واحد · استلام واحد")

    print(f"\nRESULT: FAIL={len(errors)}")
    print("ALL OK" if not errors else "HAS FAILURES")
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(2)
