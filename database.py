import json
import os
import sqlite3
import secrets
import sys
from contextvars import ContextVar
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime

import security as sec
import audit as _audit

ROOT = Path(__file__).resolve().parent
# بيانات المستخدم تُحفظ في مكان قابل للكتابة دائماً (%APPDATA%) — لا داخل
# مجلد التثبيت/PyInstaller (تطابق شرط6: مسارات آمنة + عدم فقدان البيانات).
APP_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "ALASIL"
DB_PATH = APP_DIR / "alasil.db"
DEMO_DB_PATH = APP_DIR / "alasil_demo.db"
_DEFAULT_DB = APP_DIR / "alasil.db"


def set_db_path(path):
    global DB_PATH
    DB_PATH = Path(path)


def _migrate_legacy_db():
    """ينقل القاعدة القديمة (الكائنة بجانب البرنامج) إلى %APPDATA%\\ALASIL
    مع الحفاظ على البيانات: نسخ عبر sqlite backup + فحص سلامة.
    - لا يُحذف الأصل أبداً.
    - يُتخطى إن الهدف موجود أصلاً أو إن مساراً مخصّضاً (set_db_path) مستخدم.
    - عند فشل النقل يستمر البرنامج على المسار القديم (البيانات أولاً)."""
    global DB_PATH, DEMO_DB_PATH
    if DB_PATH != _DEFAULT_DB:
        return  # مسار مخصّص (اختبارات/وضع خاص) — لا نُهاجر شيء
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    for legacy_name, target in (("alasil.db", DB_PATH),
                                ("alasil_demo.db", DEMO_DB_PATH)):
        legacy = ROOT / legacy_name
        try:
            if not legacy.exists() or legacy.stat().st_size == 0:
                continue
            if target.exists() and target.stat().st_size > 0:
                continue  # الهدف فيه بيانات — نحترم الموجود
            src = sqlite3.connect(str(legacy), timeout=10)
            try:
                src.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                dst = sqlite3.connect(str(target))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
            ok, _msg = integrity_ok(target)
            if not ok:
                target.unlink(missing_ok=True)
                continue
        except Exception:
            # نقل فاشل: ننظّف الجزئي ونستخدم القديم مباشرة
            try:
                if target.exists() and target.stat().st_size == 0:
                    target.unlink(missing_ok=True)
            except OSError:
                pass
            if legacy_name == "alasil.db":
                DB_PATH = legacy
            else:
                DEMO_DB_PATH = legacy


def get_conn():
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout=8000")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    return conn


def integrity_ok(path=None):
    """فحص سلامة — **لا يُنشئ ملفاً عند الغياب** (connect يُنشئ الملف!).

    بدون هذا الحارس: استعادة ملف مفقود = sqlite connect يُنشئ ملفاً فارغاً
    يجتاز integrity_check = استعادة صفرية تمسح قاعدة العميل.
    """
    p = Path(path) if path else DB_PATH
    if not p.exists():
        return False, "الملف غير موجود"
    try:
        if p.stat().st_size == 0:
            return False, "الملف فارغ"
    except OSError as e:
        return False, str(e)
    c = sqlite3.connect(str(p), timeout=10)
    try:
        r = c.execute("PRAGMA integrity_check").fetchone()
        return bool(r and r[0] == "ok"), (r[0] if r else "fail")
    except sqlite3.Error:
        return False, "فشل فحص سلامة SQLite"
    finally:
        c.close()


def audit_event(action, *, entity="", entity_id=None, user_id=None,
                after=None, result="ok", correlation_id=None):
    """قيد تدقيق بمعاملة **مستقلة** — لأحداث خارج DB (ترخيص · نسخ · TPE).

    يُعيد True عند الكتابة · False عند غياب الجدول (قاعدة بلا ترحيل0003).
    """
    conn = get_conn()
    try:
        written = _audit.audit(
            conn, action, entity=entity, entity_id=entity_id,
            user_id=user_id, after=after, result=result,
            correlation_id=correlation_id or _audit.new_correlation_id())
        conn.commit()
        return written
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def backup_db(dest):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = get_conn()
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    ok, msg = integrity_ok(dest)
    if not ok:
        try:
            dest.unlink()
        except OSError:
            pass
        try:
            audit_event("db.backup", entity="database",
                        after={"dest": dest.name, "error": str(msg)},
                        result="fail")
        except Exception:
            pass
        raise RuntimeError(f"النسخة تالفة: {msg}")
    try:
        audit_event("db.backup", entity="database",
                    after={"dest": dest.name}, result="ok")
    except Exception:
        pass  # نسخة ناجحة حتى لو تعذّر قيدها
    return dest


def init_db():
    _migrate_legacy_db()
    db_was_new = (not DB_PATH.exists()) or DB_PATH.stat().st_size == 0
    conn = get_conn()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL,
            pin TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'cashier'
        );
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY,
            name_ar TEXT NOT NULL,
            name_fr TEXT NOT NULL,
            color TEXT NOT NULL DEFAULT '#1A4B8C',
            sort_order INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY,
            sku TEXT,
            barcode TEXT,
            name_ar TEXT NOT NULL,
            name_fr TEXT NOT NULL,
            category_id INTEGER REFERENCES categories(id),
            price REAL NOT NULL,
            cost REAL DEFAULT 0,
            stock INTEGER DEFAULT 0,
            unit TEXT DEFAULT 'قطعة',
            emoji TEXT DEFAULT '📦',
            active INTEGER DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY,
            invoice_no TEXT UNIQUE,
            created_at TEXT NOT NULL,
            user_id INTEGER,
            subtotal REAL,
            discount REAL DEFAULT 0,
            tax REAL DEFAULT 0,
            total REAL,
            paid REAL,
            change_due REAL,
            payment_method TEXT,
            status TEXT DEFAULT 'completed'
        );
        CREATE TABLE IF NOT EXISTS sale_items (
            id INTEGER PRIMARY KEY,
            sale_id INTEGER REFERENCES sales(id) ON DELETE CASCADE,
            product_id INTEGER,
            name TEXT,
            qty REAL,
            price REAL,
            total REAL
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        );
        CREATE TABLE IF NOT EXISTS holds (
            id INTEGER PRIMARY KEY,
            created_at TEXT,
            user_id INTEGER,
            payload TEXT
        );
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY,
            code TEXT UNIQUE,
            name TEXT NOT NULL,
            phone TEXT DEFAULT '',
            national_id TEXT DEFAULT '',
            address TEXT DEFAULT '',
            city TEXT DEFAULT '',
            credit_limit REAL DEFAULT 10000,
            debt REAL DEFAULT 0,
            notes TEXT DEFAULT '',
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS customer_ledger (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER REFERENCES customers(id),
            created_at TEXT,
            kind TEXT,
            amount REAL,
            note TEXT,
            sale_id INTEGER
        );
        """
    )
    cols = [r[1] for r in cur.execute("PRAGMA table_info(products)").fetchall()]
    if "image" not in cols:
        cur.execute("ALTER TABLE products ADD COLUMN image TEXT DEFAULT ''")
    if "wholesale_price" not in cols:
        cur.execute("ALTER TABLE products ADD COLUMN wholesale_price REAL DEFAULT 0")
        cur.execute("UPDATE products SET wholesale_price = ROUND(price * 0.85, 2) WHERE wholesale_price IS NULL OR wholesale_price=0")
    if "wholesale_min" not in cols:
        cur.execute("ALTER TABLE products ADD COLUMN wholesale_min REAL DEFAULT 5")
    if "price_locked" not in cols:
        cur.execute("ALTER TABLE products ADD COLUMN price_locked INTEGER DEFAULT 1")
        cur.execute("UPDATE products SET price_locked=1")
    if "expiry_date" not in cols:
        cur.execute("ALTER TABLE products ADD COLUMN expiry_date TEXT DEFAULT ''")
    if "wholesale_unit" not in cols:
        cur.execute("ALTER TABLE products ADD COLUMN wholesale_unit TEXT DEFAULT ''")
    icols = [r[1] for r in cur.execute("PRAGMA table_info(sale_items)").fetchall()]
    if "cost" not in icols:
        cur.execute("ALTER TABLE sale_items ADD COLUMN cost REAL DEFAULT 0")
        cur.execute(
            """UPDATE sale_items SET cost = COALESCE(
                 (SELECT p.cost FROM products p WHERE p.id = sale_items.product_id), 0)
               WHERE COALESCE(cost,0)=0"""
        )
    scols = [r[1] for r in cur.execute("PRAGMA table_info(sales)").fetchall()]
    if "channel" not in scols:
        cur.execute("ALTER TABLE sales ADD COLUMN channel TEXT DEFAULT 'retail'")
    if "customer_id" not in scols:
        cur.execute("ALTER TABLE sales ADD COLUMN customer_id INTEGER")
    # ---- تذكيرات الديون عبر WhatsApp (ترحيل آمن: جداول جديدة فقط) ----
    cur.execute(
        """CREATE TABLE IF NOT EXISTS debt_reminders (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL,
            amount REAL NOT NULL DEFAULT 0,
            due_date TEXT NOT NULL,
            remind_date TEXT NOT NULL,
            enabled INTEGER DEFAULT 1,
            opt_out INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            last_notify_date TEXT DEFAULT '',
            last_sent_at TEXT,
            note TEXT DEFAULT '',
            created_at TEXT
        )"""
    )
    cur.execute(
        """CREATE TABLE IF NOT EXISTS debt_reminder_log (
            id INTEGER PRIMARY KEY,
            reminder_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            detail TEXT DEFAULT '',
            created_at TEXT
        )"""
    )
    ccols = [r[1] for r in cur.execute("PRAGMA table_info(categories)").fetchall()]
    if "emoji" not in ccols:
        cur.execute("ALTER TABLE categories ADD COLUMN emoji TEXT DEFAULT ''")
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS holds (id INTEGER PRIMARY KEY, created_at TEXT, user_id INTEGER, payload TEXT);
        """
    )
    state = cur.execute("SELECT value FROM settings WHERE key='demo_mode'").fetchone()
    if state is None:
        seed_demo = db_was_new
        cur.execute(
            "INSERT INTO settings (key, value) VALUES ('demo_mode', ?)",
            ("1" if seed_demo else "0",),
        )
    else:
        seed_demo = str(state[0]) == "1"

    defaults = {
        "store_name": "ALASIL POS",
        "store_phone": "0550 00 00 00",
        "store_city": "الجزائر",
        "tax_rate": "0.19",
        "currency": "د.ج",
        "font_size": "16",
        "net_mode": "local",
        "net_port": "9876",
        "net_host": "",
        "invoice_template": "teal",
    }
    for k, v in defaults.items():
        cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?,?)", (k, v))
    row = cur.execute("SELECT value FROM settings WHERE key='net_password'").fetchone()
    if not row or row[0] in ("", "123456"):
        cur.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES ('net_password', ?)",
            (secrets.token_urlsafe(12),),
        )
    row = cur.execute("SELECT value FROM settings WHERE key='scan_token'").fetchone()
    if not row or row[0] in ("", "alasil"):
        cur.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES ('scan_token', ?)",
            (secrets.token_urlsafe(18),),
        )
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY,
            code TEXT UNIQUE,
            name TEXT NOT NULL,
            phone TEXT DEFAULT '',
            national_id TEXT DEFAULT '',
            address TEXT DEFAULT '',
            city TEXT DEFAULT '',
            credit_limit REAL DEFAULT 10000,
            debt REAL DEFAULT 0,
            notes TEXT DEFAULT '',
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS customer_ledger (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER REFERENCES customers(id),
            created_at TEXT,
            kind TEXT,
            amount REAL,
            note TEXT,
            sale_id INTEGER
        );
        """
    )
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS specializations (
            id INTEGER PRIMARY KEY,
            name_ar TEXT NOT NULL,
            name_fr TEXT NOT NULL,
            emoji TEXT DEFAULT '🏪',
            cover TEXT DEFAULT '',
            color TEXT DEFAULT '#1A4B8C',
            notes TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS spec_images (
            id INTEGER PRIMARY KEY,
            spec_id INTEGER REFERENCES specializations(id) ON DELETE CASCADE,
            path TEXT NOT NULL,
            title TEXT DEFAULT '',
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS units (
            id INTEGER PRIMARY KEY,
            name_ar TEXT UNIQUE NOT NULL,
            name_fr TEXT NOT NULL,
            decimal INTEGER DEFAULT 0
        );
        """
    )
    cur.execute(
        """CREATE TABLE IF NOT EXISTS units (
            id INTEGER PRIMARY KEY,
            name_ar TEXT UNIQUE NOT NULL,
            name_fr TEXT NOT NULL,
            decimal INTEGER DEFAULT 0
        )"""
    )
    if seed_demo and cur.execute("SELECT COUNT(*) FROM units").fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO units (name_ar, name_fr, decimal) VALUES (?,?,?)",
            [
                ("قطعة", "Pièce", 0),
                ("علبة", "Boîte", 0),
                ("كيس", "Sachet", 0),
                ("عرام", "Gramme", 1),
                ("كلغ", "Kilogramme", 1),
                ("متر", "Mètre", 1),
                ("لتر", "Litre", 1),
                ("قارورة", "Bouteille", 0),
            ],
        )
    if seed_demo and cur.execute("SELECT COUNT(*) FROM specializations").fetchone()[0] == 0:
        specs = [
            ("خرداوات", "Quincaillerie", "🔧", "chips.png", "#b45309", "مسامير، أدوات، معدات"),
            ("ملابس", "Vêtements", "👕", "chips.png", "#7c3aed", "ألبسة رجالية ونسائية"),
            ("مواد غذائية", "Alimentaire", "🛒", "rice.png", "#0e7c66", "مواد غذائية جافة"),
            ("مشروبات", "Boissons", "🥤", "pepsi.png", "#1e6fba", "مشروبات غازية وعصائر"),
            ("منظفات", "Entretien", "🧴", "oil.png", "#5b4b8a", "تنظيف المنزل"),
            ("أجهزة", "Électronique", "🎧", "cola.png", "#334155", "إلكترونيات وشواحن"),
            ("مخبزة", "Boulangerie", "🍞", "biscuits.png", "#c2410c", "خبز وحلويات"),
            ("خضروات", "Légumes", "🍅", "pasta.png", "#15803d", "خضر وفواكه"),
            ("أدوات مدرسية", "Scolaire", "📚", "sugar.png", "#0369a1", "قرطاسية"),
            ("صيدلية", "Pharmacie", "💊", "water.png", "#0f766e", "أدوية ومستحضرات"),
        ]
        cur.executemany(
            "INSERT INTO specializations (name_ar,name_fr,emoji,cover,color,notes) VALUES (?,?,?,?,?,?)",
            specs,
        )
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # صور أولية من مجلد الأصول
        samples = {
            3: ["rice.png", "sugar.png", "oil.png", "pasta.png"],
            4: ["pepsi.png", "water.png", "cola.png", "coffee.png"],
            1: ["chips.png", "oil.png"],
            2: ["chips.png"],
            7: ["biscuits.png", "sugar.png"],
        }
        for sid, files in samples.items():
            for fn in files:
                cur.execute(
                    "INSERT INTO spec_images (spec_id, path, title, created_at) VALUES (?,?,?,?)",
                    (sid, fn, fn, now),
                )
    if seed_demo and cur.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute(
            """INSERT INTO customers (code,name,phone,national_id,address,city,credit_limit,debt,notes,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            ("C-0001", "أحمد بن علي", "0550123456", "100200300", "حي 500 مسكن", "سطيف", 20000, 0, "زبون تجريبي", now),
        )
    if cur.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO users (username, display_name, pin, role) VALUES (?,?,?,?)",
            ("admin", "مدير النظام", "", "admin"),
        )
        if not bool(getattr(sys, "frozen", False)):
            # مسار الإنتاج: لا حساب تجريبي (كلمة emp123) — §9
            cur.execute(
                "INSERT INTO users (username, display_name, pin, role) VALUES (?,?,?,?)",
                ("employe", "موظف", "", "cashier"),
            )

    if seed_demo and cur.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
        cats = [
            ("الكل", "Tous", "#1A4B8C", 0),
            ("مواد غذائية", "Alimentaire", "#0E7C66", 1),
            ("مشروبات", "Boissons", "#1E6FBA", 2),
            ("منظفات", "Entretien", "#5B4B8A", 3),
            ("ملابس", "Vêtements", "#B45309", 4),
            ("أجهزة", "Électronique", "#334155", 5),
        ]
        cur.executemany(
            "INSERT INTO categories (name_ar, name_fr, color, sort_order) VALUES (?,?,?,?)",
            cats,
        )

        products = [
            ("P001", "6130001", "بيبسي 33cl", "Pepsi 33cl", 3, 50, 30, 80, "علبة", "🥤", "pepsi.png"),
            ("P002", "6130002", "ماء معدني 1.5L", "Eau minérale 1.5L", 3, 30, 15, 200, "قارورة", "💧", "water.png"),
            ("P003", "6130003", "شيبس ليز", "Chips Lays", 2, 100, 55, 40, "كيس", "🥔", "chips.png"),
            ("P004", "6130004", "بسكويت", "Biscuits", 2, 80, 40, 50, "علبة", "🍪", "biscuits.png"),
            ("P005", "6130005", "زيت المائدة 1L", "Huile de table 1L", 2, 450, 320, 3, "قارورة", "🫒", "oil.png"),
            ("P006", "6130006", "سكر 1kg", "Sucre 1kg", 2, 160, 110, 70, "كيس", "🍬", "sugar.png"),
            ("P007", "6130007", "أرز 1kg", "Riz 1kg", 2, 280, 190, 45, "كيس", "🍚", "rice.png"),
            ("P008", "6130008", "مكرونة 500g", "Pâtes 500g", 2, 90, 50, 60, "كيس", "🍝", "pasta.png"),
            ("P009", "6130009", "كولا 2ل", "Cola 2L", 3, 130, 80, 90, "قارورة", "🥤", "cola.png"),
            ("P010", "6130010", "قهوة مطحونة 250غ", "Café moulu 250g", 3, 420, 280, 28, "علبة", "☕", "coffee.png"),
            ("P011", "6130011", "شاي أخضر 200غ", "Thé vert 200g", 3, 280, 170, 40, "علبة", "🍵", "coffee.png"),
            ("P012", "6130012", "منظف أرضيات 2ل", "Nettoyant sol 2L", 4, 210, 130, 33, "قارورة", "🧴", "oil.png"),
            ("P013", "6130013", "صابون غسيل 5كغ", "Lessive 5kg", 4, 890, 620, 18, "كيس", "🧺", "sugar.png"),
            ("P014", "6130014", "سائل جلي 750مل", "Liquide vaisselle", 4, 95, 55, 60, "قارورة", "🧽", "oil.png"),
            ("P015", "6130015", "تيشيرت قطن", "T-shirt coton", 5, 1200, 650, 25, "قطعة", "👕", "chips.png"),
            ("P016", "6130016", "جينز رجالي", "Jean homme", 5, 2800, 1600, 14, "قطعة", "👖", "chips.png"),
            ("P017", "6130017", "سماعة بلوتوث", "Casque Bluetooth", 6, 4500, 2800, 12, "قطعة", "🎧", "cola.png"),
            ("P018", "6130018", "شاحن سريع", "Chargeur rapide", 6, 950, 480, 30, "قطعة", "🔌", "cola.png"),
            ("P019", "6130019", "حليب كامل 1ل", "Lait entier 1L", 2, 145, 110, 80, "علبة", "🥛", "water.png"),
            ("P020", "6130020", "خبز طازج", "Pain frais", 2, 20, 8, 120, "رغيف", "🍞", "biscuits.png"),
        ]
        cur.executemany(
            """INSERT INTO products
               (sku, barcode, name_ar, name_fr, category_id, price, cost, stock, unit, emoji, image)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            products,
        )
    mapping = {
        "6130001": "pepsi.png", "6130002": "water.png", "6130003": "chips.png",
        "6130004": "biscuits.png", "6130005": "oil.png", "6130006": "sugar.png",
        "6130007": "rice.png", "6130008": "pasta.png", "6130009": "cola.png",
        "6130010": "coffee.png",
    }
    for code, img in mapping.items():
        cur.execute(
            "UPDATE products SET image=? WHERE barcode=? AND (image IS NULL OR image='')",
            (img, code),
        )
    ensure_erp(cur, seed_demo=seed_demo)
    _install_demo_guards(cur)
    conn.commit()
    conn.close()



