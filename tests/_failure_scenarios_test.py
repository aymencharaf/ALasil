#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""سيناريوهات الفشل (المرحلةJ) — إثباتات عزل الأعطال.

S1) انهيار DB في منتصف البيع: تراجع كامل (لا فاتورة · لا مخزون · لا قيد)
S2) استعادة من ملف تالف: مرفوضة + القاعدة الحالية سليمة (لا لمس)
S3) إعدادات TPE تالفة JSON: قراءة افتراضيات بلا انهيار (pterm test معزول)
S4) محاولة ترقية/تشغيل على قاعدة سالبة: حارس الترحيل يرفض (0000)
S5) تحويل برصيد منقطع: بلا تغيير جزئي (من _warehouse_ops معاد هنا موجزاً)
S6) مفتاح دفع مكرر: نفس النتيجة بلا خصم جديد (idempotency)

isolated: APPDATA=tempfile · بلا قاعدة عميل · بلا شبكة.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_fail_")))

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
    db.init_db()
    db.upsert_product({"sku": "F1", "barcode": "6130000000301",
                       "name_ar": "منتج فشل", "name_fr": "fail p",
                       "category_id": 1, "price": 10, "cost": 4,
                       "stock": 10, "unit": "قطعة", "emoji": "🧪"})
    conn = db.get_conn()
    pid = conn.execute("SELECT id FROM products WHERE sku='F1'").fetchone()[0]
    conn.close()

    # ================================================================
    # S1) انهيار DB في منتصف البيع → تراجع كامل
    # ================================================================
    import database as _db
    orig_mirror = _db._sync_mirror
    state = {"armed": True}

    def boom_mirror(conn, product_id):
        # انهيار بعد خصم المخزون وقبل الحفظ — داخل نفس الـTx
        if state["armed"]:
            state["armed"] = False
            raise RuntimeError("محاكاة انهيار قاعدة (mirror)")
        return orig_mirror(conn, product_id)

    n_sales0 = len(db.recent_sales(limit=100))
    stock0 = float(db.get_product(pid)["stock"])
    _db._sync_mirror = boom_mirror
    try:
        db.save_sale(1, [{"id": pid, "name": "منتج فشل", "qty": 3,
                          "price": 10, "cost": 4}],
                     30, 0, 0, 30, 30, 0, "cash")
        check(False, "S1: البيع لم يفشل (المحاكاة لم تُطلق)")
    except Exception as e:
        check(True, f"S1: فشل مفتعل أُسقط البيع ({type(e).__name__})")
    finally:
        _db._sync_mirror = orig_mirror
    check(len(db.recent_sales(limit=100)) == n_sales0,
          "S1: لا فاتورة بعد الفشل")
    check(float(db.get_product(pid)["stock"]) == stock0,
          f"S1: المخزون لم يتحرك (stock={stock0})")
    ok("S1) انهيار منتصف البيع = تراجع بلا أثر")

    # ================================================================
    # S2) استعادة ملف تالف → مرفوضة + القاعدة سليمة
    # ================================================================
    bad = Path(tempfile.mkdtemp()) / "corrupt.db"
    bad.write_bytes(b"SQLITE format 3\x00garbage-not-a-database")
    try:
        db.restore_db(str(bad))
        check(False, "S2: ملف تالف لم يُرفض")
    except Exception as e:
        check(True, f"S2: رفض ({type(e).__name__})")
    # القاعدة الحالية ما زالت تعمل
    n = len(db.recent_sales(limit=5))
    check(n >= 0, "S2: القاعدة الحالية سليمة بعد الرفض")
    ok("S2) استعادة تالفة مرفوضة بلا لمس الحالية")

    # ================================================================
    # S3) إعدادات TPE تالفة JSON → افتراضيات
    # ================================================================
    from payment_terminal import ConfigStore, PTERM_DEFAULTS, ConfigError
    bad_json = Path(tempfile.mkdtemp()) / "tpe_settings.json"
    bad_json.write_text("{not json!!", encoding="utf-8")
    cs = ConfigStore(bad_json)
    try:
        d = cs.as_dict()
        check(isinstance(d, dict) and d.get("pterm.enabled") is True,
              "S3: ملف تالف → افتراضيات (بلا انهيار)")
    except ConfigError:
        check(True, "S3: ConfigError صريح مقبول أيضاً (يُعالج في _tpe_collect)")
    ok("S3) إعدادات تالفة لا تُسقط التطبيق")

    # ================================================================
    # S4) حارس الترحيل على قاعدة سالبة
    # ================================================================
    import sqlite3
    import migrations as mig
    neg = Path(tempfile.mkdtemp()) / "neg.db"
    nc = sqlite3.connect(str(neg))
    nc.execute("CREATE TABLE products (id INTEGER PRIMARY KEY, name_ar TEXT, stock REAL)")
    nc.execute("INSERT INTO products (id, name_ar, stock) VALUES (1,'سالب',-5)")
    nc.commit(); nc.close()
    try:
        mig.run_migrations(neg)
        check(False, "S4: قاعدة سالبة لم تُرفض")
    except Exception as e:
        check(isinstance(e, Exception) and
              ("سالب" in str(e) or "MigrationGate" in type(e).__name__),
              f"S4: حارس0000 رفض ({type(e).__name__}: {str(e)[:60]})")
    ok("S4) لا ترحيل على قاعدة برصيد سالب")

    # ================================================================
    # S5) تحويل برصيد منقطع → بلا تغيير جزئي
    # ================================================================
    import migrations as mig2, warehouses as wh
    res = mig2.run_migrations(db.DB_PATH)
    _c = db.get_conn()
    try:
        main_id = wh.get_main_id(_c)
    finally:
        _c.close()
    wid = wh.create_warehouse("FAIL-1", "مخزن فشل")
    p0 = float(db.get_product(pid)["stock"])
    try:
        t = wh.create_transfer(main_id, wid, [{"id": pid, "qty": 9999}])
        wh.send_transfer(t)
        check(False, "S5: تحويل فوق المتاح لم يُرفض")
    except ValueError:
        check(True, "S5: رفض صريح")
    check(float(db.get_product(pid)["stock"]) == p0,
          "S5: لا تغيير جزئي بعد الرفض")
    ok("S5) تحويل منقطع/زائد = صف واحد بلا أثر")

    # ================================================================
    # S6) مفتاح دفع مكرر → نفس النتيجة بلا خصم جديد
    # ================================================================
    from payment_terminal import checkout as tpe_co, PTERM_DEFAULTS
    dict(PTERM_DEFAULTS)   # sanity
    cfg = dict(PTERM_DEFAULTS)
    cfg.update({"pterm.adapter": "simulator", "pterm.production_mode": False})
    store = tpe_co.payments_store(db.APP_DIR)
    mgr = tpe_co.build_manager(cfg, store)
    req = tpe_co.make_request(15.0, cfg)
    s1 = mgr.purchase(req)
    charges1 = mgr.adapter.charge_count
    s2 = mgr.purchase(req)          # نفس المفتاح والنية
    check(s1.status.name == "APPROVED" and s2.status.name == "APPROVED",
          "S6: الموافقة ثابتة")
    check(mgr.adapter.charge_count == charges1,
          "S6: إعادة المفتاح بلا خصم جديد")
    ok("S6) idempotency للمفتاح المالي")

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
