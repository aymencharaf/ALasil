# -*- coding: utf-8 -*-
"""وحدة المخازن — المرآة المركزية لـ products.stock (ERP 2.0 · §7.1/§7.3).

الثابت المركزي (D5/D9):
    products.stock ≡ warehouse_stock.qty WHERE warehouse_id = MAIN

قواعد الوحدة (إلزامية):
· sqlite3 فقط — **لا استيراد database** (منع التدوير: database سيستوردها لاحقاً)
  **ولا أي آثار جانبية عند الاستيراد** — لا اتصالات ولا قراءة ملفات عند import
· sync_main_stock(conn, product_id): تُستدعى **داخل نفس الـTransaction** التي
  حركت products.stock — وترفع الاستثناءات ولا تخفي أخطاء القاعدة (الفشل =
  رفع ⇒ rollback ⇒ لا انحراف بين المرآتين)
· لا تعدّل products.stock إطلاقاً (قراءة فقط منها)
· reconcile_stock: كاشف **بلا أي تعديل تلقائي** (§7.3.4)
· سياسة NULL: COALESCE(stock, 0) — نفس سياسة بوابة0000 و0010 (§6.2)
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

__all__ = ["MAIN_CODE", "MARGIN_DEFAULT", "get_main_id",
           "sync_main_stock", "reconcile_stock",
           "list_warehouses", "create_warehouse", "set_warehouse_active",
           "warehouse_balances", "create_transfer", "send_transfer",
           "list_transfers", "create_inventory", "add_inventory_item",
           "approve_inventory", "list_inventory", "create_purchase_order",
           "receive_po", "list_purchase_orders"]

MAIN_CODE = "MAIN"          # يُحدَّد بالكود لا بمعرف ثابت (0001 ينشئه)
MARGIN_DEFAULT = 1e-6       # هامش تطابق M4 — نفسه في تحقق0010


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_main_id(conn: sqlite3.Connection) -> int:
    """معرف المخزن MAIN بحثاً عن الكود — يستثني الجدول الغائب أو الصف الناقص."""
    row = conn.execute(
        "SELECT id FROM warehouses WHERE code = ?", (MAIN_CODE,)
    ).fetchone()
    if row is None:
        raise RuntimeError(
            f"المخزن {MAIN_CODE} غير موجود — لا مرآة بلا مخزن أساسي "
            "(شغّل0001_warehouses أولاً)")
    return int(row[0])


def sync_main_stock(conn: sqlite3.Connection, product_id: int) -> None:
    """مرآة products.stock → warehouse_stock[MAIN] داخل معاملة المستدعي.

    · قراءة فقط من products (لا UPDATE/INSERT على products إطلاقاً)
    · UPSERT على UNIQUE (warehouse_id, product_id): إنشاء صف غائب أو تحديث
      qty + updated_at للصف القائم
    · NULL في products.stock ⇒ 0 (سياسة COALESCE)
    · أي خطأ (منتج مفقود · MAIN مفقود · CHECK · قيد مخالف) يُرفع كما هو —
      المستدعي يقوم بالـrollback فلا يبقى تغيير جزئي في أي مرآة
    """
    row = conn.execute(
        "SELECT stock FROM products WHERE id = ?", (product_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"منتج غير موجود للمرآة: {product_id}")
    qty = float(row[0] or 0)            # COALESCE(stock, 0)
    main_id = get_main_id(conn)
    conn.execute(
        """INSERT INTO warehouse_stock (warehouse_id, product_id, qty, updated_at)
           VALUES (?, ?, ?, ?)
           ON CONFLICT (warehouse_id, product_id)
           DO UPDATE SET qty = excluded.qty,
                         updated_at = excluded.updated_at""",
        (main_id, int(product_id), qty, _now()),
    )


def reconcile_stock(conn: sqlite3.Connection,
                    margin: float = MARGIN_DEFAULT) -> dict:
    """تقرير فروقات products.stock ↔ warehouse_stock[MAIN] — بلا أي تعديل.

    · يقارن كل منتج (بما فيه غير النشط) برصيده في MAIN
    · |delta| < margin ⇒ مطابق؛ صف MAIN غائب ⇒ فرق (missing_main_row) —
      يكشف حالة ما قبل0010 بوضوح
    · لا يكتب شيئاً في أي جدول إطلاقاً (قراءة فقط)
    """
    main_id = get_main_id(conn)
    rows = conn.execute(
        """SELECT p.id, p.name_ar, p.stock,
                  (SELECT s.qty FROM warehouse_stock s
                    WHERE s.warehouse_id = ? AND s.product_id = p.id) AS main_qty
             FROM products p
            ORDER BY p.id""",
        (main_id,),
    ).fetchall()
    diffs: list[dict[str, Any]] = []
    checked = 0
    for r in rows:
        checked += 1
        expected = float(r[2] or 0)     # COALESCE(stock, 0)
        raw = r[3]
        if raw is None:
            diffs.append({
                "product_id": int(r[0]), "name_ar": r[1],
                "products_stock": expected, "main_qty": None,
                "delta": None, "reason": "missing_main_row",
            })
            continue
        actual = float(raw)
        delta = actual - expected
        if abs(delta) >= margin:
            diffs.append({
                "product_id": int(r[0]), "name_ar": r[1],
                "products_stock": expected, "main_qty": actual,
                "delta": delta, "reason": "qty_mismatch",
            })
    return {
        "main_id": main_id,
        "margin": float(margin),
        "checked": checked,
        "diff_count": len(diffs),
        "diffs": diffs,
    }

# =====================================================================
# طبقة التشغيل (المرحلةC) — مخازن · تحويلات · جرد · أوامر شراء
# ---------------------------------------------------------------------
# · الجداول من ترحيلات0001–0006 — الدوال **لا تنشئ جداول** ولا ترقّي
#   (غياب جدول = رسالة صريحة تشغّل الترحيلات · لا0011 · لا إنشاء خارج
#   المعمارية)
# · منع السالب: فحص صريح برسالة عربية + CHECK(qty>=0) في القاعدة
# · products.stock ≡ warehouse_stock[MAIN]: أي لمس لـMAIN يحدّث
#   products.stock أولاً ثم sync_main_stock يعيد الإلزام (§7.2)
# · استيراد database **كسول داخل الدوال فقط** (لا دورة عند الاستيراد —
#   database يستدعي هذا الوحدة كسولاً داخل _sync_mirror)
# =====================================================================


def _ops_conn():
    import database as _db
    return _db.get_conn()


def _require_table(conn, name):
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,)).fetchone()
    if not row:
        raise RuntimeError(
            f"جدول {name} غير موجود — طبّق الترحيلات (0001–0006) أولاً")


def _seq_no(conn, table, col, prefix):
    day = datetime.now().strftime("%Y%m%d")
    n = conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE {col} LIKE ?",
        (f"{prefix}{day}-%",)).fetchone()[0]
    return f"{prefix}{day}-{n + 1:03d}"


def _wh_qty(conn, wid, pid) -> float:
    row = conn.execute(
        "SELECT qty FROM warehouse_stock WHERE warehouse_id=? AND product_id=?",
        (wid, pid)).fetchone()
    return float(row[0]) if row else 0.0


def _wh_set(conn, wid, pid, new_qty):
    """كتابة رصيد مخزن — يرفض السالب برسالة واضحة (CHECK يحمي أيضاً)."""
    if new_qty < -1e-9:
        raise ValueError(
            "رصيد المخزن لا يمكن أن يكون سالباً "
            f"(warehouse={wid} product={pid} qty={new_qty})")
    conn.execute(
        """INSERT INTO warehouse_stock (warehouse_id, product_id, qty, updated_at)
           VALUES (?,?,?,?)
           ON CONFLICT (warehouse_id, product_id)
           DO UPDATE SET qty=excluded.qty, updated_at=excluded.updated_at""",
        (wid, pid, max(new_qty, 0.0), _now()))


def _set_main_stock(conn, pid, new_qty):
    """تحديث products.stock (الماستر) + المرآة في نفس المعاملة."""
    if new_qty < -1e-9:
        raise ValueError(f"المخزون لا يمكن أن يكون سالباً (product={pid})")
    conn.execute("UPDATE products SET stock=? WHERE id=?",
                 (max(new_qty, 0.0), pid))
    sync_main_stock(conn, pid)


def _audit(conn, action, **kw):
    try:
        import audit as _audit_mod
    except ImportError:
        return False
    return _audit_mod.audit(conn, action, **kw)


def list_warehouses() -> list[dict]:
    """كل المخازن (نشطها ومعطّلها) مع أعداد المنتجات المخزّنة."""
    _db_needed = _ops_conn
    conn = _ops_conn()
    try:
        _require_table(conn, "warehouses")
        rows = conn.execute(
            """SELECT w.*,
                      (SELECT COUNT(*) FROM warehouse_stock s
                        WHERE s.warehouse_id=w.id AND s.qty<>0) AS skus
               FROM warehouses w ORDER BY w.is_default DESC, w.id""").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_warehouse(code, name, address="", user_id=None) -> int:
    code = (code or "").strip().upper()
    if not code or not (name or "").strip():
        raise ValueError("الكود والاسم إلزاميان")
    conn = _ops_conn()
    try:
        _require_table(conn, "warehouses")
        try:
            cur = conn.execute(
                "INSERT INTO warehouses (code, name, is_default, active, address, created_at) "
                "VALUES (?,?,0,1,?,?)",
                (code, name.strip(), address or "", _now()))
        except sqlite3.IntegrityError:
            raise ValueError(f"كود المخزن مستخدم: {code}")
        _audit(conn, "warehouse.create", entity="warehouses",
               entity_id=cur.lastrowid, user_id=user_id,
               after={"code": code, "name": name.strip()})
        conn.commit()
        return cur.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def set_warehouse_active(wid, active, user_id=None) -> bool:
    conn = _ops_conn()
    try:
        _require_table(conn, "warehouses")
        row = conn.execute("SELECT code, name FROM warehouses WHERE id=?",
                           (wid,)).fetchone()
        if not row:
            raise ValueError("مخزن غير موجود")
        if int(wid) == get_main_id(conn):
            raise ValueError("لا يُعطَّل المخزن الرئيسي")
        conn.execute("UPDATE warehouses SET active=? WHERE id=?",
                     (1 if active else 0, wid))
        _audit(conn, "warehouse.update", entity="warehouses", entity_id=wid,
               user_id=user_id,
               after={"code": row[0], "active": bool(active)})
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def warehouse_balances(warehouse_id=None, product_id=None) -> list[dict]:
    """أرصدة (مخزن × منتج) — يشمل الصفوف الغائبة كصفر عند طلب منتج."""
    conn = _ops_conn()
    try:
        _require_table(conn, "warehouse_stock")
        sql = """SELECT s.warehouse_id, w.code AS warehouse_code,
                        s.product_id, p.sku, p.name_ar, s.qty, s.updated_at
                 FROM warehouse_stock s
                 JOIN warehouses w ON w.id=s.warehouse_id
                 JOIN products p ON p.id=s.product_id
                 WHERE 1=1"""
        args = []
        if warehouse_id is not None:
            sql += " AND s.warehouse_id=?"
            args.append(warehouse_id)
        if product_id is not None:
            sql += " AND s.product_id=?"
            args.append(product_id)
        sql += " ORDER BY w.is_default DESC, w.id, p.name_ar"
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


# ---------------------------------------------------------------------
# التحويلات (0005) — draft → sent · شرط4.4: لا تحويل لنفس المخزن
# ---------------------------------------------------------------------
def create_transfer(from_id, to_id, items, user_id=None,
                    username="", note="") -> str:
    """إنشاء تحويل (مسودة) — items: [{id|product_id, qty}]."""
    if not items:
        raise ValueError("التحويل يحتاج بنوداً")
    if int(from_id) == int(to_id):
        raise ValueError("لا تحويل إلى نفس المخزن (شرط4.4)")
    conn = _ops_conn()
    try:
        _require_table(conn, "stock_transfers")
        for w in (from_id, to_id):
            r = conn.execute("SELECT active FROM warehouses WHERE id=?",
                             (w,)).fetchone()
            if not r or not r[0]:
                raise ValueError("مخزن غير موجود أو معطّل")
        tno = _seq_no(conn, "stock_transfers", "transfer_no", "TRF-")
        cur = conn.execute(
            """INSERT INTO stock_transfers
               (transfer_no, from_warehouse_id, to_warehouse_id, status,
                note, created_at, created_by, created_by_name)
               VALUES (?,?,?,'draft',?,?,?,?)""",
            (tno, from_id, to_id, note or "", _now(),
             user_id, username or ""))
        tid = cur.lastrowid
        for it in items:
            pid = int(it.get("id") or it.get("product_id"))
            qty = float(it.get("qty") or 0)
            if qty <= 0:
                raise ValueError("كمية التحويل يجب أن تكون موجبة")
            if not conn.execute("SELECT 1 FROM products WHERE id=?",
                                (pid,)).fetchone():
                raise ValueError(f"منتج غير موجود: {pid}")
            conn.execute(
                "INSERT INTO stock_transfer_items (transfer_id, product_id, qty) "
                "VALUES (?,?,?)", (tid, pid, qty))
        _audit(conn, "stock.transfer.create", entity="stock_transfers",
               entity_id=tno, user_id=user_id,
               after={"from": from_id, "to": to_id, "items": len(items)})
        conn.commit()
        return tno
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def send_transfer(transfer_no, user_id=None, username="") -> bool:
    """اعتماد وإرسال: خصم المصدر + إضافة الوجهة في معاملة واحدة (§B).

    · رصيد مصدر غير كافٍ → ValueError بلا أي تغيير
    · لمس MAIN يحدّث products.stock ثم sync_main_stock (§7.2)
    · idempotent: مُرسل سابقاً → ValueError (لا ازدواج)
    · التزامن (D1): كل القراءات والفحوص داخل BEGIN IMMEDIATE + تحديث
      الحالة شرطياً (status='draft') مع فحص rowcount — خيطان متزامنان
      على نفس التحويل: واحد ينجح والآخر يُرفض، وحركة مخزون واحدة فقط.
    """
    conn = _ops_conn()
    try:
        _require_table(conn, "stock_transfers")
        conn.execute("BEGIN IMMEDIATE")
        t = conn.execute(
            "SELECT * FROM stock_transfers WHERE transfer_no=?",
            (transfer_no,)).fetchone()
        if not t:
            raise ValueError("تحويل غير موجود")
        if t["status"] != "draft":
            raise ValueError(f"تحويل بحالة {t['status']} لا يُرسل مجدداً")
        items = conn.execute(
            "SELECT product_id, qty FROM stock_transfer_items WHERE transfer_id=?",
            (t["id"],)).fetchall()
        if not items:
            raise ValueError("تحويل بلا بنود")
        main_id = get_main_id(conn)
        frm, to = int(t["from_warehouse_id"]), int(t["to_warehouse_id"])
        for it in items:
            pid, qty = int(it["product_id"]), float(it["qty"])
            avail = _wh_qty(conn, frm, pid)
            if avail + 1e-9 < qty:
                p = conn.execute("SELECT name_ar FROM products WHERE id=?",
                                 (pid,)).fetchone()
                raise ValueError(
                    f"رصيد غير كافٍ في المصدر: {p[0] if p else pid} "
                    f"(المتاح {avail:g} · المطلوب {qty:g})")
            # خصم المصدر
            if frm == main_id:
                pstock = conn.execute(
                    "SELECT stock FROM products WHERE id=?",
                    (pid,)).fetchone()[0]
                _set_main_stock(conn, pid, float(pstock or 0) - qty)
            else:
                _wh_set(conn, frm, pid, avail - qty)
            # إضافة الوجهة
            if to == main_id:
                pstock = conn.execute(
                    "SELECT stock FROM products WHERE id=?",
                    (pid,)).fetchone()[0]
                _set_main_stock(conn, pid, float(pstock or 0) + qty)
            else:
                _wh_set(conn, to, pid, _wh_qty(conn, to, pid) + qty)
            # حركة مخزون للتتبّع (مصدر سالب · وجهة موجب)
            now = _now()
            conn.execute(
                "INSERT INTO stock_moves (created_at, product_id, kind, qty, note) "
                "VALUES (?,?,?,?,?)",
                (now, pid, "تحويل صادر", -qty, transfer_no))
            conn.execute(
                "INSERT INTO stock_moves (created_at, product_id, kind, qty, note) "
                "VALUES (?,?,?,?,?)",
                (now, pid, "تحويل وارد", qty, transfer_no))
        cur = conn.execute(
            """UPDATE stock_transfers SET status='sent', sent_at=?,
               sent_by=?, sent_by_name=? WHERE id=? AND status='draft'""",
            (_now(), user_id, username or "", t["id"]))
        if cur.rowcount != 1:
            raise RuntimeError(
                f"تحويل {transfer_no} لم يعد مسودةً عند الاعتماد — "
                "abort ولن يتغير شيء")
        _audit(conn, "stock.transfer.send", entity="stock_transfers",
               entity_id=transfer_no, user_id=user_id,
               after={"items": len(items)})
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_transfers(status=None) -> list[dict]:
    conn = _ops_conn()
    try:
        _require_table(conn, "stock_transfers")
        sql = """SELECT t.*,
                        (SELECT COUNT(*) FROM stock_transfer_items i
                          WHERE i.transfer_id=t.id) AS items,
                        fw.code AS from_code, tw.code AS to_code
                 FROM stock_transfers t
                 JOIN warehouses fw ON fw.id=t.from_warehouse_id
                 JOIN warehouses tw ON tw.id=t.to_warehouse_id"""
        args = []
        if status:
            sql += " WHERE t.status=?"
            args.append(status)
        sql += " ORDER BY t.id DESC LIMIT 200"
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


# ---------------------------------------------------------------------
# الجرد (0004) — draft → approved · يُطبَّق الفرق فوراً
# ---------------------------------------------------------------------
def create_inventory(warehouse_id=None, note="", user_id=None,
                     username="", scope="all", category_id=None) -> str:
    conn = _ops_conn()
    try:
        _require_table(conn, "inventory_sessions")
        if warehouse_id is not None:
            r = conn.execute("SELECT active FROM warehouses WHERE id=?",
                             (warehouse_id,)).fetchone()
            if not r or not r[0]:
                raise ValueError("مخزن غير موجود أو معطّل")
        sno = _seq_no(conn, "inventory_sessions", "session_no", "CNT-")
        conn.execute(
            """INSERT INTO inventory_sessions
               (session_no, scope, category_id, warehouse_id, status, note,
                created_at, created_by, created_by_name)
               VALUES (?,?,?,?,'draft',?,?,?,?)""",
            (sno, scope, category_id, warehouse_id, note or "", _now(),
             user_id, username or ""))
        _audit(conn, "inventory.create", entity="inventory_sessions",
               entity_id=sno, user_id=user_id,
               after={"warehouse": warehouse_id})
        conn.commit()
        return sno
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def add_inventory_item(session_no, product_id, actual_qty) -> None:
    """إضافة/تحديث بنود جرد — system_qty تُلتقط لحظة العد."""
    conn = _ops_conn()
    try:
        _require_table(conn, "inventory_session_items")
        s = conn.execute(
            "SELECT * FROM inventory_sessions WHERE session_no=?",
            (session_no,)).fetchone()
        if not s:
            raise ValueError("جلسة جرد غير موجودة")
        if s["status"] != "draft":
            raise ValueError("الجلسة ليست مسودة")
        main_id = get_main_id(conn)
        wid = s["warehouse_id"] or main_id
        if int(wid) == main_id:
            row = conn.execute("SELECT stock FROM products WHERE id=?",
                               (product_id,)).fetchone()
            system = float(row[0] or 0) if row else 0.0
        else:
            system = _wh_qty(conn, int(wid), int(product_id))
        actual = float(actual_qty)
        if actual < 0:
            raise ValueError("الكمية المعدودة لا تكون سالبة")
        diff = actual - system
        conn.execute(
            """INSERT INTO inventory_session_items
               (session_id, product_id, system_qty, actual_qty, diff)
               VALUES (?,?,?,?,?)
               ON CONFLICT (session_id, product_id)
               DO UPDATE SET system_qty=excluded.system_qty,
                             actual_qty=excluded.actual_qty,
                             diff=excluded.diff""",
            (s["id"], product_id, system, actual, diff))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def approve_inventory(session_no, user_id=None, username="") -> bool:
    """اعتماد الجرد وتطبيق الفروقات فوراً (مخزن + مرآة + حركات).

    التزامن (D2): كل القراءات والفحوص داخل BEGIN IMMEDIATE + تحديث
    الحالة شرطياً (status='draft') مع فحص rowcount — خيطان متزامنان
    على نفس الجلسة: واحد ينجح والآخر يُرفض، وحركة مخزون واحدة فقط.
    """
    conn = _ops_conn()
    try:
        _require_table(conn, "inventory_sessions")
        conn.execute("BEGIN IMMEDIATE")
        s = conn.execute(
            "SELECT * FROM inventory_sessions WHERE session_no=?",
            (session_no,)).fetchone()
        if not s:
            raise ValueError("جلسة جرد غير موجودة")
        if s["status"] != "draft":
            raise ValueError(f"الجلسة {s['status']} لا تُعتمد مجدداً")
        items = conn.execute(
            "SELECT * FROM inventory_session_items WHERE session_id=?",
            (s["id"],)).fetchall()
        if not items:
            raise ValueError("جلسة جرد بلا بنود")
        main_id = get_main_id(conn)
        wid = int(s["warehouse_id"] or main_id)
        for it in items:
            pid, diff = int(it["product_id"]), float(it["diff"])
            if abs(diff) < 1e-9:
                continue
            if wid == main_id:
                pstock = conn.execute(
                    "SELECT stock FROM products WHERE id=?",
                    (pid,)).fetchone()[0]
                _set_main_stock(conn, pid, float(pstock or 0) + diff)
            else:
                _wh_set(conn, wid, pid, _wh_qty(conn, wid, pid) + diff)
            conn.execute(
                "INSERT INTO stock_moves (created_at, product_id, kind, qty, note) "
                "VALUES (?,?,?,?,?)",
                (_now(), pid, "جرد", diff, session_no))
        cur = conn.execute(
            """UPDATE inventory_sessions SET status='approved',
               approved_at=?, approved_by=?, approved_by_name=?
               WHERE id=? AND status='draft'""",
            (_now(), user_id, username or "", s["id"]))
        if cur.rowcount != 1:
            raise RuntimeError(
                f"جلسة الجرد {session_no} لم تعد مسودةً عند الاعتماد — "
                "abort ولن يتغير شيء")
        _audit(conn, "inventory.approve", entity="inventory_sessions",
               entity_id=session_no, user_id=user_id,
               after={"items": len(items)})
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_inventory(status=None) -> list[dict]:
    conn = _ops_conn()
    try:
        _require_table(conn, "inventory_sessions")
        sql = """SELECT s.*,
                        (SELECT COUNT(*) FROM inventory_session_items i
                          WHERE i.session_id=s.id) AS items
                 FROM inventory_sessions s"""
        args = []
        if status:
            sql += " WHERE s.status=?"
            args.append(status)
        sql += " ORDER BY s.id DESC LIMIT 200"
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


# ---------------------------------------------------------------------
# أوامر الشراء (0006) — draft|ordered → partial|received · شرط4.7/4.9
# ---------------------------------------------------------------------
def create_purchase_order(supplier_id, items, user_id=None, note="") -> str:
    if not items:
        raise ValueError("أمر الشراء يحتاج بنوداً")
    conn = _ops_conn()
    try:
        _require_table(conn, "purchase_orders")
        if supplier_id and not conn.execute(
                "SELECT 1 FROM suppliers WHERE id=?", (supplier_id,)).fetchone():
            raise ValueError("مورّد غير موجود")
        po_no = _seq_no(conn, "purchase_orders", "po_no", "PO-")
        total = 0.0
        cur = conn.execute(
            """INSERT INTO purchase_orders
               (po_no, supplier_id, status, total, note, created_at, created_by)
               VALUES (?,?, 'draft', 0, ?,?,?)""",
            (po_no, supplier_id, note or "", _now(), user_id))
        poid = cur.lastrowid
        for it in items:
            name = it.get("name") or ""
            qty = float(it.get("qty") or 0)
            cost = float(it.get("cost") or 0)
            pid = it.get("id") or it.get("product_id")
            if qty <= 0 or cost < 0:
                raise ValueError("كمية الأمر موجبة وكلفة غير سالبة")
            if pid and not conn.execute(
                    "SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
                raise ValueError(f"منتج غير موجود: {pid}")
            if not name and pid:
                name = conn.execute(
                    "SELECT name_ar FROM products WHERE id=?",
                    (pid,)).fetchone()[0]
            if not name:
                raise ValueError("اسم البند مطلوب لعدم ربطه بمنتج")
            total += qty * cost
            conn.execute(
                """INSERT INTO purchase_order_items
                   (po_id, product_id, name, qty_ordered, qty_received, cost)
                   VALUES (?,?,?,?,0,?)""",
                (poid, pid, name, qty, cost))
        conn.execute("UPDATE purchase_orders SET total=? WHERE id=?",
                     (total, poid))
        _audit(conn, "purchase.order", entity="purchase_orders",
               entity_id=po_no, user_id=user_id,
               after={"total": total, "items": len(items)})
        conn.commit()
        return po_no
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def receive_po(poid, qtys=None, user_id=None, username="", note="") -> str:
    """استلام (كامل أو جزئي) — سند + بنود + مخزون + دين مورد + مرآة + حركات.

    qtys: {po_item_id: qty} · None = كامل المتبقي · شرط4.9: لا تجاوز المطلوب
    · شرط4.7: لكل سند بنوده (UNIQUE receipt_id, po_item_id)
    · المخزون يدخل MAIN (products.stock + المرآة §7.2)
    · دين المورّد += قيمة الاستلام (فاتورة مورّد معلّقة)
    """
    conn = _ops_conn()
    try:
        _require_table(conn, "purchase_receipts")
        conn.execute("BEGIN IMMEDIATE")
        po = conn.execute("SELECT * FROM purchase_orders WHERE id=? OR po_no=?",
                          (poid, poid)).fetchone()
        if not po:
            raise ValueError("أمر شراء غير موجود")
        if po["status"] in ("received", "cancelled"):
            raise ValueError(f"الأمر {po['status']} — لا استلام مجدداً")
        poid = po["id"]
        items = conn.execute(
            "SELECT * FROM purchase_order_items WHERE po_id=?",
            (poid,)).fetchall()
        plan = {}
        for it in items:
            remaining = float(it["qty_ordered"]) - float(it["qty_received"])
            q = (qtys or {}).get(it["id"], remaining)
            q = float(q)
            if q <= 0:
                continue
            if q > remaining + 1e-9:
                raise ValueError(
                    f"شرط4.9: استلام {q:g} يتجاوز المتبقي {remaining:g} "
                    f"للبند {it['name']}")
            plan[it["id"]] = (it, q)
        if not plan:
            raise ValueError("لا كمية متبقية للاستلام")
        rno = _seq_no(conn, "purchase_receipts", "receipt_no", "RCPT-")
        main_id = get_main_id(conn)
        inv_no = "PUR-" + datetime.now().strftime("%Y%m%d%H%M%S")
        total_recv = 0.0
        # سند شراء تراثي للتقارير/الأرصدة (مصدر موحّد مع save_purchase)
        cur = conn.execute(
            """INSERT INTO purchases (invoice_no, supplier_id, created_at,
                                      total, paid, status)
               VALUES (?,?,?,?,0,'received')""",
            (inv_no, po["supplier_id"], _now(), 0))
        pur_id = cur.lastrowid
        rc = conn.execute(
            """INSERT INTO purchase_receipts
               (receipt_no, po_id, invoice_no, warehouse_id, received_at,
                received_by, received_by_name, note)
               VALUES (?,?,?,?,?,?,?,?)""",
            (rno, poid, inv_no, None, _now(), user_id, username or "",
             note or ""))
        rcid = rc.lastrowid
        now = _now()
        for poid_item, (it, q) in plan.items():
            cost = float(it["cost"] or 0)
            amount = q * cost
            total_recv += amount
            conn.execute(
                """INSERT INTO purchase_receipt_items
                   (receipt_id, po_item_id, product_id, name, qty, cost)
                   VALUES (?,?,?,?,?,?)""",
                (rcid, poid_item, it["product_id"], it["name"], q, cost))
            conn.execute(
                "UPDATE purchase_order_items SET qty_received=qty_received+? "
                "WHERE id=?", (q, poid_item))
            if it["product_id"]:
                pid = int(it["product_id"])
                pstock = conn.execute(
                    "SELECT stock FROM products WHERE id=?",
                    (pid,)).fetchone()[0]
                _set_main_stock(conn, pid, float(pstock or 0) + q)
                conn.execute(
                    "INSERT INTO stock_moves (created_at, product_id, kind, "
                    "qty, note) VALUES (?,?,?,?,?)",
                    (now, pid, "شراء", q, inv_no))
                conn.execute(
                    """INSERT INTO purchase_items
                       (purchase_id, product_id, name, qty, cost, total)
                       VALUES (?,?,?,?,?,?)""",
                    (pur_id, pid, it["name"], q, cost, amount))
        # حالة الأمر
        pending = conn.execute(
            """SELECT COALESCE(SUM(qty_ordered - qty_received),0) s
               FROM purchase_order_items WHERE po_id=?""",
            (poid,)).fetchone()[0]
        new_status = "received" if float(pending) <= 1e-9 else "partial"
        cur = conn.execute(
            "UPDATE purchase_orders SET status=? WHERE id=? AND status"
            " NOT IN ('received','cancelled')",
            (new_status, poid))
        if cur.rowcount != 1:
            raise RuntimeError(
                f"أمر الشراء {po['po_no']} تغيرت حالته أثناء الاستلام — "
                "abort ولن يتغير شيء")
        conn.execute("UPDATE purchases SET total=? WHERE id=?",
                     (total_recv, pur_id))
        if po["supplier_id"] and total_recv > 0:
            conn.execute(
                "UPDATE suppliers SET debt = debt + ? WHERE id=?",
                (total_recv, po["supplier_id"]))
        _audit(conn, "purchase.receive", entity="purchase_receipts",
               entity_id=rno, user_id=user_id,
               after={"po": po["po_no"], "total": total_recv,
                      "status": new_status})
        conn.commit()
        return rno
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_purchase_orders(status=None) -> list[dict]:
    conn = _ops_conn()
    try:
        _require_table(conn, "purchase_orders")
        sql = """SELECT p.*, s.name AS supplier_name,
                        (SELECT COUNT(*) FROM purchase_order_items i
                          WHERE i.po_id=p.id) AS items,
                        (SELECT COALESCE(SUM(qty_ordered - qty_received),0)
                           FROM purchase_order_items i WHERE i.po_id=p.id)
                          AS pending_items
                 FROM purchase_orders p
                 LEFT JOIN suppliers s ON s.id=p.supplier_id"""
        args = []
        if status:
            sql += " WHERE p.status=?"
            args.append(status)
        sql += " ORDER BY p.id DESC LIMIT 200"
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()