def _install_demo_guards(cur):
    """Disable demo cleanup after the first real data modification."""
    row = cur.execute(
        "SELECT value FROM settings WHERE key='demo_mode'"
    ).fetchone()
    if not row or str(row[0]) != "1":
        return

    tables = (
        "products", "categories", "sales", "sale_items",
        "customers", "customer_ledger", "holds",
        "suppliers", "purchases", "purchase_items",
        "expenses", "cash_sessions", "cash_moves",
        "stock_moves", "units", "specializations", "spec_images",
    )
    for table in tables:
        for action in ("INSERT", "UPDATE", "DELETE"):
            trigger = f"alasil_demo_guard_{table}_{action.lower()}"
            cur.execute(f"""
                CREATE TRIGGER IF NOT EXISTS "{trigger}"
                AFTER {action} ON "{table}"
                WHEN (
                    SELECT value FROM settings WHERE key='demo_mode'
                ) = '1'
                BEGIN
                    UPDATE settings SET value='0'
                    WHERE key='demo_mode';
                END
            """)


def is_demo_mode():
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT value FROM settings WHERE key='demo_mode'"
        ).fetchone()
        return bool(row and str(row[0]) == "1")
    finally:
        conn.close()


def clear_demo_data(admin_user_id):
    """Clear demo records only; preserve users, settings, units and license."""
    _require_admin("مسح البيانات التجريبية")
    conn = get_conn()
    try:
        user = conn.execute(
            "SELECT id, username, role FROM users WHERE id=?",
            (admin_user_id,),
        ).fetchone()
        if not user or (user["role"] != "admin" and user["username"] != "admin"):
            raise PermissionError("هذا الإجراء متاح للمدير فقط.")

        state = conn.execute(
            "SELECT value FROM settings WHERE key='demo_mode'"
        ).fetchone()
        if not state or str(state[0]) != "1":
            raise PermissionError("لا توجد بيانات عرض تجريبي حالية لمسحها.")
    finally:
        conn.close()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = DB_PATH.parent / "backups" / f"alasil_demo_before_clear_{stamp}.db"
    backup_db(backup_path)

    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")

        user = conn.execute(
            "SELECT id, username, role FROM users WHERE id=?",
            (admin_user_id,),
        ).fetchone()
        state = conn.execute(
            "SELECT value FROM settings WHERE key='demo_mode'"
        ).fetchone()

        if not user or (user["role"] != "admin" and user["username"] != "admin"):
            raise PermissionError("غير مصرح لك بهذه العملية.")
        if not state or str(state[0]) != "1":
            raise PermissionError("لا توجد بيانات عرض تجريبي حالية لمسحها.")

        # مرآة MAIN أولاً: حذف منتج مُشار إليه يُرفض بـFK NO ACTION (§5.2)
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table'"
            " AND name='warehouse_stock'"
        ).fetchone():
            conn.execute("DELETE FROM warehouse_stock")
        tables = (
            "sale_items", "sales", "customer_ledger", "customers",
            "purchase_items", "purchases", "cash_moves", "cash_sessions",
            "stock_moves", "holds", "products", "categories",
            "spec_images", "specializations", "suppliers", "expenses",
            "login_attempts",
        )
        for table in tables:
            conn.execute(f'DELETE FROM "{table}"')

        conn.execute(
            "UPDATE settings SET value='0' WHERE key='demo_mode'"
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    ok, message = integrity_ok()
    if not ok:
        raise RuntimeError(f"فشل فحص سلامة قاعدة البيانات بعد الحذف: {message}")

    return backup_path


def _editable_resource(name):
    """Frozen installs keep editable catalogs in AppData, seeded once only.

    Source-mode developer catalogs retain their existing paths. No customer
    catalog is replaced on upgrades and no SQL/migration is involved.
    """
    source = ROOT / name
    if not getattr(sys, "frozen", False):
        return source
    import shutil
    import tempfile
    destination = APP_DIR / name
    APP_DIR.mkdir(parents=True, exist_ok=True)
    if destination.exists() or not source.exists():
        return destination
    with tempfile.TemporaryDirectory(prefix="catalog_seed_", dir=APP_DIR) as tmp:
        staging = Path(tmp) / name
        if source.is_dir():
            shutil.copytree(source, staging)
        else:
            shutil.copy2(source, staging)
        try:
            # Customer resources already present must never be overwritten.
            if not destination.exists():
                staging.rename(destination)
        except OSError:
            if not destination.exists():
                raise
    return destination


def _top_data_candidates():
    """مرشّحات ملف «top data» المفرد — الاسم المطلوب أولاً مع بدائل شائعة.

    (للتوافق مع الملف القديم؛ المصدر الرئيسي الآن مجلد top data — _top_data_dir).
    """
    return (
        _editable_resource("top data.json"),
        _editable_resource("top_data.json"),
        _editable_resource("top data"),
    )


def _top_data_dir():
    """مجلد «top data»: ملف JSON مستقل لكل نشاط (كل نشاط قاعدة)."""
    return _editable_resource("top data")


def top_data_path():
    """المسار المفتوح للمطوّر: المجلد إن وُجد وإلا الملف المفرد."""
    folder = _top_data_dir()
    if folder.is_dir():
        return folder
    return next((p for p in _top_data_candidates() if p.is_file()),
                _editable_resource("top data.json"))


def _top_data_safe_name(name):
    """اسم ملف آمن من الاسم العربي للنشاط (أحرف ممنوعة → _)."""
    out = "".join("_" if ch in '\\/:*?"<>|' or ord(ch) < 32 else ch
                  for ch in str(name or "").strip())
    return out.strip("._") or "activity"


def _top_data_read_file(path):
    """قراءة ملف نشاط واحد → القائمة المُوحَّدة (يقبل صيغة databases القديمة أيضاً)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    if isinstance(data, dict) and isinstance(data.get("databases"), dict):
        # صيغة القديمة (databases متعددة) داخل ملف واحد
        for tid, t in data["databases"].items():
            item = _normalize_specialty(tid, t)
            if item:
                out.append(item)
        return out
    item = _normalize_specialty(data.get("id") or path.stem, data)
    return [item] if item else []


def _normalize_specialty(tid, t):
    """توحيد قاعدة نشاط واحدة: تحقق من الحقول + التنظيف (نفس قواعد القديم)."""
    if not isinstance(t, dict):
        return None
    tid = str(tid or t.get("id") or "").strip()
    name = str(t.get("name_ar") or "").strip()
    if not tid or not name:
        return None
    cats = []
    for c in (t.get("categories") or []):
        if not isinstance(c, dict):
            continue
        ca = str(c.get("name_ar") or "").strip()
        if not ca:
            continue
        cats.append({
            "name_ar": ca,
            "name_fr": str(c.get("name_fr") or ca).strip(),
            "color": str(c.get("color") or "#1A4B8C").strip() or "#1A4B8C",
            "emoji": str(c.get("emoji") or "").strip(),
        })
    if not cats:
        return None
    units = []
    for u in (t.get("units") or []):
        if not isinstance(u, dict):
            continue
        ua = str(u.get("name_ar") or "").strip()
        if not ua:
            continue
        units.append({
            "name_ar": ua,
            "name_fr": str(u.get("name_fr") or ua).strip(),
            "decimal": 1 if u.get("decimal") else 0,
        })
    return {
        "id": tid,
        "name_ar": name,
        "name_fr": str(t.get("name_fr") or name).strip(),
        "emoji": str(t.get("emoji") or "").strip(),
        "categories": cats,
        "units": units,
    }


def _write_top_data(items):
    """كتابة «top data»: مجلد فيه ملف مستقل لكل نشاط (كل نشاط قاعدة).

    كل ملف = قاعدة نشاط واحدة (مواد غذائية.json، خرداوات عامة.json، …)
    ذرّي: كتابة ملف مؤقت ثم استبدال · تُزال ملفات الأنشطة المُعاد
    تسميتها أو حُذفت (من مجلدنا فقط · لا يُمسّ business_types.json).
    """
    folder = _top_data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    seen = set()
    for t in items:
        base = _top_data_safe_name(t.get("name_ar") or t["id"])
        fname = base + ".json"
        if fname in seen:  # تصادم اسمين
            fname = f"{base}_{_top_data_safe_name(t['id'])}.json"
        seen.add(fname)
        payload = {
            "version": 1,
            "id": t["id"],
            "name_ar": t["name_ar"],
            "name_fr": t["name_fr"],
            "emoji": t["emoji"],
            "categories": t["categories"],
            "units": t["units"],
        }
        tmp = folder / (fname + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(folder / fname)
    for p in folder.glob("*.json"):
        if ".corrupt-" not in p.name and p.name not in seen:
            try:
                p.unlink()
            except OSError:
                pass


def _load_legacy_business_types():
    """المصدر القديم business_types.json (احتفاظ — لا يُحذف أبداً)."""
    path = ROOT / "business_types.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    items = (
        data.get("specialties", [])
        if isinstance(data, dict)
        else (data if isinstance(data, list) else [])
    )
    out = []
    for t in items:
        if not isinstance(t, dict):
            continue
        item = _normalize_specialty(t.get("id"), t)
        if item:
            out.append(item)
    return out


def load_business_types():
    """قراءة قواعد بيانات «اختصاص النشاط» — المصدر الرئيسي مجلد top data.

    كل نشاط قاعدة مستقلة في ملفه: مجلد «top data/» يحوي ملف JSON
    لكل نشاط (مواد غذائية.json، خرداوات عامة.json، …).
    المجلد غائب → الملف المفرد «top data.json» (توافق قديم).
    كلاهما غائب → ترحيل تلقائي من business_types.json (بلا حذف).
    ملف تالف → يُحفظ كأرشيف ثم يُتجاهل (بقية الأنشطة تبقى سليمة).
    """
    #1) المجلد — ملف لكل نشاط (المصدر الحالي عند وجوده)
    folder = _top_data_dir()
    if folder.is_dir():
        out = []
        for p in sorted(folder.glob("*.json")):
            if ".corrupt-" in p.name:
                continue
            try:
                out.extend(_top_data_read_file(p))
            except Exception:
                try:
                    p.replace(p.with_name(
                        p.stem + ".corrupt-"
                        + datetime.now().strftime("%Y%m%d%H%M%S")
                        + p.suffix))
                except Exception:
                    pass
        return out
    #2) الملف المفرد (توافق مع الصيغة القديمة)
    path = next((p for p in _top_data_candidates() if p.is_file()), None)
    if path is not None:
        try:
            return _top_data_read_file(path)
        except Exception:
            # تالف أو صيغة خاطئة: أرشيف محفوظ ثم ترحيل من المصدر القديم
            try:
                if path.is_file():
                    path.replace(path.with_name(
                        path.stem + ".corrupt-"
                        + datetime.now().strftime("%Y%m%d%H%M%S")
                        + path.suffix))
            except Exception:
                pass
    #3) المصدر القديم — ترحيل (ينشئ المجلد عبر _write_top_data)
    legacy = _load_legacy_business_types()
    if legacy:
        try:
            _write_top_data(legacy)
        except Exception:
            pass
    return legacy


def apply_business_type(bt_id, admin_user_id=None):
    """Install a specialty from business_types.json as the active category set.

    Admin-only. Backs up the DB first; clears demo data when demo mode is on.
    Returns a stats dict (added/updated/removed/moved/demo_cleared/backup).
    """
    _require_admin("تغيير قاعدة البيانات")  # بوابة الجلسة (§9) + الفحص الداخلي بالأسفل
    conn = get_conn()
    try:
        user = conn.execute(
            "SELECT id, username, role FROM users WHERE id=?",
            (admin_user_id,),
        ).fetchone()
        if not user or (user["role"] != "admin" and user["username"] != "admin"):
            raise PermissionError("هذا الإجراء متاح للمدير فقط.")
    finally:
        conn.close()

    bt = next((t for t in load_business_types() if t["id"] == bt_id), None)
    if not bt:
        raise ValueError("اختصاص غير معروف في مجلد top data.")

    stats = {"added": 0, "updated": 0, "removed": 0, "moved": 0,
             "demo_cleared": False, "backup": None}

    if is_demo_mode():
        stats["backup"] = str(clear_demo_data(admin_user_id))
        stats["demo_cleared"] = True
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        stats["backup"] = str(
            backup_db(DB_PATH.parent / "backups" / f"alasil_before_specialty_{stamp}.db")
        )

    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()

        # the "all" pseudo-category must stay at id=1 (fetch_products treats 1 as no filter)
        if not cur.execute("SELECT id FROM categories WHERE id=1").fetchone():
            cur.execute(
                "INSERT INTO categories (id, name_ar, name_fr, color, sort_order, emoji) "
                "VALUES (1,'الكل','Tous','#1A4B8C',0,'')"
            )

        # install specialty categories (match by Arabic name)
        existing = {
            r["name_ar"]: r["id"]
            for r in cur.execute("SELECT id, name_ar FROM categories").fetchall()
        }
        first_id = None
        for i, c in enumerate(bt["categories"], start=1):
            if c["name_ar"] in existing:
                cur.execute(
                    "UPDATE categories SET name_fr=?, color=?, sort_order=?, emoji=? WHERE id=?",
                    (c["name_fr"], c["color"], i, c["emoji"], existing[c["name_ar"]]),
                )
                stats["updated"] += 1
                cid = existing[c["name_ar"]]
            else:
                cur.execute(
                    "INSERT INTO categories (name_ar, name_fr, color, sort_order, emoji) "
                    "VALUES (?,?,?,?,?)",
                    (c["name_ar"], c["name_fr"], c["color"], i, c["emoji"]),
                )
                cid = cur.lastrowid
                stats["added"] += 1
            if first_id is None:
                first_id = cid
        cur.execute("UPDATE categories SET sort_order=0 WHERE id=1")

        # drop categories outside the specialty; re-home their products
        spec_names = {c["name_ar"] for c in bt["categories"]}
        stale = [
            r["id"]
            for r in cur.execute("SELECT id, name_ar FROM categories").fetchall()
            if r["id"] != 1 and r["name_ar"] not in spec_names
        ]
        if stale and first_id:
            ph = ",".join("?" * len(stale))
            cur.execute(
                f"UPDATE products SET category_id=? WHERE category_id IN ({ph})",
                [first_id] + stale,
            )
            stats["moved"] = cur.rowcount
            cur.execute(f"DELETE FROM categories WHERE id IN ({ph})", stale)
            stats["removed"] = len(stale)

        # merge specialty units (never delete existing ones)
        for u in bt["units"]:
            cur.execute(
                "INSERT OR IGNORE INTO units (name_ar, name_fr, decimal) VALUES (?,?,?)",
                (u["name_ar"], u["name_fr"], u["decimal"]),
            )

        cur.execute(
            "INSERT INTO settings(key, value) VALUES('active_specialty', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (bt["id"],),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    ok, message = integrity_ok()
    if not ok:
        raise RuntimeError(f"فشل فحص سلامة قاعدة البيانات بعد التطبيق: {message}")
    return stats


def scan_token():
    t = get_setting("scan_token", "")
    if not t or t in ("alasil", "local"):
        t = secrets.token_urlsafe(18)
        set_setting("scan_token", t)
    if not sec.valid_scan_token(t):
        raise ValueError("إعداد رمز المسح غير صالح")
    return t


def ensure_erp(cur, seed_demo=False):
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            phone TEXT DEFAULT '',
            address TEXT DEFAULT '',
            debt REAL DEFAULT 0,
            notes TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY,
            invoice_no TEXT,
            supplier_id INTEGER,
            created_at TEXT,
            total REAL,
            paid REAL,
            status TEXT DEFAULT 'received'
        );
        CREATE TABLE IF NOT EXISTS purchase_items (
            id INTEGER PRIMARY KEY,
            purchase_id INTEGER,
            product_id INTEGER,
            name TEXT,
            qty REAL,
            cost REAL,
            total REAL
        );
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY,
            created_at TEXT,
            category TEXT,
            amount REAL,
            note TEXT
        );
        CREATE TABLE IF NOT EXISTS cash_sessions (
            id INTEGER PRIMARY KEY,
            opened_at TEXT,
            closed_at TEXT,
            user_id INTEGER,
            open_amount REAL,
            close_amount REAL,
            status TEXT DEFAULT 'open'
        );
        CREATE TABLE IF NOT EXISTS cash_moves (
            id INTEGER PRIMARY KEY,
            session_id INTEGER,
            created_at TEXT,
            kind TEXT,
            amount REAL,
            note TEXT
        );
        CREATE TABLE IF NOT EXISTS stock_moves (
            id INTEGER PRIMARY KEY,
            created_at TEXT,
            product_id INTEGER,
            kind TEXT,
            qty REAL,
            note TEXT
        );
        CREATE TABLE IF NOT EXISTS login_attempts (
            id INTEGER PRIMARY KEY,
            created_at TEXT,
            pin TEXT,
            ok INTEGER
        );
        """
    )
    cols = [r[1] for r in cur.execute("PRAGMA table_info(users)").fetchall()]
    if "permissions" not in cols:
        cur.execute("ALTER TABLE users ADD COLUMN permissions TEXT DEFAULT 'all'")
    for col, spec in (
        ("phone", "TEXT DEFAULT ''"),
        ("salary", "REAL DEFAULT 0"),
        ("active", "INTEGER DEFAULT 1"),
        ("hire_date", "TEXT DEFAULT ''"),
    ):
        if col not in cols:
            try:
                cur.execute(f"ALTER TABLE users ADD COLUMN {col} {spec}")
            except Exception:
                pass
    ucols = [r[1] for r in cur.execute("PRAGMA table_info(users)").fetchall()]
    if "password" not in ucols:
        try:
            cur.execute("ALTER TABLE users ADD COLUMN password TEXT DEFAULT ''")
        except Exception:
            pass
    ucols = [r[1] for r in cur.execute("PRAGMA table_info(users)").fetchall()]
    if "must_change_pw" not in ucols:
        try:
            cur.execute("ALTER TABLE users ADD COLUMN must_change_pw INTEGER DEFAULT 0")
        except Exception:
            pass
    cur.execute("UPDATE users SET permissions='all' WHERE role='admin' AND (permissions IS NULL OR permissions='' OR permissions='pos')")
    # مسار الإنتاج (PyInstaller frozen): كلمات افتراضية + تغيير إجباري أول تشغيل (§9)
    frozen = bool(getattr(sys, "frozen", False))
    if cur.execute("SELECT id FROM users WHERE username='admin'").fetchone() is None:
        cur.execute(
            "INSERT INTO users (username, display_name, pin, role, permissions, password, active, must_change_pw) VALUES (?,?,?,?,?,?,1,?)",
            ("admin", "مدير النظام", "", "admin", "all", sec.hash_password("admin"),
             1 if frozen else 0),
        )
    else:
        cur.execute("UPDATE users SET role='admin', permissions='all', active=1 WHERE username='admin'")
        prow = cur.execute("SELECT password FROM users WHERE username='admin'").fetchone()
        apw = prow[0] if prow else ""
        if not apw:
            cur.execute(
                "UPDATE users SET password=?, must_change_pw=? WHERE username='admin'",
                (sec.hash_password("admin"), 1 if frozen else 0),
            )
    if cur.execute("SELECT id FROM users WHERE username='employe'").fetchone() is None:
        if not frozen:  # الإنتاج: لا حسابات تجريبية بكلمات ضعيفة
            cur.execute(
                "INSERT INTO users (username, display_name, pin, role, permissions, password, active, must_change_pw) VALUES (?,?,?,?,?,?,1,1)",
                ("employe", "موظف", "", "cashier", "pos,sales,wholesale,customers", sec.hash_password("emp123")),
            )
    else:
        cur.execute("UPDATE users SET role='cashier', active=1 WHERE username='employe'")
        cur.execute(
            "UPDATE users SET permissions='pos,sales,wholesale,customers' WHERE username='employe' "
            "AND (permissions IS NULL OR permissions='' OR permissions='all')"
        )
        prow = cur.execute("SELECT password FROM users WHERE username='employe'").fetchone()
        epw = prow[0] if prow else ""
        if not epw:
            cur.execute(
                "UPDATE users SET password=?, must_change_pw=1 WHERE username='employe'",
                (sec.hash_password("emp123"),),
            )
    if cur.execute("SELECT id FROM users WHERE username='admin123'").fetchone() is None:
        if not frozen:  # الإنتاج: لا حساب تجريبي بكلمة ضعيفة
            cur.execute(
                "INSERT INTO users (username, display_name, pin, role, permissions, password, active, must_change_pw) VALUES (?,?,?,?,?,?,1,0)",
                ("admin123", "موظف", "", "cashier", "pos,sales,wholesale,customers", sec.hash_password("123")),
            )
    else:
        prow = cur.execute("SELECT password FROM users WHERE username='admin123'").fetchone()
        zpw = prow[0] if prow else ""
        if not zpw:
            cur.execute(
                "UPDATE users SET password=?, must_change_pw=0 WHERE username='admin123'",
                (sec.hash_password("123")),
            )
    for row in cur.execute("SELECT id, password FROM users").fetchall():
        pw = row["password"] if "password" in row.keys() else row[1]
        uid = row["id"] if "id" in row.keys() else row[0]
        if pw and not sec.is_hashed(str(pw)):
            cur.execute(
                "UPDATE users SET password=?, must_change_pw=1 WHERE id=?",
                (sec.hash_password(str(pw)), uid),
            )
    # حسابا الدخول الافتراضيان يعملان مباشرة دون تغيير إجباري لكلمة السر
    for _u, _def in (("admin", "admin"), ("admin123", "123"), ("employe", "emp123")):
        _r = cur.execute(
            "SELECT id, password, must_change_pw FROM users WHERE username=?",
            (_u,),
        ).fetchone()
        if not _r:
            continue
        _stored = _r["password"] if "password" in _r.keys() else ""
        _flag = _r["must_change_pw"] if "must_change_pw" in _r.keys() else 0
        if frozen:
            # الإنتاج: أي كلمة افتراضية متبقية = تغيير إجباري أول تشغيل (§9)
            if _stored and sec.verify_password(_def, str(_stored)):
                cur.execute("UPDATE users SET must_change_pw=1 WHERE id=?",
                            (_r["id"],))
            continue
        if _flag and _stored and sec.verify_password(_def, str(_stored)):
            if _u in ("admin", "admin123"):
                # المصدر (اختبارات): الحسابان الافتراضيان يعملان مباشرة كما كانا
                cur.execute("UPDATE users SET must_change_pw=0 WHERE id=?",
                            (_r["id"],))
            # employe في المصدر: بلا تغيير (يفرض التغيير — سلوك قائم)
    if seed_demo and cur.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO suppliers (name, phone, address, debt, notes) VALUES (?,?,?,?,?)",
            ("مؤونة سطيف", "0551111222", "سطيف", 0, "مورد تجريبي"),
        )
    if seed_demo and cur.execute("SELECT COUNT(*) FROM expenses").fetchone()[0] == 0:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.executemany(
            "INSERT INTO expenses (created_at, category, amount, note) VALUES (?,?,?,?)",
            [
                (now, "إيجار", 40000, "شهر"),
                (now, "كهرباء", 8000, ""),
            ],
        )


def fetch_categories():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM categories ORDER BY sort_order").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def fetch_products(category_id=None, query=""):
    conn = get_conn()
    sql = "SELECT p.*, c.name_ar AS cat_ar FROM products p LEFT JOIN categories c ON c.id=p.category_id WHERE p.active=1"
    params = []
    if category_id and int(category_id) != 1:
        sql += " AND p.category_id=?"
        params.append(int(category_id))
    if query:
        q = f"%{query.strip()}%"
        sql += " AND (p.name_ar LIKE ? OR p.name_fr LIKE ? OR p.barcode LIKE ? OR p.sku LIKE ?)"
        params.extend([q, q, q, q])
    sql += " ORDER BY p.name_ar"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _norm_code(code):
    """تنظيف الباركود للمقارنة المرنة: (بالمسافات الداخلية، بدون أصفار البداية)."""
    raw = (code or "").strip()
    norm = " ".join(raw.split())
    flat = norm.replace(" ", "")
    return norm, flat


def find_by_barcode(code):
    """بحث مرن: barcode أو sku — تطابق تام ثم مرن (مسافات داخلية + أصفار البداية).

    يمنع فتح «إضافة منتج» لمنتج مسجّل فعلاً بسبب فرق بسيط في الصيغة.
    """
    norm, flat = _norm_code(code)
    if not norm:
        return None
    conn = get_conn()
    try:
        def one(sql, params):
            return conn.execute(sql, params).fetchone()

        row = (
            one("SELECT * FROM products WHERE TRIM(barcode)=? AND active=1", (norm,))
            or one("SELECT * FROM products WHERE TRIM(sku)=? AND active=1", (norm,))
            or one(
                "SELECT * FROM products WHERE active=1 AND TRIM(barcode)<>'' "
                "AND REPLACE(TRIM(barcode),' ','')=?", (flat,))
            or one(
                "SELECT * FROM products WHERE active=1 AND TRIM(sku)<>'' "
                "AND REPLACE(TRIM(sku),' ','')=?", (flat,))
        )
        if row is None and norm.isdigit():
            z = norm.lstrip("0") or "0"
            row = (
                one(
                    "SELECT * FROM products WHERE active=1 AND TRIM(barcode)<>'' "
                    "AND LTRIM(TRIM(barcode),'0')=?", (z,))
                or one(
                    "SELECT * FROM products WHERE active=1 AND TRIM(sku)<>'' "
                    "AND LTRIM(TRIM(sku),'0')=?", (z,))
            )
        return dict(row) if row else None
    finally:
        conn.close()


def product_record_status(code):
    """هل الباركود مسجّل في السجلات (حتى لو معطّل)؟ يعيد صف المنتج أو None."""
    norm, flat = _norm_code(code)
    if not norm:
        return None
    conn = get_conn()
    try:
        def one(sql, params):
            return conn.execute(sql, params).fetchone()

        row = (
            one("SELECT * FROM products WHERE TRIM(barcode)=?", (norm,))
            or one("SELECT * FROM products WHERE TRIM(sku)=?", (norm,))
            or one(
                "SELECT * FROM products WHERE TRIM(barcode)<>'' "
                "AND REPLACE(TRIM(barcode),' ','')=?", (flat,))
            or one(
                "SELECT * FROM products WHERE TRIM(sku)<>'' "
                "AND REPLACE(TRIM(sku),' ','')=?", (flat,))
        )
        if row is None and norm.isdigit():
            z = norm.lstrip("0") or "0"
            row = (
                one(
                    "SELECT * FROM products WHERE TRIM(barcode)<>'' "
                    "AND LTRIM(TRIM(barcode),'0')=?", (z,))
                or one(
                    "SELECT * FROM products WHERE TRIM(sku)<>'' "
                    "AND LTRIM(TRIM(sku),'0')=?", (z,))
            )
        return dict(row) if row else None
    finally:
        conn.close()


def _ensure_session_conn(conn, user_id=1):
    row = conn.execute(
        "SELECT * FROM cash_sessions WHERE status='open' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row:
        return row["id"]
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.execute(
        "INSERT INTO cash_sessions (opened_at, user_id, open_amount, status) VALUES (?,?,?, 'open')",
        (now, user_id, 0),
    )
    return cur.lastrowid


def _cash_on_conn(conn, kind, amount, note, user_id=1):
    amount = round(float(amount or 0), 2)   # دقة مالية: سنتان
    if amount <= 0:
        return   # بلا حركة صفرية/سالبة (المُصدِّرون يتحققون قبل الوصول)
    sid = _ensure_session_conn(conn, user_id)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO cash_moves (session_id, created_at, kind, amount, note) VALUES (?,?,?,?,?)",
        (sid, now, kind, amount, note),
    )


def _mirror_ready(conn):
    """هل جدول مرآة MAIN موجود؟ (0001/0002)

    قاعدة عميل بلا ترحيلات = بلا مرآة → لا عملية (توافق رجعي كامل:
    سلوك اليوم لا يتغيّر إطلاقاً). وجود الجدول = الإلزام بـ§7.2.
    """
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table'"
        " AND name='warehouse_stock'"
    ).fetchone()
    return row is not None


def _sync_mirror(conn, product_id):
    """خطاف المرآة §7.2: sync_main_stock داخل نفس الـTransaction — يرفع الأخطاء.

    · بلا جداول المرآة (قاعدة بلا ترحيلات) = لا عملية — لا تغيير في السلوك
    · مع المرآة: أي فشل (MAIN غائب · قيد مخالف · منتج مفقود) يُرفع كما هو
      → rollback ⇒ لا انحراف بين products.stock و warehouse_stock[MAIN]
    · لا استيراد في الأعلى (منعاً للتدوير) — الاستدعاء محلي هنا
    """
    if not _mirror_ready(conn):
        return
    import warehouses
    warehouses.sync_main_stock(conn, product_id)


def save_sale(user_id, items, subtotal, discount, tax, total, paid, change, method, channel="retail", customer_id=None):
    conn = get_conn()
    cur = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    prefix = "WS-" if channel == "wholesale" else "INV-"
    corr = _audit.new_correlation_id()
    try:
        cur.execute("BEGIN IMMEDIATE")
        cur.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('invoice_seq','0')")
        cur.execute("UPDATE settings SET value = CAST(COALESCE(value,'0') AS INTEGER)+1 WHERE key='invoice_seq'")
        n = int(cur.execute("SELECT value FROM settings WHERE key='invoice_seq'").fetchone()[0])
        invoice = f"{prefix}{n:08d}"
        for it in items:
            prow = cur.execute(
                "SELECT name_ar, stock, cost FROM products WHERE id=?", (it["id"],)
            ).fetchone()
            if not prow:
                raise ValueError("منتج غير موجود")
            avail = float(prow["stock"] or 0)
            qty = float(it["qty"])
            price = float(it.get("price") or 0)
            if qty <= 0:
                raise ValueError("كمية البيع يجب أن تكون موجبة")
            if price < 0:
                raise ValueError("سعر البيع لا يكون سالباً")
            if avail + 1e-9 < qty:
                raise ValueError(f"مخزون غير كافٍ: {prow['name_ar']} (المتوفر {avail:g})")
        cur.execute(
            """INSERT INTO sales (invoice_no, created_at, user_id, subtotal, discount, tax, total, paid, change_due, payment_method, channel, customer_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (invoice, now, user_id, subtotal, discount, tax, total, paid, change, method, channel, customer_id),
        )
        sale_id = cur.lastrowid
        for it in items:
            prow = cur.execute("SELECT cost FROM products WHERE id=?", (it["id"],)).fetchone()
            unit_cost = float(prow["cost"] or 0) if prow else float(it.get("cost") or 0)
            cur.execute(
                "INSERT INTO sale_items (sale_id, product_id, name, qty, price, total, cost) VALUES (?,?,?,?,?,?,?)",
                (sale_id, it["id"], it["name"], it["qty"], it["price"], it["qty"] * it["price"], unit_cost),
            )
            cur.execute("UPDATE products SET stock = stock - ? WHERE id=?", (it["qty"], it["id"]))
            _sync_mirror(conn, it["id"])
            cur.execute(
                "INSERT INTO stock_moves (created_at, product_id, kind, qty, note) VALUES (?,?,?,?,?)",
                (now, it["id"], "بيع", -float(it["qty"]), invoice),
            )
        if method in ("cash", "mixed") and float(paid or 0) > 0:
            _cash_on_conn(conn, "in", paid, f"بيع {invoice}", user_id)
        # بيع آجل: الدين + قيد الدفتر داخل نفس المعاملة (§B: سجلات مرتبطة
        # في Tx واحدة — فشل أي جزء = تراجع كامل بلا بيع بلا دين)
        if method == "credit" and customer_id:
            amt = float(total or 0)
            conn.execute(
                "UPDATE customers SET debt = debt + ? WHERE id=?",
                (amt, customer_id),
            )
            conn.execute(
                "INSERT INTO customer_ledger (customer_id, created_at, kind,"
                " amount, note, sale_id) VALUES (?,?,?,?,?,?)",
                (customer_id, now, "debit", amt,
                 f"{'جملة' if channel == 'wholesale' else 'فاتورة'} {invoice}",
                 sale_id),
            )
        _audit.audit(conn, "sale", entity="sales", entity_id=invoice,
                     user_id=user_id, correlation_id=corr,
                     after={"invoice_no": invoice, "total": total,
                            "payment_method": method, "channel": channel,
                            "items": len(items)})
        conn.commit()
    except Exception:
        conn.rollback()
        conn.close()
        raise
    conn.close()
    return invoice


def sales_today():
    conn = get_conn()
    today = datetime.now().strftime("%Y-%m-%d")
    row = conn.execute(
        "SELECT COUNT(*) n, COALESCE(SUM(total),0) s FROM sales WHERE date(created_at)=? AND status='completed'",
        (today,),
    ).fetchone()
    conn.close()
    return int(row["n"]), float(row["s"])


def recent_sales(limit=50):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM sales ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def all_products():
    conn = get_conn()
    rows = conn.execute(
        "SELECT p.*, c.name_ar AS cat_ar FROM products p LEFT JOIN categories c ON c.id=p.category_id ORDER BY p.id"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _upsert_product_conn(conn, data, pid=None):
    cur = conn.cursor()
    wp = data.get("wholesale_price")
    if wp is None:
        wp = round(float(data["price"]) * 0.85, 2)
    wmin = data.get("wholesale_min", 5)
    locked = int(data.get("price_locked", 1))
    if pid:
        old = conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if old and old["price_locked"] and not data.get("unlock_prices"):
            data["price"] = old["price"]
            data["cost"] = old["cost"]
            wp = old["wholesale_price"] if old["wholesale_price"] is not None else wp
            wmin = old["wholesale_min"] if old["wholesale_min"] is not None else wmin
            locked = 1
    if pid:
        cur.execute(
            """UPDATE products SET sku=?, barcode=?, name_ar=?, name_fr=?, category_id=?,
               price=?, cost=?, stock=?, unit=?, emoji=?, wholesale_price=?, wholesale_min=?, price_locked=?, expiry_date=?, wholesale_unit=? WHERE id=?""",
            (
                data["sku"], data["barcode"], data["name_ar"], data["name_fr"],
                data["category_id"], data["price"], data["cost"], data["stock"],
                data["unit"], data["emoji"], wp, wmin, locked, data.get("expiry_date") or "", data.get("wholesale_unit") or data.get("unit") or "قطعة", pid,
            ),
        )
    else:
        cur.execute(
            """INSERT INTO products (sku, barcode, name_ar, name_fr, category_id, price, cost, stock, unit, emoji, wholesale_price, wholesale_min, price_locked, expiry_date, wholesale_unit)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                data["sku"], data["barcode"], data["name_ar"], data["name_fr"],
                data["category_id"], data["price"], data["cost"], data["stock"],
                data["unit"], data["emoji"], wp, wmin, 1, data.get("expiry_date") or "", data.get("wholesale_unit") or data.get("unit") or "قطعة",
            ),
        )
    return pid if pid else cur.lastrowid


def upsert_product(data, pid=None):
    """إضافة/تعديل منتج (بما فيه المخزون) — معاملة واحدة + مرآة §7.2."""
    conn = get_conn()
    try:
        new_pid = _upsert_product_conn(conn, data, pid)
        _sync_mirror(conn, new_pid)
        _audit.audit(conn, "product.update" if pid else "product.create",
                     entity="products", entity_id=new_pid,
                     user_id=data.get("user_id"),
                     after={"sku": data.get("sku"),
                            "stock": data.get("stock")})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return new_pid


def delete_product(pid, user_id=None):
    """حذف ناعم (active=0) — معاملة + قيد تدقيق §6 (حذف منتج)."""
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT active FROM products WHERE id=?", (pid,)).fetchone()
        if not row:
            raise ValueError("منتج غير موجود")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
        _audit.audit(conn, "product.delete", entity="products",
                     entity_id=pid, user_id=user_id,
                     before={"active": row[0]}, after={"active": 0})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def authenticate_pin(pin):
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE pin=? AND COALESCE(active,1)=1 AND pin!=''", (pin,)).fetchone()
    conn.close()
    return dict(row) if row else None


ADMIN_PERMS = "all"
EMPLOYEE_PERMS = "pos,sales,wholesale,customers"


def apply_role_permissions(user):
    if not user:
        return user
    u = dict(user)
    name = (u.get("username") or "").strip().lower()
    if name == "admin" or u.get("role") == "admin":
        u["role"] = "admin"
        u["permissions"] = ADMIN_PERMS
    else:
        u["role"] = u.get("role") or "cashier"
        p = (u.get("permissions") or "").strip()
        if not p or p == "all":
            u["permissions"] = EMPLOYEE_PERMS
    return u


def authenticate_user(username, password):
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM users WHERE username=? AND COALESCE(active,1)=1",
            ((username or "").strip(),),
        ).fetchone()
        if not row:
            _audit.audit(conn, "login", username=(username or "").strip(),
                         result="denied", after={"reason": "unknown_user"})
            conn.commit()
            return None
        u = dict(row)
        stored = u.get("password") or ""
        plain = password or ""
        ok = False
        legacy_plain = False
        if sec.is_hashed(stored):
            ok = sec.verify_password(plain, stored)
        elif stored and stored == plain:
            ok = True
            legacy_plain = True
        _audit.audit(conn, "login", user_id=u["id"], username=u["username"],
                     result="ok" if ok else "denied",
                     after={"method": "password",
                            "legacy_upgrade": bool(legacy_plain and ok)})
        conn.commit()
        if legacy_plain and ok:
            conn.execute(
                "UPDATE users SET password=?, must_change_pw=1 WHERE id=?",
                (sec.hash_password(plain), u["id"]),
            )
            conn.commit()
            u["must_change_pw"] = 1
        if not ok:
            return None
        u.pop("password", None)
        u.pop("pin", None)
        return apply_role_permissions(u)
    finally:
        conn.close()


def set_user_password(uid, plain, must_change=False):
    """تغيير كلمة مرور — معاملة واحدة: التحديث + قيد التدقيق (بلا مادة سرية)."""
    _require_admin_or_self(uid, "تغيير كلمة مرور")
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE users SET password=?, must_change_pw=? WHERE id=?",
            (sec.hash_password(plain), 1 if must_change else 0, uid),
        )
        _audit.audit(conn, "user.update", entity="users", entity_id=uid,
                     user_id=uid,
                     after={"password_changed": True,
                            "must_change": bool(must_change)})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_sale_by_invoice(invoice):
    conn = get_conn()
    sale = conn.execute("SELECT * FROM sales WHERE invoice_no=?", (invoice,)).fetchone()
    if not sale:
        conn.close()
        return None, []
    items = conn.execute("SELECT * FROM sale_items WHERE sale_id=?", (sale["id"],)).fetchall()
    conn.close()
    return dict(sale), [dict(i) for i in items]


def last_sale():
    conn = get_conn()
    sale = conn.execute("SELECT * FROM sales ORDER BY id DESC LIMIT 1").fetchone()
    if not sale:
        conn.close()
        return None, []
    items = conn.execute("SELECT * FROM sale_items WHERE sale_id=?", (sale["id"],)).fetchall()
    conn.close()
    return dict(sale), [dict(i) for i in items]


def get_setting(key, default=""):
    conn = get_conn()
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


# إعدادات حساسة تُدقَّق عند تغييرها — **القيمة لا تُسجَّل إطلاقاً** (§F)
SENSITIVE_SETTINGS = frozenset(
    {"net_password", "net_mode", "net_host", "net_port", "net_token", "scan_token"})

# ==========================================================================
# بوابة الصلاحيات في طبقة العمليات (§9) — لا في الواجهة فقط.
# سياق الجلسة يُضبط عند تسجيل الدخول (main.MainWindow) ويُرفع عند الإغلاق.
# بلا سياق (اختبارات · أدوات · RPC مُصادق عليه) = بلا تغيير — توافق كامل.
# لا تغيير في أي مخطط (حسابات العملاء/المستخدمين الحالية تبقى كما هي).
# ==========================================================================
# None is reserved for trusted in-process tools/bootstrap (legacy contract).
# A closed interactive session is distinct: it must not regain tool privileges.
_SIGNED_OUT = object()
_CURRENT_USER = ContextVar("alasil_current_user", default=None)


def set_current_user(user):
    """Set this execution context only; None explicitly selects trusted tooling."""
    _CURRENT_USER.set(dict(user) if user else None)


def clear_current_user():
    """End an interactive session without granting no-context tool privileges."""
    _CURRENT_USER.set(_SIGNED_OUT)


@contextmanager
def user_context(user):
    """Temporarily bind an already authenticated identity, then restore it."""
    token = _CURRENT_USER.set(dict(user) if user else _SIGNED_OUT)
    try:
        yield
    finally:
        _CURRENT_USER.reset(token)


def current_user():
    u = _CURRENT_USER.get()
    return dict(u) if isinstance(u, dict) else None


def _require_admin(op):
    u = _CURRENT_USER.get()
    if u is None:  # trusted tooling only; never supplied by HTTP input
        return
    if (u is _SIGNED_OUT or not u.get("active", 1)
            or str(u.get("role") or "").lower() != "admin"):
        raise PermissionError(
            f"عملية إدارية ({op}) — صلاحيات مدير النظام مطلوبة")


def _require_admin_or_self(uid, op):
    u = _CURRENT_USER.get()
    if u is None:
        return
    if u is _SIGNED_OUT or not u.get("active", 1):
        raise PermissionError("انتهت الجلسة — أعد تسجيل الدخول")
    if str(u.get("role") or "").lower() == "admin":
        return
    try:
        own = int(uid) == int(u.get("id") or -1)
    except (TypeError, ValueError):
        own = False
    if not own:
        raise PermissionError(
            f"عملية إدارية ({op}) — صلاحيات مدير النظام مطلوبة")


def set_setting(key, value):
    if key in SENSITIVE_SETTINGS:
        _require_admin("إعدادات الشبكة/الأسرار")
    conn = get_conn()
    try:
        conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
        if key in SENSITIVE_SETTINGS:
            _audit.audit(conn, "settings", entity="settings", entity_id=key,
                         after={"key": key})   # المفتاح فقط — لا القيمة
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def tax_rate():
    try:
        return float(get_setting("tax_rate", "0.19"))
    except ValueError:
        return 0.19


def upsert_category(name_ar, name_fr, color="#1A4B8C", cid=None):
    conn = get_conn()
    cur = conn.cursor()
    if cid:
        cur.execute("UPDATE categories SET name_ar=?, name_fr=?, color=? WHERE id=?", (name_ar, name_fr, color, cid))
    else:
        mx = cur.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM categories").fetchone()[0]
        cur.execute(
            "INSERT INTO categories (name_ar, name_fr, color, sort_order) VALUES (?,?,?,?)",
            (name_ar, name_fr, color, mx),
        )
    conn.commit()
    conn.close()


def delete_category(cid):
    if int(cid) == 1:
        return False
    conn = get_conn()
    conn.execute("UPDATE products SET category_id=2 WHERE category_id=?", (cid,))
    conn.execute("DELETE FROM categories WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    return True


def return_sale(invoice):
    """إرجاع فاتورة: مخزون+ · حركات · عكس مالي — معاملة واحدة (§B)."""
    conn = get_conn()
    try:
        sale = conn.execute("SELECT * FROM sales WHERE invoice_no=?", (invoice,)).fetchone()
        if not sale or sale["status"] == "returned":
            return False
        conn.execute("BEGIN IMMEDIATE")
        items = conn.execute("SELECT * FROM sale_items WHERE sale_id=?", (sale["id"],)).fetchall()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for it in items:
            if it["product_id"]:
                conn.execute("UPDATE products SET stock = stock + ? WHERE id=?", (it["qty"], it["product_id"]))
                _sync_mirror(conn, it["product_id"])
                conn.execute(
                    "INSERT INTO stock_moves (created_at, product_id, kind, qty, note) VALUES (?,?,?,?,?)",
                    (now, it["product_id"], "إرجاع", float(it["qty"]), invoice),
                )
        conn.execute("UPDATE sales SET status='returned' WHERE id=?", (sale["id"],))
        paid = float(sale["paid"] or 0)
        method = sale["payment_method"] or ""
        if method in ("cash", "mixed") and paid > 0:
            _cash_on_conn(conn, "out", paid, f"إرجاع {invoice}", sale["user_id"] or 1)
        cid = sale["customer_id"] if "customer_id" in sale.keys() else None
        if cid and method == "credit":
            amt = float(sale["total"] or 0)
            conn.execute("UPDATE customers SET debt = debt - ? WHERE id=?", (amt, cid))
            conn.execute(
                "INSERT INTO customer_ledger (customer_id, created_at, kind, amount, note, sale_id) VALUES (?,?,?,?,?,?)",
                (cid, now, "payment", -amt, f"إلغاء دين {invoice}", sale["id"]),
            )
        _audit.audit(conn, "invoice.return", entity="sales", entity_id=invoice,
                     user_id=sale["user_id"],
                     after={"invoice_no": invoice,
                            "total": sale["total"]})
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def delete_sale(invoice):
    """حذف فاتورة نهائياً: يعيد المخزون ويعكس الحركات المالية ثم يحذف البنود والفاتورة.

    لا يُستدعى لفاتورة مرتجعة (مخزونها سبق إعادته) — الزر معطّل لها في الواجهة.
    """
    conn = get_conn()
    try:
        sale = conn.execute("SELECT * FROM sales WHERE invoice_no=?", (invoice,)).fetchone()
        if not sale or sale["status"] == "returned":
            # مرتجع = مخزونه سبق إعادته — حذفه يُزدوج الإرجاع
            return False
        conn.execute("BEGIN IMMEDIATE")
        items = conn.execute("SELECT * FROM sale_items WHERE sale_id=?", (sale["id"],)).fetchall()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        #1) إعادة الكميات للمخزون + حركات مخزون
        for it in items:
            if it["product_id"]:
                conn.execute("UPDATE products SET stock = stock + ? WHERE id=?",
                             (it["qty"], it["product_id"]))
                _sync_mirror(conn, it["product_id"])
                conn.execute(
                    "INSERT INTO stock_moves (created_at, product_id, kind, qty, note) VALUES (?,?,?,?,?)",
                    (now, it["product_id"], "حذف فاتورة", float(it["qty"]), invoice),
                )
        #2) عكس الحركة المالية (كما في الإرجاع)
        paid = float(sale["paid"] or 0)
        method = sale["payment_method"] or ""
        if method in ("cash", "mixed") and paid > 0:
            _cash_on_conn(conn, "out", paid, f"حذف فاتورة {invoice}", sale["user_id"] or 1)
        cid = sale["customer_id"] if "customer_id" in sale.keys() else None
        if cid and method == "credit":
            amt = float(sale["total"] or 0)
            # WHERE إلزامي: بدونه يُخصم من كل العملاء (إصلاح حرج)
            conn.execute("UPDATE customers SET debt = debt - ? WHERE id=?", (amt, cid))
            conn.execute(
                "INSERT INTO customer_ledger (customer_id, created_at, kind, amount, note, sale_id) VALUES (?,?,?,?,?,?)",
                (cid, now, "payment", -amt, f"حذف دين {invoice}", None),
            )
        #3) فك ربط القيود ثم الحذف
        conn.execute("UPDATE customer_ledger SET sale_id=NULL WHERE sale_id=?", (sale["id"],))
        conn.execute("DELETE FROM sale_items WHERE sale_id=?", (sale["id"],))
        conn.execute("DELETE FROM sales WHERE id=?", (sale["id"],))
        _audit.audit(conn, "invoice.delete", entity="sales", entity_id=invoice,
                     user_id=sale["user_id"],
                     after={"deleted": invoice, "paid": paid,
                            "method": method})
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return True


def save_hold(user_id, items, discount):
    import json
    conn = get_conn()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO holds (created_at, user_id, payload) VALUES (?,?,?)",
        (now, user_id, json.dumps({"items": items, "discount": discount}, ensure_ascii=False)),
    )
    hid = cur.lastrowid
    conn.commit()
    conn.close()
    return hid


def list_holds():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM holds ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def pop_hold(hid):
    import json
    conn = get_conn()
    row = conn.execute("SELECT * FROM holds WHERE id=?", (hid,)).fetchone()
    if not row:
        conn.close()
        return None
    conn.execute("DELETE FROM holds WHERE id=?", (hid,))
    conn.commit()
    conn.close()
    return json.loads(row["payload"])


def report_overview():
    conn = get_conn()
    today = datetime.now().strftime("%Y-%m-%d")
    t = conn.execute(
        "SELECT COUNT(*) n, COALESCE(SUM(total),0) s FROM sales WHERE date(created_at)=? AND status='completed'",
        (today,),
    ).fetchone()
    allr = conn.execute(
        "SELECT COUNT(*) n, COALESCE(SUM(total),0) s FROM sales WHERE status='completed'"
    ).fetchone()
    by_pay = conn.execute(
        "SELECT payment_method, COUNT(*) n, COALESCE(SUM(total),0) s FROM sales WHERE status='completed' GROUP BY payment_method"
    ).fetchall()
    by_cat = conn.execute(
        """SELECT c.name_ar, COALESCE(SUM(si.total),0) s, COUNT(*) n
           FROM sale_items si
           JOIN products p ON p.id=si.product_id
           JOIN categories c ON c.id=p.category_id
           JOIN sales sl ON sl.id=si.sale_id AND sl.status='completed'
           GROUP BY c.id ORDER BY s DESC"""
    ).fetchall()
    low = conn.execute("SELECT * FROM products WHERE active=1 AND stock<=5 ORDER BY stock").fetchall()
    conn.close()
    return {
        "today_n": t["n"], "today_s": t["s"],
        "all_n": allr["n"], "all_s": allr["s"],
        "by_pay": [dict(r) for r in by_pay],
        "by_cat": [dict(r) for r in by_cat],
        "low": [dict(r) for r in low],
    }


def list_users():
    conn = get_conn()
    rows = conn.execute("SELECT id, username, display_name, role FROM users").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_user_pin(uid, pin):
    _require_admin_or_self(uid, "تغيير PIN")
    conn = get_conn()
    conn.execute("UPDATE users SET pin=? WHERE id=?", (pin, uid))
    conn.commit()
    conn.close()


def next_customer_code():
    conn = get_conn()
    n = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] + 1
    conn.close()
    return f"C-{n:04d}"


def list_customers(q=""):
    conn = get_conn()
    if q:
        like = f"%{q}%"
        rows = conn.execute(
            "SELECT * FROM customers WHERE name LIKE ? OR phone LIKE ? OR code LIKE ? ORDER BY id DESC",
            (like, like, like),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM customers ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_customer(cid):
    conn = get_conn()
    row = conn.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
    conn.close()
    return dict(row) if row else None


def upsert_customer(data, cid=None):
    conn = get_conn()
    cur = conn.cursor()
    if cid:
        cur.execute(
            """UPDATE customers SET name=?, phone=?, national_id=?, address=?, city=?,
               credit_limit=?, notes=? WHERE id=?""",
            (data["name"], data["phone"], data["national_id"], data["address"],
             data["city"], data["credit_limit"], data["notes"], cid),
        )
        nid = cid
    else:
        code = data.get("code") or next_customer_code()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute(
            """INSERT INTO customers (code,name,phone,national_id,address,city,credit_limit,debt,notes,created_at)
               VALUES (?,?,?,?,?,?,?,0,?,?)""",
            (code, data["name"], data["phone"], data["national_id"], data["address"],
             data["city"], data["credit_limit"], data["notes"], now),
        )
        nid = cur.lastrowid
    conn.commit()
    conn.close()
    return nid


def add_debt(customer_id, amount, note="", sale_id=None, user_id=None):
    """إضافة/إنقاص دين عميل: تحديث + دفتر في معاملة واحدة (§3)."""
    amt = float(amount or 0)
    if abs(amt) < 1e-9:
        raise ValueError("قيمة الدين لا تكون صفراً")
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM customers WHERE id=?",
                            (customer_id,)).fetchone():
            raise ValueError("عميل غير موجود")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE customers SET debt = debt + ? WHERE id=?",
                     (amt, customer_id))
        conn.execute(
            "INSERT INTO customer_ledger (customer_id, created_at, kind, amount, note, sale_id) VALUES (?,?,?,?,?,?)",
            (customer_id, now, "debit" if amt >= 0 else "payment", amt,
             note, sale_id),
        )
        _audit.audit(conn, "debt.add", entity="customers", entity_id=customer_id,
               user_id=user_id,
               after={"amount": amt, "note": note or ""})
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def pay_debt(customer_id, amount, note="تسديد", user_id=None):
    """دفعة عميل: خصم الدين + قيد الدفتر + حركة صندوق في **معاملة واحدة**.

    (هذه هي «save_customer_payment» في المتطلبات — مسار واحد بلا تكرار.)
    يرفع ValueError عند مبلغ غير موجب أو عميل غير موجود — لا جزئيات.
    """
    amt = round(float(amount or 0), 2)
    if amt <= 0:
        raise ValueError("قيمة الدفعة يجب أن تكون موجبة")
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT name FROM customers WHERE id=?",
                           (customer_id,)).fetchone()
        if not row:
            raise ValueError("عميل غير موجود")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE customers SET debt = debt - ? WHERE id=?",
                     (amt, customer_id))
        conn.execute(
            "INSERT INTO customer_ledger (customer_id, created_at, kind, amount, note, sale_id) VALUES (?,?,?,?,?,?)",
            (customer_id, now, "payment", -amt, note, None))
        _cash_on_conn(conn, "in", amt, f"تسديد عميل #{customer_id} {note}", 1)
        _audit.audit(conn, "debt.pay", entity="customers", entity_id=customer_id,
               user_id=user_id,
               after={"amount": amt, "customer": row[0], "note": note or ""})
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ==========================================================================
# تذكيرات الديون عبر WhatsApp (إضافات جديدة — لا تعدّل جداول العملاء/الديون)
# ==========================================================================
def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log_debt_reminder(rid, action, detail=""):
    q(
        "INSERT INTO debt_reminder_log (reminder_id, action, detail, created_at) VALUES (?,?,?,?)",
        (int(rid), action, detail or "", _now()),
        commit=True,
    )


def add_debt_reminder(customer_id, amount, due_date, remind_date=None, note="", enabled=1):
    """إنشاء تذكير دين جديد (لا يمسّ جدول العملاء — قراءة فقط لبيانات العميل)."""
    row = q("SELECT id, phone FROM customers WHERE id=?", (int(customer_id),), one=True)
    if not row:
        raise ValueError("عميل غير موجود")
    # رغبة العميل في عدم التلقي تُحترم دائماً: opt_out يمنع إعادة الإنشاء مفعّلاً
    opted_out = q(
        "SELECT 1 AS x FROM debt_reminders WHERE customer_id=? AND opt_out=1 LIMIT 1",
        (int(customer_id),),
        one=True,
    )
    if opted_out:
        enabled = 0
    remind = remind_date or due_date
    rid = q(
        """INSERT INTO debt_reminders
           (customer_id, amount, due_date, remind_date, enabled, opt_out, status, note, created_at)
           VALUES (?,?,?,?,?,0,'pending',?,?)""",
        (int(customer_id), float(amount or 0), str(due_date), str(remind),
         1 if enabled else 0, note or "", _now()),
        commit=True,
    )
    new_id = rid if isinstance(rid, int) else int(rid or 0)
    log_debt_reminder(new_id, "created", f"مبلغ={amount} استحقاق={due_date} تذكير={remind}")
    return new_id


def auto_reminder_for_credit(customer_id, amount, invoice_no=""):
    """تذكير تلقائي عند تسجيل بيع آجل: موعد +7 أيام، قابل للتعديل، يحترم opt_out."""
    from datetime import timedelta
    due = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
    return add_debt_reminder(
        customer_id, amount, due, remind_date=due,
        note=f"بيع آجل {invoice_no}".strip(), enabled=1,
    )


def list_debt_reminders():
    """كل التذكيرات مع اسم العميل وهاتفه ورصيد دينه الحالي (مباشر)."""
    return q(
        """SELECT r.*, c.name AS cust_name, c.phone AS cust_phone,
                  COALESCE(c.debt,0) AS remaining, c.code AS cust_code
           FROM debt_reminders r
           JOIN customers c ON c.id = r.customer_id
           ORDER BY date(r.remind_date) ASC, r.id DESC""",
    )


def get_debt_reminder(rid):
    return q(
        """SELECT r.*, c.name AS cust_name, c.phone AS cust_phone,
                  COALESCE(c.debt,0) AS remaining
           FROM debt_reminders r JOIN customers c ON c.id=r.customer_id
           WHERE r.id=?""",
        (int(rid),),
        one=True,
    )


def due_debt_reminders():
    """التي حان موعد تذكيرها ولم تُسدَّد ولم تُوقف ولم تُشعَر بها اليوم."""
    today = datetime.now().strftime("%Y-%m-%d")
    return q(
        """SELECT r.*, c.name AS cust_name, c.phone AS cust_phone,
                  COALESCE(c.debt,0) AS remaining
           FROM debt_reminders r JOIN customers c ON c.id=r.customer_id
           WHERE r.enabled=1 AND r.opt_out=0
             AND date(r.remind_date) <= date('now','localtime')
             AND COALESCE(c.debt,0) > 0.009
             AND r.last_notify_date != ?
           ORDER BY date(r.remind_date)""",
        (today,),
    )


def mark_reminders_notified(rids):
    """منع تكرار الإشعار: يُسجَّل تاريخ اليوم لكل تذكير مُشعَر به."""
    today = datetime.now().strftime("%Y-%m-%d")
    conn = get_conn()
    for rid in rids:
        conn.execute(
            "UPDATE debt_reminders SET last_notify_date=?, "
            "status=CASE WHEN status='pending' THEN 'notified' ELSE status END WHERE id=?",
            (today, int(rid)),
        )
        conn.execute(
            "INSERT INTO debt_reminder_log (reminder_id, action, detail, created_at) VALUES (?,?,?,?)",
            (int(rid), "notified", "إشعار المدير عند تشغيل البرنامج", _now()),
        )
    conn.commit()
    conn.close()


def settle_paid_reminders():
    """إيقاف التذكيرات تلقائياً عند تسديد الدين بالكامل (تسجيل مرة واحدة)."""
    conn = get_conn()
    rows = conn.execute(
        """SELECT r.id FROM debt_reminders r JOIN customers c ON c.id=r.customer_id
           WHERE r.enabled=1 AND COALESCE(c.debt,0) <= 0.009"""
    ).fetchall()
    n = 0
    for row in rows:
        rid = int(row[0] if not hasattr(row, "keys") else row["id"])
        cur = conn.execute(
            "UPDATE debt_reminders SET enabled=0, status='paid' WHERE id=? AND status!='paid'",
            (rid,),
        )
        if cur.rowcount:
            conn.execute(
                "INSERT INTO debt_reminder_log (reminder_id, action, detail, created_at) VALUES (?,?,?,?)",
                (rid, "paid_auto", "سُدِّد الدين بالكامل — أُوقف التذكير", _now()),
            )
            n += 1
    conn.commit()
    conn.close()
    return n


def postpone_debt_reminder(rid, new_date):
    conn = get_conn()
    conn.execute(
        "UPDATE debt_reminders SET remind_date=?, status='postponed' WHERE id=?",
        (str(new_date), int(rid)),
    )
    conn.commit()
    conn.close()
    log_debt_reminder(rid, "postponed", f"موعد جديد={new_date}")


def stop_debt_reminder(rid, opt_out=True):
    """إيقاف التذكير (opt_out=1 يحترم رغبة العميل ويمنع أي تذكير مستقبلي)."""
    conn = get_conn()
    conn.execute(
        "UPDATE debt_reminders SET enabled=0, opt_out=?, status='stopped' WHERE id=?",
        (1 if opt_out else 0, int(rid)),
    )
    conn.commit()
    conn.close()
    log_debt_reminder(rid, "stopped", "إيقاف التذكير" + (" — لا رسائل مستقبلية" if opt_out else ""))


def mark_reminder_sent(rid):
    """تأكيد المدير أنه أرسل الرسالة فعلاً داخل واتساب (لا ادعاء قبل التأكيد)."""
    conn = get_conn()
    conn.execute(
        "UPDATE debt_reminders SET status='sent', last_sent_at=?, enabled=0 WHERE id=?",
        (_now(), int(rid)),
    )
    conn.commit()
    conn.close()
    log_debt_reminder(rid, "sent", "أكّد المدير الإرسال داخل واتساب")


def log_reminder_opened(rid):
    log_debt_reminder(rid, "opened", "فُتحت المحادثة دون تأكيد الإرسال")


def get_reminder_log(rid):
    return q(
        "SELECT * FROM debt_reminder_log WHERE reminder_id=? ORDER BY id DESC LIMIT 60",
        (int(rid),),
    )


def customer_ledger(cid):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM customer_ledger WHERE customer_id=? ORDER BY id DESC LIMIT 80", (cid,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def customer_payload(c):
    return (
        f"ALASIL|{c.get('code')}|{c.get('name')}|{c.get('phone')}|"
        f"{c.get('national_id')}|{c.get('address')}|{c.get('city')}|"
        f"LIM={c.get('credit_limit')}|DEBT={c.get('debt')}|ID={c.get('id')}"
    )


def parse_customer_payload(text):
    """يكشف رمز QR بطاقة العميل (ALASIL|…|ID=n) → العميل أو None.

    لا يُمسّ رموز المنتجات (لا تبدأ ALASIL|) — يُستخدم عند المسح
    بالهاتف لتحديد العميل وتسجيل أي بيع آجل في حسابه.
    """
    s = (text or "").strip()
    if not s.startswith("ALASIL|"):
        return None
    cid = None
    for seg in s.split("|"):
        seg = seg.strip()
        if seg.startswith("ID="):
            try:
                cid = int(seg[3:])
            except ValueError:
                return None
    if cid is None:
        return None
    try:
        return get_customer(cid)
    except Exception:
        return None


# ==========================================================================
# اختصاصات المتجر — ملف خاص بالمطور: specializations.json
# كان جداول في قاعدة البيانات؛ الآن الملف هو مصدر الحقيقة.
# ترحيل تلقائي وآمن: بيانات DB القديمة تُصدَّر إلى الملف ولا تُحذف أبداً.
# توقيعات الدوال ثابتة — واجهات main.py/spec_office.py تعمل كما هي.
# ==========================================================================
def _specs_path():
    return _editable_resource("specializations.json")


def _write_specs(items):
    """كتابة ذرّية (tmp + replace) — لا يُصفَّر الملف عند فشل الكتابة."""
    path = _specs_path()
    tmp = path.with_name("specializations.json.tmp")
    payload = {"version": 1, "specializations": items}
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp.replace(path)


def _read_specs_file(path):
    """قراءة ملف الاختصاصات → القائمة أو None (تلف/غياب).

    الملف التالف يُؤرشَف (بلا فقدان) ويُعيد None لإعادة الترحيل من DB.
    """
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        items = (
            data.get("specializations")
            if isinstance(data, dict)
            else (data if isinstance(data, list) else None)
        )
        if isinstance(items, list):
            return [
                x for x in items
                if isinstance(x, dict) and (x.get("name_ar") or x.get("id"))
            ]
    except Exception:
        # ملف تالف: نحفظه كأرشيف (بلا فقدان) ثم نُعيد الترحيل من DB
        try:
            path.replace(
                path.with_name(
                    "specializations.corrupt-"
                    + datetime.now().strftime("%Y%m%d%H%M%S") + ".json"
                )
            )
        except Exception:
            pass
    return None


def _legacy_db_specs():
    """جداول DB القديمة (specializations + spec_images) — قراءة فقط.

    تبقى كما هي (لا حذف ولا تعديل) وتُستخدم للترحيل/التجميع.
    """
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM specializations ORDER BY id").fetchall()
        imgs = [
            dict(r)
            for r in conn.execute("SELECT * FROM spec_images ORDER BY id").fetchall()
        ]
    finally:
        conn.close()
    items = []
    for r in rows:
        d = dict(r)
        try:
            iid = int(d.pop("id"))
        except Exception:
            continue
        d["id"] = iid
        d["images"] = [
            {"id": int(m["id"]), "path": m.get("path") or "",
             "title": m.get("title") or "", "created_at": m.get("created_at") or ""}
            for m in imgs
            if int(m.get("spec_id") or 0) == iid
        ]
        items.append(d)
    return items


def _merge_legacy_specs(file_items, db_items):
    """تجميع تراث DB في قائمة الملف — بدون استبدال ولا تكرار.

    · الاحتفاظ بتعريفات الملف (IDs/relations/images) كما هي (لا استبدال)
    · إلحاق صفوف DB التي IDها غير موجود في الملف (اختصاصات مخصّصة قديمة)
    · الصور تُلحَق فقط بالصفوف المُلحَقة (لا استبدال صور الملف)
    · التجميع يحافظ على IDs والصور الأصلية (لا فقدان)
    """
    present = set()
    for it in file_items:
        try:
            present.add(int(it.get("id") or 0))
        except Exception:
            pass
    merged = list(file_items)
    for d in db_items:
        try:
            iid = int(d.get("id") or 0)
        except Exception:
            continue
        if iid in present:
            continue          # موجود أصلاً — لا تكرار ولا استبدال
        merged.append(d)
        present.add(iid)
    return merged


def ensure_specs_file():
    """قراءة الملف — مع ترحيل/تجميع آمن من جداول DB عند التشغيل.

    D4: في التثبيت المجمّد، أول تشغيل يزرع الملف المُدمج (bundled) في
    AppData. لا يحلّ هذا التجميع محل تراث DB المخصّص: الصفوف القديمة
    من DB التي IDها غير موجود في الملف تُلحَق (IDs وصورها محفوظة، لا
    تكرار ولا استبدال). الكتابة تحصل فقط في موقع بيانات المستخدم
    (AppData) — لا كتابة في ROOT عندما تكون بيانات المستخدم خارجه.
    """
    path = _specs_path()
    file_items = _read_specs_file(path)
    if file_items is not None:
        # الملف موجود (قد يكون المُدمج المزروع) — نُلحِق تراث DB المخصّص
        db_items = _legacy_db_specs()
        if db_items:
            merged = _merge_legacy_specs(file_items, db_items)
            if len(merged) != len(file_items):
                # فُقدت صفوف DB مخصّصة → نكتب التجميع في موقع المستخدم فقط
                if not str(path).startswith(str(ROOT)):
                    _write_specs(merged)
                return merged
        return file_items
    # ── ترحيل من جداول DB القديمة (تبقى كما هي — لا حذف ولا تعديل) ──
    items = _legacy_db_specs()
    _write_specs(items)
    return items


def _specs_next_id(items):
    """معرّف جديد = الأكبر في الملف +1 (يشمل معرّفات الصور)."""
    mx = 0
    for it in items:
        try:
            mx = max(mx, int(it.get("id") or 0))
        except Exception:
            pass
        for im in (it.get("images") or []):
            try:
                mx = max(mx, int(im.get("id") or 0))
            except Exception:
                pass
    return mx + 1


def list_specs():
    items = ensure_specs_file()
    def _key(x):
        try:
            return int(x.get("id") or 0)
        except Exception:
            return 0
    return sorted(items, key=_key)


def get_spec(sid):
    for it in list_specs():
        try:
            if int(it.get("id") or 0) == int(sid or 0):
                return it
        except Exception:
            continue
    return None


def upsert_spec(data, sid=None):
    items = ensure_specs_file()
    if sid:
        for it in items:
            try:
                match = int(it.get("id") or 0) == int(sid)
            except Exception:
                match = False
            if not match:
                continue
            # الحقول المُمرَّرة فقط — الغلاف والصور تبقى كما هي
            for k in ("name_ar", "name_fr", "emoji", "color", "notes"):
                if k in data:
                    it[k] = data[k]
            if "cover" in data:
                it["cover"] = data["cover"]
            _write_specs(items)
            return int(it["id"])
        raise ValueError("اختصاص غير موجود")
    nid = _specs_next_id(items)
    items.append({
        "id": nid,
        "name_ar": data.get("name_ar") or "",
        "name_fr": data.get("name_fr") or data.get("name_ar") or "",
        "emoji": data.get("emoji") or "\U0001f3ea",
        "color": data.get("color") or "#1A4B8C",
        "notes": data.get("notes") or "",
        "cover": data.get("cover") or "",
        "images": [],
    })
    _write_specs(items)
    return nid


def delete_spec(sid):
    items = ensure_specs_file()
    keep = []
    for it in items:
        try:
            same = int(it.get("id") or 0) == int(sid)
        except Exception:
            same = False
        if not same:
            keep.append(it)
    _write_specs(keep)


def spec_images(sid):
    spec = get_spec(sid)
    imgs = list((spec or {}).get("images") or [])

    def _iid(m):
        try:
            return int(m.get("id") or 0)
        except Exception:
            return 0
    imgs.sort(key=_iid, reverse=True)  # ORDER BY id DESC مثل النسخة القديمة
    return imgs


def add_spec_image(sid, path, title=""):
    items = ensure_specs_file()
    for it in items:
        try:
            match = int(it.get("id") or 0) == int(sid)
        except Exception:
            match = False
        if not match:
            continue
        iid = _specs_next_id(items)
        it.setdefault("images", []).append({
            "id": iid,
            "path": path,
            "title": title or "",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        _write_specs(items)
        return iid
    raise ValueError("اختصاص غير موجود")


def delete_spec_image(iid):
    items = ensure_specs_file()
    for it in items:
        imgs = it.get("images") or []
        keep = []
        removed = False
        for m in imgs:
            try:
                same = int(m.get("id") or 0) == int(iid)
            except Exception:
                same = False
            if same:
                removed = True
            else:
                keep.append(m)
        if removed:
            it["images"] = keep
            _write_specs(items)
            return


def set_spec_cover(sid, path):
    items = ensure_specs_file()
    for it in items:
        try:
            match = int(it.get("id") or 0) == int(sid)
        except Exception:
            match = False
        if match:
            it["cover"] = path
            _write_specs(items)
            return


def list_units():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM units ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def upsert_unit(name_ar, name_fr, decimal=0, uid=None):
    conn = get_conn()
    if uid:
        conn.execute("UPDATE units SET name_ar=?, name_fr=?, decimal=? WHERE id=?", (name_ar, name_fr, int(decimal), uid))
    else:
        conn.execute("INSERT OR IGNORE INTO units (name_ar, name_fr, decimal) VALUES (?,?,?)", (name_ar, name_fr, int(decimal)))
    conn.commit()
    conn.close()


def delete_unit(uid):
    conn = get_conn()
    conn.execute("DELETE FROM units WHERE id=?", (uid,))
    conn.commit()
    conn.close()


def unit_is_decimal(name):
    conn = get_conn()
    row = conn.execute("SELECT decimal FROM units WHERE name_ar=?", (name or "",)).fetchone()
    conn.close()
    if row:
        return bool(row["decimal"])
    return (name or "") in ("عرام", "غرام", "كلغ", "كغ", "متر", "لتر")


def get_product(pid):
    conn = get_conn()
    row = conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    conn.close()
    return dict(row) if row else None


def q(sql, params=(), one=False, commit=False):
    conn = get_conn()
    cur = conn.execute(sql, params)
    if commit:
        conn.commit()
        lid = cur.lastrowid
        conn.close()
        return lid
    rows = cur.fetchall()
    conn.close()
    if one:
        return dict(rows[0]) if rows else None
    return [dict(r) for r in rows]


def list_suppliers():
    return q("SELECT * FROM suppliers ORDER BY id DESC")


def upsert_supplier(data, sid=None):
    if sid:
        q("UPDATE suppliers SET name=?, phone=?, address=?, notes=? WHERE id=?",
          (data["name"], data["phone"], data["address"], data.get("notes", ""), sid), commit=True)
        return sid
    return q("INSERT INTO suppliers (name, phone, address, debt, notes) VALUES (?,?,?,0,?)",
             (data["name"], data["phone"], data["address"], data.get("notes", "")), commit=True)


def add_supplier_pay(sid, amount, note="تسديد", user_id=None):
    """تسديد مورد: خصم الدين + حركة صندوق في **معاملة واحدة** (§3).

    يرفع ValueError عند مبلغ غير موجب أو مورد غير موجود — لا جزئيات.
    """
    amt = round(float(amount or 0), 2)
    if amt <= 0:
        raise ValueError("قيمة التسديد يجب أن تكون موجبة")
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT name FROM suppliers WHERE id=?",
                           (sid,)).fetchone()
        if not row:
            raise ValueError("مورّد غير موجود")
        conn.execute("UPDATE suppliers SET debt = debt - ? WHERE id=?",
                     (amt, sid))
        _cash_on_conn(conn, "out", amt, f"تسديد مورد #{sid} {note}", 1)
        _audit.audit(conn, "supplier.pay", entity="suppliers", entity_id=sid,
               user_id=user_id,
               after={"amount": amt, "supplier": row[0],
                      "note": note or ""})
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_purchases():
    return q(
        """SELECT p.*, s.name AS supplier FROM purchases p
           LEFT JOIN suppliers s ON s.id=p.supplier_id ORDER BY p.id DESC LIMIT 100"""
    )


def save_purchase(supplier_id, items, paid, user_id=None):
    """استلام شراء فوري: سند + بنود + مخزون + دين مورد + صندوق — معاملة واحدة."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    total = sum(i["qty"] * i["cost"] for i in items)
    inv = "PUR-" + datetime.now().strftime("%Y%m%d%H%M%S")
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "INSERT INTO purchases (invoice_no, supplier_id, created_at, total, paid, status) VALUES (?,?,?,?,?,?)",
            (inv, supplier_id, now, total, paid, "received"),
        )
        pid = cur.lastrowid
        for it in items:
            conn.execute(
                "INSERT INTO purchase_items (purchase_id, product_id, name, qty, cost, total) VALUES (?,?,?,?,?,?)",
                (pid, it["id"], it["name"], it["qty"], it["cost"], it["qty"] * it["cost"]),
            )
            conn.execute("UPDATE products SET stock = stock + ?, cost=? WHERE id=?", (it["qty"], it["cost"], it["id"]))
            _sync_mirror(conn, it["id"])
            conn.execute(
                "INSERT INTO stock_moves (created_at, product_id, kind, qty, note) VALUES (?,?,?,?,?)",
                (now, it["id"], "شراء", it["qty"], inv),
            )
        rest = total - paid
        if rest > 0 and supplier_id:
            conn.execute("UPDATE suppliers SET debt = debt + ? WHERE id=?", (rest, supplier_id))
        if float(paid or 0) > 0:
            _cash_on_conn(conn, "out", paid, f"شراء {inv}", 1)
        _audit.audit(conn, "purchase", entity="purchases", entity_id=inv,
                     user_id=user_id,
                     after={"po_no": inv, "total": total, "paid": paid,
                            "supplier": supplier_id})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return inv


def list_expenses():
    return q("SELECT * FROM expenses ORDER BY id DESC LIMIT 200")


def add_expense(category, amount, note=""):
    """مصروف + حركة صندوق في **معاملة واحدة** (§3): فشل أي جزء = تراجع الكل.

    يرفع ValueError عند مبلغ غير موجب (منع المبالغ السالبة غير المسموحة).
    """
    amt = round(float(amount or 0), 2)
    if amt <= 0:
        raise ValueError("قيمة المصروف يجب أن تكون موجبة")
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = conn.execute(
            "INSERT INTO expenses (created_at, category, amount, note) VALUES (?,?,?,?)",
            (now, category, amt, note))
        _cash_on_conn(conn, "out", amt, f"مصروف: {category} {note}", 1)
        _audit.audit(conn, "expense.add", entity="expenses", entity_id=cur.lastrowid,
               after={"category": category, "amount": amt, "note": note or ""})
        conn.commit()
        return cur.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def open_session(user_id, amount):
    conn = get_conn()
    try:
        open_one = conn.execute(
            "SELECT * FROM cash_sessions WHERE status='open'").fetchone()
        if open_one:
            return open_one["id"]
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = conn.execute(
            "INSERT INTO cash_sessions (opened_at, user_id, open_amount, status) VALUES (?,?,?, 'open')",
            (now, user_id, amount),
        )
        _audit.audit(conn, "cash.open", entity="cash_sessions",
                     entity_id=cur.lastrowid, user_id=user_id,
                     after={"open_amount": amount})
        conn.commit()
        return cur.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def current_session():
    return q("SELECT * FROM cash_sessions WHERE status='open' ORDER BY id DESC", one=True)


def cash_move(kind, amount, note="", user_id=1):
    conn = get_conn()
    try:
        ses = conn.execute(
            "SELECT * FROM cash_sessions WHERE status='open' ORDER BY id DESC"
        ).fetchone()
        if not ses:
            conn.close()
            open_session(user_id, 0)
            conn = get_conn()
            ses = conn.execute(
                "SELECT * FROM cash_sessions WHERE status='open' ORDER BY id DESC"
            ).fetchone()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = conn.execute(
            "INSERT INTO cash_moves (session_id, created_at, kind, amount, note) VALUES (?,?,?,?,?)",
            (ses["id"], now, kind, amount, note),
        )
        _audit.audit(conn, "cash.move", entity="cash_moves",
                     entity_id=cur.lastrowid, user_id=user_id,
                     after={"kind": kind, "amount": amount, "note": note})
        conn.commit()
        return cur.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def close_session(close_amount):
    conn = get_conn()
    try:
        ses = conn.execute(
            "SELECT * FROM cash_sessions WHERE status='open' ORDER BY id DESC"
        ).fetchone()
        if not ses:
            return False
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE cash_sessions SET closed_at=?, close_amount=?, status='closed' WHERE id=?",
            (now, close_amount, ses["id"]),
        )
        _audit.audit(conn, "cash.close", entity="cash_sessions",
                     entity_id=ses["id"], user_id=ses["user_id"],
                     after={"close_amount": close_amount})
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_sessions():
    return q("SELECT * FROM cash_sessions ORDER BY id DESC LIMIT 50")


def list_cash_moves():
    return q("SELECT * FROM cash_moves ORDER BY id DESC LIMIT 80")


def stock_adjust(product_id, qty, note, kind="تسوية", user_id=None):
    """تسوية مخزون: فحص السالب + تحديث + مرآة + حركة — معاملة واحدة."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        row = conn.execute("SELECT stock, name_ar FROM products WHERE id=?", (product_id,)).fetchone()
        if not row:
            raise ValueError("منتج غير موجود")
        new_stock = float(row["stock"] or 0) + float(qty)
        if new_stock < -1e-9:
            raise ValueError(f"لا يمكن أن يصبح المخزون سالباً: {row['name_ar']}")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE products SET stock = stock + ? WHERE id=?", (qty, product_id))
        _sync_mirror(conn, product_id)
        conn.execute(
            "INSERT INTO stock_moves (created_at, product_id, kind, qty, note) VALUES (?,?,?,?,?)",
            (now, product_id, kind, qty, note),
        )
        _audit.audit(conn, "stock.adjust", entity="products",
                     entity_id=product_id, user_id=user_id,
                     after={"diff": qty, "new": new_stock,
                            "reason": note, "kind": kind})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def restore_db(src):
    """استعادة نسخة — يُدقَّق الحدث (نجاح في القاعدة المستعادة · فشل في الحالية)."""
    _require_admin("استعادة نسخة احتياطية")
    src = Path(src)
    if not src.exists():
        try:
            audit_event("db.restore", entity="database",
                        after={"source": src.name,
                               "error": "الملف غير موجود"},
                        result="fail")
        except Exception:
            pass
        raise RuntimeError(f"ملف الاستعادة غير موجود: {src.name}")
    ok, msg = integrity_ok(src)
    if not ok:
        try:
            audit_event("db.restore", entity="database",
                        after={"source": src.name, "error": str(msg)},
                        result="fail")
        except Exception:
            pass
        raise RuntimeError(f"الملف المصدر تالف: {msg}")
    # Snapshot through SQLite, not file copies: both source and destination
    # may have committed WAL pages that are absent from the main .db file.
    dest = DB_PATH
    tmp = dest.with_suffix(".restore.tmp")
    bak = dest.with_suffix(".before_restore.db")

    def copy_database(source, target):
        import time
        deadline = time.monotonic() + 15
        def progress(status, remaining, total):
            if time.monotonic() > deadline:
                raise RuntimeError("قاعدة البيانات مشغولة — أغلق العمليات ثم أعد المحاولة")
        source_conn = sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True, timeout=15)
        target_conn = sqlite3.connect(str(target), timeout=15)
        try:
            source_conn.backup(target_conn, pages=128, progress=progress)
        finally:
            target_conn.close()
            source_conn.close()

    try:
        copy_database(src, tmp)
        ok2, msg2 = integrity_ok(tmp)
        if not ok2:
            raise RuntimeError("ملف الاستعادة تالف")
        # integrity_check alone accepts empty/unrelated SQLite databases.
        check_conn = sqlite3.connect(str(tmp))
        try:
            for sql in ("SELECT id, name_ar, stock FROM products LIMIT 0",
                        "SELECT id, username, role FROM users LIMIT 0",
                        "SELECT key, value FROM settings LIMIT 0"):
                check_conn.execute(sql)
        except sqlite3.Error:
            raise RuntimeError("الملف ليس نسخة احتياطية متوافقة مع ALASIL") from None
        finally:
            check_conn.close()
        if dest.exists():
            copy_database(dest, bak)
        copy_database(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    try:
        # في القاعدة المستعادة (إن وُجد جدول audit_log فيها)
        audit_event("db.restore", entity="database",
                    after={"source": src.name, "backup": bak.name},
                    result="ok")
    except Exception:
        pass
    return dest


def list_stock_moves():
    return q(
        """SELECT m.*, p.name_ar FROM stock_moves m LEFT JOIN products p ON p.id=m.product_id
           ORDER BY m.id DESC LIMIT 120"""
    )


def low_stock(limit=10):
    return q("SELECT * FROM products WHERE active=1 AND stock<=? ORDER BY stock", (limit,))


def expiry_soon(days=30):
    """منتجات قربت انتهاء صالتها (أو انتهت) خلال N يوم."""
    return q(
        "SELECT * FROM products WHERE active=1 AND expiry_date IS NOT NULL "
        "AND TRIM(expiry_date)!='' AND date(expiry_date) <= date('now', ?) "
        "ORDER BY date(expiry_date)",
        (f"+{int(days)} days",),
    )


def profit_report(period="day"):
    conn = get_conn()
    if period == "day":
        where = "date(sl.created_at)=date('now','localtime')"
    elif period == "month":
        where = "strftime('%Y-%m', sl.created_at)=strftime('%Y-%m','now','localtime')"
    else:
        where = "strftime('%Y', sl.created_at)=strftime('%Y','now','localtime')"
    sales = conn.execute(
        f"""SELECT COALESCE(SUM(subtotal - COALESCE(discount,0)),0)
            FROM sales sl WHERE sl.status='completed' AND {where}"""
    ).fetchone()[0]
    costs = conn.execute(
        f"""SELECT COALESCE(SUM(si.qty * COALESCE(NULLIF(si.cost,0), p.cost, 0)),0)
            FROM sale_items si
            JOIN sales sl ON sl.id=si.sale_id AND sl.status='completed'
            LEFT JOIN products p ON p.id=si.product_id
            WHERE {where}"""
    ).fetchone()[0]
    exp = conn.execute(
        f"SELECT COALESCE(SUM(amount),0) FROM expenses WHERE {where.replace('sl.created_at','created_at')}"
    ).fetchone()[0]
    conn.close()
    sales, costs = float(sales or 0), float(costs or 0)
    return {"sales": sales, "costs": costs, "gross": sales - costs, "expenses": float(exp), "net": sales - costs - float(exp)}


def zakat_calc(gold_price_per_gram=0, extra_cash=0, use_sale_price=False):
    """زكاة عروض التجارة: (مخزون + نقد + ديون العملاء − ديون الموردين) × 2.5٪ إذا بلغ النصاب."""
    conn = get_conn()
    if use_sale_price:
        inv = conn.execute("SELECT COALESCE(SUM(stock * price),0) v FROM products WHERE active=1").fetchone()[0]
    else:
        inv = conn.execute("SELECT COALESCE(SUM(stock * COALESCE(cost,0)),0) v FROM products WHERE active=1").fetchone()[0]
    recv = conn.execute("SELECT COALESCE(SUM(debt),0) v FROM customers").fetchone()[0]
    pay = conn.execute("SELECT COALESCE(SUM(debt),0) v FROM suppliers").fetchone()[0]
    cash_row = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN kind='in' THEN amount ELSE -amount END),0) v FROM cash_moves"
    ).fetchone()
    ses = conn.execute("SELECT * FROM cash_sessions WHERE status='open' ORDER BY id DESC LIMIT 1").fetchone()
    cash_moves = float(cash_row[0] or 0)
    open_amt = float(ses["open_amount"] if ses else 0)
    conn.close()
    cash = open_amt + cash_moves + float(extra_cash or 0)
    if cash < 0:
        cash = 0
    inventory = float(inv or 0)
    receivables = float(recv or 0)
    payables = float(pay or 0)
    base = inventory + cash + receivables - payables
    if base < 0:
        base = 0
    nisab = float(gold_price_per_gram or 0) * 85.0  # نصاب الذهب ≈ 85 غراماً
    due = base >= nisab and nisab > 0
    amount = round(base * 0.025, 2) if due else 0.0
    return {
        "inventory": inventory,
        "cash": cash,
        "receivables": receivables,
        "payables": payables,
        "base": base,
        "nisab": nisab,
        "rate": 0.025,
        "due": due,
        "zakat": amount,
    }


def list_users_full():
    return q("SELECT * FROM users ORDER BY role, id")


def get_user(uid):
    return q("SELECT * FROM users WHERE id=?", (uid,), one=True)


def user_can(user, perm):
    if not user:
        return False
    if not user.get("active", 1):
        return False
    user = apply_role_permissions(user)
    if user.get("role") == "admin" or (user.get("username") or "").lower() == "admin":
        return True
    p = (user.get("permissions") or "")
    if p == "all":
        return True
    parts = {x.strip() for x in p.replace(";", ",").split(",") if x.strip()}
    return perm in parts or "all" in parts


def upsert_user(data, uid=None):
    """إنشاء/تعديل مستخدم — معاملة واحدة للصف + قيد تدقيق (بلا أسرار)."""
    _require_admin("إدارة المستخدمين")
    conn = get_conn()
    try:
        if uid:
            conn.execute(
                """UPDATE users SET username=?, display_name=?, role=?, permissions=?,
                   phone=?, salary=?, active=?, hire_date=? WHERE id=?""",
                (
                    data["username"], data["display_name"], data["role"],
                    data["permissions"], data.get("phone", ""),
                    data.get("salary", 0), data.get("active", 1),
                    data.get("hire_date", ""), uid,
                ),
            )
            _audit.audit(conn, "user.update", entity="users", entity_id=uid,
                         after={"username": data["username"],
                                "role": data["role"]})
            conn.commit()
            pw = data.get("password") or data.get("pin")
            if pw:
                set_user_password(uid, pw, must_change=False)
            return uid
        pw = data.get("password") or data.get("pin") or secrets.token_urlsafe(8)
        cur = conn.execute(
            """INSERT INTO users (username, display_name, pin, role, permissions, phone, salary, active, hire_date, password, must_change_pw)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                data["username"], data["display_name"], "",
                data["role"], data["permissions"], data.get("phone", ""),
                data.get("salary", 0), data.get("active", 1), data.get("hire_date", ""),
                sec.hash_password(pw), 1 if not data.get("password") else 0,
            ),
        )
        new_id = cur.lastrowid
        _audit.audit(conn, "user.create", entity="users", entity_id=new_id,
                     after={"username": data["username"],
                            "role": data["role"]})
        conn.commit()
        return new_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def deactivate_user(uid):
    _require_admin("تعطيل مستخدم")
    conn = get_conn()
    try:
        row = conn.execute("SELECT username FROM users WHERE id=?",
                           (uid,)).fetchone()
        conn.execute("UPDATE users SET active=0 WHERE id=?", (uid,))
        _audit.audit(conn, "user.update", entity="users", entity_id=uid,
                     after={"active": 0,
                            "username": row[0] if row else ""})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def log_login(pin, ok):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    q("INSERT INTO login_attempts (created_at, pin, ok) VALUES (?,?,?)",
      (now, pin[-2:].rjust(2, "*") if pin else "", int(ok)), commit=True)


def _networked(fn):
    def wrap(*args, **kwargs):
        import net_sync
        if net_sync.is_client():
            return net_sync.rpc(fn.__name__, list(args), kwargs)
        return fn(*args, **kwargs)
    wrap.__name__ = fn.__name__
    wrap.__doc__ = fn.__doc__
    return wrap


def failed_logins(minutes=15):
    row = q(
        "SELECT COUNT(*) n FROM login_attempts WHERE ok=0 AND created_at >= datetime('now','localtime',?)",
        (f"-{int(minutes)} minutes",), one=True,
    )
    return int(row["n"]) if row else 0


_NET_FUNCS = [
    "fetch_categories", "fetch_products", "find_by_barcode", "save_sale",
    "sales_today", "recent_sales", "all_products", "upsert_product", "delete_product",
    "authenticate_pin", "get_sale_by_invoice", "last_sale", "tax_rate",
    "upsert_category", "delete_category", "return_sale", "save_hold", "list_holds",
    "pop_hold", "report_overview", "list_customers", "get_customer", "upsert_customer",
    "add_debt", "pay_debt", "customer_ledger", "list_specs", "get_spec", "upsert_spec",
    "list_units", "list_suppliers", "upsert_supplier", "add_supplier_pay",
    "list_purchases", "save_purchase", "list_expenses", "add_expense",
    "open_session", "current_session", "cash_move", "close_session", "list_sessions",
    "list_cash_moves", "stock_adjust", "list_stock_moves", "low_stock", "profit_report",
    "list_users_full", "upsert_user", "deactivate_user", "get_user",
]
for _n in _NET_FUNCS:
    if _n in globals():
        globals()[_n] = _networked(globals()[_n])
