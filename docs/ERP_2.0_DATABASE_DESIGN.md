# ALASIL POS 2.0 — تصميم قاعدة البيانات (المرحلة الثانية)

> **الحالة:** وثيقة تصميم وتوثيق **فقط** — أي تنفيذ (SQL/كود/ملفات تشغيل) موقوف بانتظار موافقة صريحة.
> **الفرع:** `arena/873a2a5b-alasil` · **المرجع:** `main@c540201` (PR #37)
> **التاريخ:** 2026-11-28 · **الإصدار:** v2.2 (نهائي — بعد القرارات المعتمدة وفحص الأعمدة الفعلية)
> **الأولوية القصوى:** الحفاظ على بيانات العملاء والمبيعات والمخزون الحالي وعدم كسر وظائف ALASIL POS.

---

##0. نطاق الوثيقة وممنوعات هذه المرحلة

**داخل النطاق (منفَّذ في هذه الوثيقة):** تصميم الجداول · SQL لكل Migration · العلاقات والفهارس والقيود · ترتيب الترحيل · قواعد تحديث المخزون · آلية النسخ الاحتياطي والاسترجاع · سيناريوهات الفشل والتراجع · خطة الاختبارات · مخاطر التوافق.

**ممنوع في هذه المرحلة (يُنفَّذ لاحقاً وبموافقة صريحة فقط):**
- تعديل `database.py` أو `main.py` أو أي ملف تشغيل.
- تنفيذ أي Migration أو إنشاء أي جدول فعلي.
- تعديل/حذف/تصفير أي بيانات (منتجات، مبيعات، عملاء، أرصدة).
- البدء بالمرحلة الثالثة (بناء المخازن/الجرد/… ككود فعلي).

---

##1. فحص الواقع (تم التحقق منه من الكود اليوم — لا افتراضات)

###1.1 الجداول القائمة وأعمدتها الفعلية (من `database.py`)

| الجدول | الأعمدة الحقيقية (مُتحقق) | ملاحظة |
|---|---|---|
| `users` | id, username(U), display_name, pin, role, permissions, phone, salary, active, hire_date, password, must_change_pw | الأعمدة من ADD COLUMN متتالية |
| `categories` | id, name_ar, name_fr, color, sort_order, emoji | |
| `products` | id, sku, barcode, name_ar, name_fr, category_id→categories, price, cost, **stock INTEGER DEFAULT 0 (قابل للـNULL)**, unit, emoji, active, image, wholesale_price, wholesale_min, price_locked, expiry_date, wholesale_unit | المرآة الحالية للمخزون |
| `sales` | id, invoice_no(U), created_at, user_id, subtotal, discount, tax, total, paid, change_due, payment_method, status, channel, customer_id | **حذف فيزيائي** (لا علماء soft-delete) |
| `sale_items` | id, sale_id→sales **ON DELETE CASCADE**, product_id (بلا FK), name, qty, price, total, cost | |
| `settings` | key(PK), value | |
| `holds` | id, created_at, user_id, payload | |
| `customers` | id, code(U), name, phone, national_id, address, city, credit_limit, debt, notes, created_at | **الديون = عمود `debt` هنا** |
| `customer_ledger` | id, customer_id→customers, created_at, kind, amount, note, sale_id | |
| `debt_reminders` | id, customer_id, amount, due_date, remind_date, enabled, opt_out, status, last_notify_date, last_sent_at, note, created_at | |
| `debt_reminder_log` | id, reminder_id, action, detail, created_at | |
| `suppliers` | id, name, phone, address, debt, notes | |
| `purchases` | id, invoice_no, supplier_id, created_at, total, paid, status | |
| `purchase_items` | id, purchase_id, product_id, name, qty, cost, total | |
| `expenses` | id, created_at, category, amount, note | |
| `cash_sessions` | id, opened_at, closed_at, user_id, open_amount, close_amount, status | |
| `cash_moves` | id, session_id, created_at, kind, amount, note | |
| `stock_moves` | id, created_at, product_id, kind, qty, note | سجل حركات المخزون القائم |
| `login_attempts` | id, created_at, pin, ok | |
| `specializations` | id, name_ar, name_fr, emoji, cover, color, notes | |
| `spec_images` | id, spec_id→specializations CASCADE, path, title, created_at | |
| `units` | id, name_ar(U), name_fr, decimal | |

> **تصحيح مهم عن التصميم السابق:** **لا يوجد جدول `debts`** — الديون موزعة على `customers.debt` + `customer_ledger` + `debt_reminders`. أي فهرس «ديون» يُستبدل بفهارس هذه الجداول الثلاثة.

###1.2 حقائق تقنية تؤثر مباشرة على التصميم

| # | الحقيقة (مُتحقق) | الأثر على التصميم |
|---|---|---|
| R1 | **0 فهرس** في القاعدة (`CREATE INDEX` غير موجود إطلاقاً) | `0009` يضيف أول فهارس — تحسين بلا تغيير سلوكي |
| R2 | **`PRAGMA foreign_keys = ON` مفعّل** في `get_conn()` (database.py L75) | الـFKs والـCASCADE **تعمل فعلياً** — جداولنا الجديدة ستعمل كما تُصمَّم |
| R3 | الاتصال per-call عبر `get_conn()` (WAL + busy_timeout=8000 + Row) | الترحيل يستخدم اتصاله الخاص + `BEGIN IMMEDIATE` (يطلب قفل الكتابة فوراً) |
| R4 | **`backup_db(dest)` و`integrity_ok(path)` موجودان** (Backup API + فحص + حذف النسخة التالفة) | **يُعاد استخدامهما حرفياً** — لا نكتب نسخاً احتياطياً بديلاً |
| R5 | الترحيل الحالي = `PRAGMA table_info` + `ALTER ADD COLUMN` ad-hoc (implicit commits) | نُبقيه كما هو (إضافي/idempotent) ونضيف محرّك `migrations.py` **بعده** |
| R6 | `products.stock INTEGER DEFAULT 0` **قابل للـNULL** | كل الفحوصات: `COALESCE(stock,0)` |
| R7 | `sales` يُحذف فيزيائياً (بدون `deleted_at`) | `sale_discount_lines` بـCASCADE + حذف صريح داخل الـTx (نفس نمط `delete_sale` L1557) |
| R8 | توجد **قاعدة تجريبية منفصلة** (DB_PATH + DEMO_DB_PATH) | المحرّك يستقبل مساراً ويُستدعى على كلتا القاعدتين |
| R9 | `init_db()` يُستدعى من main.py (L4341/L4418) قبل حلقة التطبيق | نقطة تشغيل الترحيل: **نهاية `init_db()`** (قبل فتح الواجهة) |

---

##2. القرارات المعتمدة (12 قراراً) وأثرها على التصميم

| # | القرار | الأثر |
|---|---|---|
| D1 | لا حذف/تغيير أي جدول أو عمود موجود | كل SQL إضافي فقط؛ لا `DROP`/`ALTER` على قائم |
| D2 | `products.stock` يبقى كما هو | لا لمسه — حتى في backfill (قراءة فقط) |
| D3 | إنشاء المخزن الرئيسي تلقائياً اسمه **`MAIN`** | `INSERT` idempotent في `0001` (كما دُمج — PR #39) ودفاعياً في `0010` |
| D4 | نقل أرصدة المنتجات القديمة إلى `warehouse_stock` | backfill في `0010` (**مؤجَّل — بعد تفعيل المزامنة §7.1**) بقراءة `COALESCE(stock,0)` فقط |
| D5 | `products.stock` = مرآة **MAIN فقط** | دالة موحدة `sync_main_stock(conn, product_id)` داخل كل Tx |
| D6 | البيع الحالي من MAIN فقط | دوال البيع الحالية **بلا تغيير استعلامات** — خطاف المرآة فقط |
| D7 | المخازن الأخرى لا تدخل البيع حتى تطوير اختيار المخزن | لا تعديل منطق POS في هذه المرحلة/التالية قبل اختيار المخزن |
| D8 | إجمالي المخزون في التقارير = `SUM(warehouse_stock)` **جميع المخازن** | استعلام تقارير جديد (لا يمسّ استعلام بيع) |
| D9 | `reconcile_stock` يقارن **MAIN فقط** مع `products.stock` | `products.stock ≡ warehouse_stock[MAIN]` كثابتة مركزية |
| D10 | `audit_log` بلا حذف تلقائي | لا دالة حذف · لا TTL · (الأرشفة اليدوية لاحقة بموافقة) |
| D11 | حذف الفاتورة يحذف `sale_discount_lines` بـCASCADE + قيد في `audit_log` | `ON DELETE CASCADE` (يعمل — راجع R2) + حذف صريح احتياطي داخل الـTx + سطر audit |
| D12 | لا تغيير استعلامات البيع قبل اختبار التوافق | Regression إلزامي (14 حزمة) قبل/بعد كل خطوة تنفيذ |

---

##3. الجداول الجديدة — التصميم النهائي

###3.0 جداول التحكم (يُنشئها المحرّك — خارج أي Migration)

```sql
CREATE TABLE IF NOT EXISTS schema_migrations (
  version     TEXT PRIMARY KEY,        -- '0000_preflight_data' … '0010_warehouse_backfill'
  applied_at  TEXT NOT NULL,
  checksum    TEXT NOT NULL,           -- sha256 لنص الترحيل المسجَّل
  duration_ms INTEGER NOT NULL DEFAULT 0
);
-- يُنشأ باتصال مستقل بوضع autocommit (isolation_level=None) — قبل أي ترحيل

CREATE TABLE IF NOT EXISTS migration_errors (
  id         INTEGER PRIMARY KEY,
  version    TEXT NOT NULL,
  failed_at  TEXT NOT NULL,
  error      TEXT NOT NULL,
  traceback  TEXT DEFAULT ''
);
-- يُنشأ خارج معاملات الترحيل، ويُكتب بعد ROLLBACK باتصال مستقل (شرط5.9)
```

###3.1 `warehouses` + `warehouse_stock` — المخازن

```sql
-- 0001_warehouses
CREATE TABLE IF NOT EXISTS warehouses (
  id         INTEGER PRIMARY KEY,
  code       TEXT UNIQUE NOT NULL,          -- 'MAIN' | 'WH-02' …
  name       TEXT NOT NULL,                 -- 'المخزن الرئيسي'
  is_default INTEGER NOT NULL DEFAULT 0,    -- 1 = MAIN
  active     INTEGER NOT NULL DEFAULT 1,
  address    TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

-- 0002_warehouse_stock (بنية فقط — النقل مؤجل إلى 0010)
CREATE TABLE IF NOT EXISTS warehouse_stock (
  id           INTEGER PRIMARY KEY,
  warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
  product_id   INTEGER NOT NULL REFERENCES products(id),
  qty          REAL NOT NULL DEFAULT 0 CHECK (qty >= 0),   -- منع السالب على مستوى القاعدة
  updated_at   TEXT NOT NULL,
  UNIQUE (warehouse_id, product_id)                        -- صف واحد لكل (مخزن، منتج)
);
CREATE INDEX IF NOT EXISTS idx_whstock_wh     ON warehouse_stock(warehouse_id);
CREATE INDEX IF NOT EXISTS idx_whstock_product ON warehouse_stock(product_id);
```

**الملحوظيات:**
- `qty REAL` مقابل `products.stock INTEGER` → المطابقة **عددية** (`5 = 5.0` ✓)؛ `reconcile` يقارن `ABS(a-b) < 1e-6`.
- `CHECK (qty >= 0)` موجود من الإنشاء — **شرطه مسبق**: بوابة `0000` تفحص الأرصدة القديمة قبل هذا الجدول (انظر §6.2).
- `UNIQUE(warehouse_id, product_id)` يمنع التكرار على مستوى القاعدة.

###3.2 `audit_log` — سجل التدقيق

```sql
-- 0003_audit_log
CREATE TABLE IF NOT EXISTS audit_log (
  id             INTEGER PRIMARY KEY,
  created_at     TEXT NOT NULL,
  user_id        INTEGER,                    -- بلا FK عمداً: يبقى بعد حذف المستخدم (شرط4.12)
  username       TEXT NOT NULL DEFAULT '',   -- اسم المستخدم وقت تنفيذ العملية (شرط4.11)
  action         TEXT NOT NULL,              -- login|logout|product.create|product.update|
                                             -- price.update|invoice.return|invoice.delete|
                                             -- sale|purchase|po.receive|debt.pay|
                                             -- stock.transfer|inventory.approve|stock.adjust|
                                             -- settings|backup|restore|user.delete|migration.error
  entity         TEXT DEFAULT '',
  entity_id      TEXT DEFAULT '',
  before_json    TEXT,                       -- JSON الحالة قبل (إن وُجدت)
  after_json     TEXT,                       -- JSON الحالة بعد
  correlation_id TEXT NOT NULL DEFAULT '',   -- مُولَّد لكل عملية؛ يجمع صفوفها (شرط4.10)
  device         TEXT DEFAULT '',
  ip             TEXT DEFAULT '',
  result         TEXT NOT NULL DEFAULT 'ok'  -- ok | denied | error
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_user    ON audit_log(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_action  ON audit_log(action, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_corr    ON audit_log(correlation_id);
CREATE INDEX IF NOT EXISTS idx_audit_entity  ON audit_log(entity, entity_id);
```

**قواعد:** لا `DELETE` من هذا الجدول إطلاقاً (لا دالة ولا صف) · لا FK إلى `users` (شرط4.12) · الكتابة **داخل نفس الـTx** للعملية (`audit(..., conn=conn)`) فيُلغى القيد إذا تراجع Tx · العمليات الحساسة كلها مسجَّلة · السجلات تُكتب حتى لو حُذف المستخدم لاحقاً (لأن `username` لقطة).

###3.3 `inventory_sessions` + `inventory_session_items` — الجرد

```sql
-- 0004_inventory
CREATE TABLE IF NOT EXISTS inventory_sessions (
  id               INTEGER PRIMARY KEY,
  session_no       TEXT UNIQUE NOT NULL,      -- CNT-YYYYMMDD-###
  scope            TEXT NOT NULL DEFAULT 'all',      -- all | category
  category_id      INTEGER REFERENCES categories(id),
  warehouse_id     INTEGER REFERENCES warehouses(id), -- NULL = MAIN
  status           TEXT NOT NULL DEFAULT 'draft',     -- draft | approved | cancelled
  note             TEXT DEFAULT '',
  created_at       TEXT NOT NULL,
  created_by       INTEGER,
  created_by_name  TEXT DEFAULT '',           -- لقطة اسم المستخدم
  approved_at      TEXT,
  approved_by      INTEGER,
  approved_by_name TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS inventory_session_items (
  id          INTEGER PRIMARY KEY,
  session_id  INTEGER NOT NULL REFERENCES inventory_sessions(id) ON DELETE CASCADE,
  product_id  INTEGER NOT NULL REFERENCES products(id),
  system_qty  REAL NOT NULL,                  -- الكمية النظامية وقت الجرد
  actual_qty  REAL NOT NULL,                  -- الكمية الفعلية المعدودة
  diff        REAL NOT NULL,                  -- actual - system
  UNIQUE (session_id, product_id)
);
CREATE INDEX IF NOT EXISTS idx_inv_items_session ON inventory_session_items(session_id);
```

**الاعتماد:** اعتماد الجرد داخل Tx واحدة: تطبيق `diff` على `warehouse_stock` (و`products.stock` إن كان MAIN) + `stock_moves` + `audit_log` · إلغاء = بلا تغيير.

###3.4 `stock_transfers` + `stock_transfer_items` — التحويلات

> **تصحيح الاسم عن التصميم السابق:** `stock_transfer_items` (كما اعتمد المستخدم) — وليس `stock_transfers_items`.

```sql
-- 0005_transfers
CREATE TABLE IF NOT EXISTS stock_transfers (
  id                 INTEGER PRIMARY KEY,
  transfer_no        TEXT UNIQUE NOT NULL,    -- TRF-YYYYMMDD-###
  from_warehouse_id  INTEGER NOT NULL REFERENCES warehouses(id),
  to_warehouse_id    INTEGER NOT NULL REFERENCES warehouses(id),
  status             TEXT NOT NULL DEFAULT 'draft',  -- draft | sent | cancelled
  note               TEXT DEFAULT '',
  created_at         TEXT NOT NULL,
  created_by         INTEGER,
  created_by_name    TEXT DEFAULT '',
  sent_at            TEXT,
  sent_by            INTEGER,
  sent_by_name       TEXT DEFAULT '',
  CHECK (from_warehouse_id <> to_warehouse_id)      -- شرط4.4: منع التحويل لنفس المخزن
);

CREATE TABLE IF NOT EXISTS stock_transfer_items (
  id           INTEGER PRIMARY KEY,
  transfer_id  INTEGER NOT NULL REFERENCES stock_transfers(id) ON DELETE CASCADE,
  product_id   INTEGER NOT NULL REFERENCES products(id),
  qty          REAL NOT NULL CHECK (qty > 0),
  UNIQUE (transfer_id, product_id)
);
CREATE INDEX IF NOT EXISTS idx_trf_status ON stock_transfers(status, created_at);
```

**ضوابط الاعتماد (شرط4.3/4.5/4.6):**
- الاعتماد مرة واحدة: `UPDATE stock_transfers SET status='sent', … WHERE id=? AND status='draft'` → `rowcount=0` ⇒ رفض (سند مُعتمد مسبقاً).
- **لا تعديل بعد الاعتماد:** كل `UPDATE`/`DELETE` على السند والبنود يشترط `status='draft'` · بعد `sent` = جمّد (قراءة فقط).
- **كل التحويل في Tx واحدة** (`BEGIN IMMEDIATE`): خصم المصدر + إضافة الوجهة + مرآة `products.stock` (إن لُمس MAIN) + `stock_moves` + `audit_log` — وإلا `ROLLBACK` كاملاً.
- منع السالب: فحص `qty` قبل الخصم + `CHECK` في الجدول.

###3.5 `purchase_orders` + البنود + الاستلام

```sql
-- 0006_purchase_orders
CREATE TABLE IF NOT EXISTS purchase_orders (
  id            INTEGER PRIMARY KEY,
  po_no         TEXT UNIQUE NOT NULL,         -- PO-YYYYMMDD-###
  supplier_id   INTEGER REFERENCES suppliers(id),
  status        TEXT NOT NULL DEFAULT 'draft', -- draft|ordered|partial|received|cancelled
  expected_date TEXT,
  total         REAL NOT NULL DEFAULT 0,
  note          TEXT DEFAULT '',
  created_at    TEXT NOT NULL,
  created_by    INTEGER,
  ordered_at    TEXT,
  closed_at     TEXT
);

CREATE TABLE IF NOT EXISTS purchase_order_items (
  id            INTEGER PRIMARY KEY,
  po_id         INTEGER NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
  product_id    INTEGER REFERENCES products(id),   -- NULL = منتج جديد يُنشأ عند الاستلام
  name          TEXT NOT NULL,
  qty_ordered   REAL NOT NULL CHECK (qty_ordered > 0),
  qty_received  REAL NOT NULL DEFAULT 0 CHECK (qty_received >= 0),
  cost          REAL NOT NULL DEFAULT 0,
  CHECK (qty_received <= qty_ordered)              -- شرط4.9: لا تجاوز الكمية المطلوبة
);

CREATE TABLE IF NOT EXISTS purchase_receipts (
  id           INTEGER PRIMARY KEY,
  receipt_no   TEXT UNIQUE NOT NULL,           -- RCPT-YYYYMMDD-###
  po_id        INTEGER REFERENCES purchase_orders(id),   -- NULL = استلام بدون طلب
  invoice_no   TEXT,                           -- ربط اختياري بـ purchases.invoice_no
  warehouse_id INTEGER REFERENCES warehouses(id),        -- NULL = MAIN
  received_at  TEXT NOT NULL,
  received_by  INTEGER,
  received_by_name TEXT DEFAULT '',
  note         TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS purchase_receipt_items (
  id          INTEGER PRIMARY KEY,
  receipt_id  INTEGER NOT NULL REFERENCES purchase_receipts(id) ON DELETE CASCADE,
  po_item_id  INTEGER REFERENCES purchase_order_items(id),  -- NULL = بدون PO
  product_id  INTEGER REFERENCES products(id),
  name        TEXT NOT NULL,
  qty         REAL NOT NULL CHECK (qty > 0),
  cost        REAL NOT NULL DEFAULT 0,
  UNIQUE (receipt_id, po_item_id)              -- شرط4.7: منع تكرار استلام نفس البند في السند
);
CREATE INDEX IF NOT EXISTS idx_po_supplier ON purchase_orders(supplier_id, status);
CREATE INDEX IF NOT EXISTS idx_po_items    ON purchase_order_items(po_id);
```

**الاستلام الجزئي (شرط4.8):**
1. استلام جزئي: `po_item.qty_received += qty` · حالة PO → `partial` (وفيها بنود ≠0) · عند اكتمال كل البنود → `received`.
2. منع التكرار: `UNIQUE(receipt_id, po_item_id)` + فحص تراكمي داخل الـTx: `qty_received + qty ≤ qty_ordered` (+ `CHECK` كخط دفاع أخير).
3. **`purchases`/`purchase_items` القائمة لا تُمسّ** — سند الاستلام الجديد يربط بها عبر `invoice_no` اختيارياً (D1/D12). استلام بدون PO مسموح (سند مستقل) لكن بلا حدود تراكمية.

###3.6 الولاء + الكوبونات + التصنيفات + العروض

```sql
-- 0007_loyalty_promotions
CREATE TABLE IF NOT EXISTS loyalty_points (
  id          INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  sale_id     INTEGER REFERENCES sales(id),
  delta       REAL NOT NULL,                   -- +كسب / -استبدال
  kind        TEXT NOT NULL CHECK (kind IN ('earn','redeem','adjust')),
  created_at  TEXT NOT NULL,
  note        TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_points_customer ON loyalty_points(customer_id, created_at);

CREATE TABLE IF NOT EXISTS coupons (
  id          INTEGER PRIMARY KEY,
  code        TEXT UNIQUE NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('percent','fixed')),
  value       REAL NOT NULL CHECK (value > 0),
  min_total   REAL NOT NULL DEFAULT 0,
  starts_at   TEXT,
  ends_at     TEXT,
  max_uses    INTEGER NOT NULL DEFAULT 0,      -- 0 = بلا حد
  used_count  INTEGER NOT NULL DEFAULT 0,
  customer_id INTEGER REFERENCES customers(id), -- NULL = عام
  active      INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL,
  created_by  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_coupons_active ON coupons(active, ends_at);

CREATE TABLE IF NOT EXISTS customer_tiers (
  id               INTEGER PRIMARY KEY,
  name             TEXT UNIQUE NOT NULL,
  min_spent        REAL NOT NULL,
  discount_percent REAL NOT NULL DEFAULT 0 CHECK (discount_percent BETWEEN 0 AND 100)
);

CREATE TABLE IF NOT EXISTS promotions (
  id           INTEGER PRIMARY KEY,
  name         TEXT NOT NULL,
  kind         TEXT NOT NULL CHECK (kind IN ('percent','fixed','bxgx','qty_break','category_percent')),
  value        REAL NOT NULL DEFAULT 0,
  buy_qty      REAL,
  get_qty      REAL,
  min_qty      REAL,
  tier_json    TEXT,                           -- [{"min":5,"unit_price":90}, …]
  category_id  INTEGER REFERENCES categories(id),
  scope        TEXT NOT NULL DEFAULT 'retail' CHECK (scope IN ('retail','wholesale','both')),
  customer_id  INTEGER REFERENCES customers(id),
  starts_at    TEXT,
  ends_at      TEXT,
  active       INTEGER NOT NULL DEFAULT 1,
  created_at   TEXT NOT NULL,
  created_by   INTEGER
);

CREATE TABLE IF NOT EXISTS sale_discount_lines (     -- D11: CASCADE عند حذف الفاتورة
  id            INTEGER PRIMARY KEY,
  sale_id       INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
  promotion_id  INTEGER,
  label         TEXT NOT NULL,
  amount        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_disc_sale ON sale_discount_lines(sale_id);
```

**حذف الفاتورة (D11):** `ON DELETE CASCADE` يعمل فعلياً (R2) · إضافة حذف صريح `DELETE FROM sale_discount_lines WHERE sale_id=?` داخل نفس الـTx (نمط `delete_sale` الحالي L1557 — حزام وحزام) · سطر `audit_log` بـ`action='invoice.delete'` و`correlation_id` موحّد.

###3.7 الفروع + المزامنة + الأجهزة + الدفعات

```sql
-- 0008_branches_sync_devices
CREATE TABLE IF NOT EXISTS branches (
  id         INTEGER PRIMARY KEY,
  code       TEXT UNIQUE NOT NULL,
  name       TEXT NOT NULL,
  is_local   INTEGER NOT NULL DEFAULT 1,
  active     INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_log (
  id            INTEGER PRIMARY KEY,
  created_at    TEXT NOT NULL,
  branch_id     INTEGER,                       -- بلا FK عمداً (لا حظر حذف/تعديل)
  entity        TEXT NOT NULL,
  entity_id     TEXT NOT NULL,
  op            TEXT NOT NULL,
  payload_hash  TEXT DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'ok',    -- ok | conflict | error
  error         TEXT DEFAULT '',
  retries       INTEGER NOT NULL DEFAULT 0,
  applied_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_sync_status ON sync_log(status, created_at);

CREATE TABLE IF NOT EXISTS devices (
  id           INTEGER PRIMARY KEY,
  device_id    TEXT UNIQUE NOT NULL,
  name         TEXT DEFAULT '',
  token_hash   TEXT NOT NULL,                  -- لا تخزين رمز صريح (أمان)
  last_seen_at TEXT,
  revoked      INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_batches (
  id           INTEGER PRIMARY KEY,
  product_id   INTEGER NOT NULL REFERENCES products(id),
  batch_no     TEXT DEFAULT '',
  qty          REAL NOT NULL DEFAULT 0 CHECK (qty >= 0),
  produced_at  TEXT,
  expires_at   TEXT,
  warehouse_id INTEGER REFERENCES warehouses(id),
  created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_batches_expiry ON product_batches(expires_at);
CREATE INDEX IF NOT EXISTS idx_batches_product ON product_batches(product_id);
```

---

##4. الفهارس على الجداول القائمة (أسماء أعمدة مُتحقق منها — §1.1)

```sql
-- 0009_indexes_legacy  (كلها IF NOT EXISTS — آمنة على أي نسخة)
-- منتجات / فئات
CREATE INDEX IF NOT EXISTS idx_products_barcode  ON products(barcode);
CREATE INDEX IF NOT EXISTS idx_products_sku      ON products(sku);
CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_id);
-- مبيعات
CREATE INDEX IF NOT EXISTS idx_sales_created    ON sales(created_at);
CREATE INDEX IF NOT EXISTS idx_sales_customer   ON sales(customer_id);
CREATE INDEX IF NOT EXISTS idx_sales_user       ON sales(user_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_sale    ON sale_items(sale_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_product ON sale_items(product_id);
-- حركات مخزون/مشتريات
CREATE INDEX IF NOT EXISTS idx_stock_moves_product    ON stock_moves(product_id, created_at);
CREATE INDEX IF NOT EXISTS idx_stock_moves_created    ON stock_moves(created_at);
CREATE INDEX IF NOT EXISTS idx_purchases_supplier     ON purchases(supplier_id, created_at);
CREATE INDEX IF NOT EXISTS idx_purchase_items_purchase ON purchase_items(purchase_id);
CREATE INDEX IF NOT EXISTS idx_purchase_items_product  ON purchase_items(product_id);
-- عملاء/ديون
CREATE INDEX IF NOT EXISTS idx_customer_ledger_customer ON customer_ledger(customer_id, created_at);
CREATE INDEX IF NOT EXISTS idx_customers_phone          ON customers(phone);
CREATE INDEX IF NOT EXISTS idx_debt_reminders_customer  ON debt_reminders(customer_id);
CREATE INDEX IF NOT EXISTS idx_debt_reminder_log_rem    ON debt_reminder_log(reminder_id);
-- مصاريف/صندوق/جلسات
CREATE INDEX IF NOT EXISTS idx_expenses_created     ON expenses(created_at);
CREATE INDEX IF NOT EXISTS idx_cash_moves_session   ON cash_moves(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_cash_sessions_status ON cash_sessions(status);
-- عامة
CREATE INDEX IF NOT EXISTS idx_holds_created            ON holds(created_at);
CREATE INDEX IF NOT EXISTS idx_login_attempts_created   ON login_attempts(created_at);
```

**ملاحظات:**
- `invoice_no` في `sales`/`code` في `customers`/`name_ar` في `units` أعمدة **UNIQUE** → فهرسها تلقائي من SQLite — لا نكررها.
- `sales.customer_id` موجود بعد `ALTER` في `ensure_schema` (يسبق الترحيل دائماً — انظر ترتيب الإقلاع §6.1).
- بحث `LIKE '%…%'` لا يستخدم فهرس (B-tree) — هذه الفهارس للنطاق/ال PREFIX والـjoins والتقارير.

**الترتيب الزمني للإقلاع (مهم):**
```
main.py → db.init_db()
            ├─ _migrate_legacy_db()      (نقل ملفات — كما هو)
            ├─ executescript الجداول القائمة + ALTERs ad-hoc (كما هو)
            ├─ ensure_erp / باقي التهيئة (كما هو)
            └─ [المرحلة3] run_migrations(DB_PATH)  ← المحرّك الجديد — هنا فقط
          → فتح الواجهة → حلقة التطبيق
```

---

##5. العلاقات والمفاتيح الأجنبية

###5.1 مخطط العلاقات (الجديدة **عريضة** · القائمة رفيعة)

```
categories ─┬< products >── warehouse_stock >── warehouses
            ├< promotions
            └< inventory_sessions (scope=category)

products  ─┬< warehouse_stock          products ─< stock_transfer_items
           ├< inventory_session_items  products ─< purchase_receipt_items
           ├< product_batches          products ─< purchase_order_items (product_id NULL مسموح)
           └< sale_items (بلا FK عمداً — تاريخ مبيعات منتجات محذوفة)

sales ─< sale_items (CASCADE · موجود)      sales ─< sale_discount_lines (CASCADE)
sales ─< loyalty_points (sale_id)          sales ─< customer_ledger (sale_id)

customers ─┬< customer_ledger            customers ─< debt_reminders
           ├< loyalty_points             customers ─< coupons (NULL=عام)
           └< promotions (customer_id)

suppliers ─< purchases (قائم) ─< purchase_items (قائم)
purchase_orders ─< purchase_order_items (CASCADE)
purchase_orders ─< purchase_receipts ─< purchase_receipt_items (CASCADE)
purchase_receipt_items.po_item_id ─> purchase_order_items   ← منع التكرار (UNIQUE)

stock_transfers ─< stock_transfer_items (CASCADE)
   from_warehouse_id / to_warehouse_id ─> warehouses  (≠ بعضهما — CHECK)

inventory_sessions ─< inventory_session_items (CASCADE)

audit_log: بلا FK إطلاقاً (user_id مرجعي فقط + username لقطة)
sync_log:  بلا FK (branch_id مرجعي)
devices / branches: مستقلة
```

###5.2 جدول FK الكامل (الجديدة فقط) — **السلوك الفعلي المنفَّذ**

> **قرار معتمد (خيار B —2026-11-28 — يُغلق F1):** كل الأعمدة المكتوبة `REFERENCES …` **بلا `ON DELETE`** في SQL §3/§6.2 تعني **`NO ACTION`**: **حذف السجل المرجع ممنوع ما دامت توجد سجلات مرتبطة به** (لا تفريغ تلقائي). هذا الجدول يوثّق **السلوك الفعلي المطابق لـSQL** — لا وعوداً غير منفَّذة. (سابقاً وعد القسم بـتفريغ تلقائي لـ12 عموداً دون مقابل في SQL — صحُّحت الوثيقة فقط، **بلا تغيير أي SQL**.)

| الجدول | العمود | → الجدول | ON DELETE | ملاحظة |
|---|---|---|---|---|
| warehouse_stock | warehouse_id | warehouses | NO ACTION (الافتراضي — يمنع الحذف) | حذف مخزن برصيد = ممنوع |
| warehouse_stock | product_id | products | NO ACTION (يمنع الحذف) | حذف منتج له رصيد = ممنوع |
| inventory_sessions | category_id | categories | NO ACTION (يمنع الحذف) | حذف الفئة ممنوع ما دامت لها جلسات جرد |
| inventory_sessions | warehouse_id | warehouses | NO ACTION (يمنع الحذف) | حذف المخزن ممنوع ما دامت له جلسات |
| inventory_session_items | session_id | inventory_sessions | **CASCADE** | |
| inventory_session_items | product_id | products | NO ACTION (يمنع الحذف) | |
| stock_transfers | from/to_warehouse_id | warehouses | NO ACTION (يمنع الحذف) | + CHECK ≠ |
| stock_transfer_items | transfer_id | stock_transfers | **CASCADE** | |
| stock_transfer_items | product_id | products | NO ACTION (يمنع الحذف) | |
| purchase_orders | supplier_id | suppliers | NO ACTION (يمنع الحذف) | حذف المورّد ممنوع ما دامت له طلبات شراء |
| purchase_order_items | po_id | purchase_orders | **CASCADE** | |
| purchase_order_items | product_id | products | NO ACTION (يمنع الحذف) | `NULL` مسموح عند الإدراج (منتج جديد) — الحذف بعده ممنوع |
| purchase_receipts | po_id | purchase_orders | NO ACTION (يمنع الحذف) | حذف الطلب ممنوع ما دامت له أوراق استلام |
| purchase_receipts | warehouse_id | warehouses | NO ACTION (يمنع الحذف) | |
| purchase_receipt_items | receipt_id | purchase_receipts | **CASCADE** | |
| purchase_receipt_items | po_item_id | purchase_order_items | NO ACTION (يمنع الحذف) | + UNIQUE(receipt_id, po_item_id) |
| loyalty_points | customer_id | customers | NO ACTION (يمنع الحذف) | |
| loyalty_points | sale_id | sales | NO ACTION (يمنع الحذف) | **ملاحظة مستقبلية:** حذف فاتورة لها نقاط ولاء = محظور — يُعالَج حين تشغيل الولاء بحذف صريح لنقاطها داخل نفس الـTx (نمط D11) |
| coupons | customer_id | customers | NO ACTION (يمنع الحذف) | حذف العميل ممنوع ما دامت له كوبونات |
| promotions | category_id / customer_id | categories / customers | NO ACTION (يمنع الحذف) | حذف الفئة/العميل ممنوع ما دامت له عروض |
| **sale_discount_lines** | **sale_id** | **sales** | **CASCADE (D11)** | + حذف صريح احتياطي |
| product_batches | product_id | products | NO ACTION (يمنع الحذف) | |
| product_batches | warehouse_id | warehouses | NO ACTION (يمنع الحذف) | |

**لماذا `NO ACTION` (منع الحذف) كثير؟** حذف منتج/مخزن له رصيد = منع على مستوى القاعدة (شرط «سلامة البيانات») — والحذف القائم للمنتجات في البرنامج يبقى كما هو لأنه يُنفَّذ على بيانات بلا رصيد في `warehouse_stock` (أو يُرفض صراحة — سلوك أأمن، ويُوثَّق في اختبارات التوافق).

**F2 — الفرق بين `NO ACTION` و`RESTRICT` في SQLite (توثيق — القيود لم تتغيّر):** كلاهما **يمنع الحذف** عند وجود سجلات مرتبطة، والنتيجة العملية واحدة في استخدامنا. الفرق الدقيق: `RESTRICT` يرفض فوراً ودون تأجيل حتى لو كان قيد الـFK مؤجَّلاً (`DEFERRABLE`)، بينما `NO ACTION` (الافتراضي عند كتابة `REFERENCES` بلا `ON DELETE`) يُفحص عند نهاية العبارة. نحتفظ بالـDDL كما هو (`NO ACTION`) ليطابق نمط الجداول القائمة — **لا تغيير في أي قيد**.

---

##6. نظام Migration

###6.1 المحرّك `migrations.py` — تدفّق التنفيذ (تصميم — لا يُنفَّذ هذه المرحلة)

```
run_migrations(db_path):
 1. اتصال مستقل `sqlite3.connect(db_path)` مع:
      isolation_level=None   ← تحكم يدوي كامل بالمعاملات
      PRAGMA foreign_keys=ON  (مطابق لـget_conn — R2)
      PRAGMA busy_timeout=8000
 2. [autocommit] CREATE TABLE IF NOT EXISTS schema_migrations / migration_errors
      ← يُنشأان خارج أي معاملة (شرط5.1/5.2)
 3. قراءة الترحيلات المطبَّقة (version → checksum)
 4. إذا وُجد ترحيل معلّق:
      a. نسخة احتياطية: backup_db(backups/pre_migration_<ts>_<from>.db)
         (Backup API + integrity_check — راجع §6.4) ← فشلها = إيقاف
      b. لكل ترحيل معلّق بالترتيب:
         i.   checksum = sha256(نص الترحيل) — اختلاف عن المسجَّل = رفض صريح (شرط5.7)
         ii.  BEGIN IMMEDIATE                ← قفل الكتابة فوراً (شرط5.5)
         iii. تنفيذ جمل الترحيل واحدة واحدة عبر execute()
              ⚠ executescript يُصدر COMMIT ضمنياً — ممنوع داخل المعاملة
         iv.  INSERT INTO schema_migrations …  ← داخل نفس المعاملة (شرط5.6/5.8)
         v.   COMMIT
         vi.  الفشل/استثناء/بوابة بيانات:
              → ROLLBACK فوراً
              → اتصال مستقل جديد → INSERT INTO migration_errors (شرط5.9)
              → إيقاف فوري (raise) — لا يُطبَّق أي ترحيل لاحق (شرط5.10)
 5. إرجاع تقرير: [مطبَّق، مُتخطّى، معلّق]
```

**نقاط تنفيذ حرجة (أخطاء شائعة تُجنَّب تصميمياً):**
| # | الفخ | الحل في التصميم |
|---|---|---|
| G1 | `executescript()` يُصدر `COMMIT` ضمنياً قبل السكربت | جمل مفردة `execute()` داخل `BEGIN IMMEDIATE` |
| G2 | `executescript()` داخل معاملة معلّقة | ممنوع — مُوثَّق أعلاه |
| G3 | تسجيل الخطأ داخل المعاملة الفاشلة (يضيع معها) | `migration_errors` باتصال **مستقل بعد** ROLLBACK |
| G4 | WAL + نسخ بـ`shutil.copy` | **`backup_db()`** = Backup API (آمن مع WAL — R4) |
| G5 | تشغيل الترحيل مع تطبيق مفتوح | نقطة الإقلاع: نهاية `init_db()` **قبل** فتح الواجهة (R9) |
| G6 | ترحيل غير مكتمل يُعاد تطبيقه | `schema_migrations` تُسجَّل داخل الـTx نفسه → إما تطَّ كاملاً أو لا شيء |

###6.2 ترتيب الترحيلات وSQL الكامل

> الترتيب منطقي وملزم: **البوابة قبل إنشاء `warehouse_stock`** (شرط5.10/الخاصية المطلوبة: فحص `products.stock` قبل إنشاء `warehouse_stock` مع CHECK)، والبنية قبل البيانات، والـbackfill آخراً.

#### `0000_preflight_data` — بوابة توافق البيانات القديمة (قبل أي إنشاء)

```python
# تصميم منطقي (Python + SQL) — checksum يُحسب على نص هذا التعريف
# الشرط: لا ينشئ جدولاً ولا يعدّل أي بيانات — يفحص فقط ويقرر:
count = SELECT COUNT(*) FROM products WHERE COALESCE(stock, 0) < 0
if count > 0:
    offenders = SELECT id, name_ar, stock FROM products WHERE COALESCE(stock,0) < 0 LIMIT 50
    raise MigrationGateError(
      "بيانات قديمة غير متوافقة: {count} منتج برصيد سالب — "
      "أصلحها من شاشة المنتجات أولاً (لن تُعدَّل أو تُصفَّر تلقائياً — شرط5.11). "
      f"عيّنة: {offenders}")
# ناجح = يُسجَّل في schema_migrations كأي ترحيل (لا يُعاد فحصه)
```
- **جديد وقديم معاً:** قاعدة جديدة = `products` فارغة → الفحص يمرّ تلقائياً.
- لا نُنشئ `warehouse_stock` إلا بعد البوابة: `0001_warehouses` (بنية) ثم `0002_warehouse_stock`.

#### `0001_warehouses` — جدول المخازن + صف MAIN (معتمد ومُنفَّذ — لا يتغيّر)

```sql
CREATE TABLE IF NOT EXISTS warehouses (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  is_default INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  address TEXT DEFAULT '',
  created_at TEXT NOT NULL
);
INSERT OR IGNORE INTO warehouses (code, name, is_default, active, address, created_at)
VALUES ('MAIN', 'المخزن الرئيسي', 1, 1, '', datetime('now', 'localtime'));
```

- **مُسجَّل فعلياً بـchecksum ثابت (PR #39) — لا يُعدَّل ولا يُعاد ترقيمه** (قرار2026-11-28).
- `warehouse_stock` أُخرج من هذا الترحيل إلى `0002_warehouse_stock` الجديد أدناه.

#### `0002_warehouse_stock` — بنية الأرصدة فقط (بلا نقل بيانات)

```sql
CREATE TABLE IF NOT EXISTS warehouse_stock (
  id INTEGER PRIMARY KEY,
  warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
  product_id INTEGER NOT NULL REFERENCES products(id),
  qty REAL NOT NULL DEFAULT 0 CHECK (qty >= 0),
  updated_at TEXT NOT NULL,
  UNIQUE (warehouse_id, product_id)
);
CREATE INDEX IF NOT EXISTS idx_whstock_wh ON warehouse_stock(warehouse_id);
CREATE INDEX IF NOT EXISTS idx_whstock_product ON warehouse_stock(product_id);
```

- **النطاق المعتمد (2026-11-28): الجدول + الفهرسان فقط** — **لا نقل أرصدة إطلاقاً** في هذا الترحيل.
- FK بدون `ON DELETE` = **NO ACTION** (§5.2 — حذف منتج/مخزن له رصيد ممنوع) · `CHECK (qty >= 0)` (خط دفاع أخير) · `UNIQUE (warehouse_id, product_id)` (صف واحد لكل مخزن/منتج).
- `qty REAL` مقابل `products.stock INTEGER` → **مطابقة عددية** بهامش `1e-6` (§12.4 · §10).
- الفهارسان **فقط**: `idx_whstock_wh` + `idx_whstock_product` (لا غير — قرار صريح).
- **التحقق البنائي قبل الاعتماد (مُنفَّذ فعلياً — `_fn_0002`):** قبل تنفيذ أي جملة يفحص الترحيل بنية جدول `warehouse_stock` القائم بقراءة `PRAGMA` فقط (قراءة بلا أي كتابة): الأعمدة الخمسة — الاسم والنوع و`NOT NULL` والافتراضي والمفتاح الأساسي · تفرّد يغطي `UNIQUE (warehouse_id, product_id)` بالضبط · علاقات `products`/`warehouses` بسلوك `NO ACTION` · وجود نص `CHECK (qty >= 0)`.
- **الجدول غائب** → يُنشأ بالـDDL المعتمد أعلاه (الجمل الثلاث كما هي).
- **موجود وبنيته مطابقة** → يستمر الترحيل؛ تنفيذ `IF NOT EXISTS` بلا أثر على الجدول، وإن كان **أحد الفهارسين المطلوبين ناقصاً يُنشأ الفهرس الناقص**.
- **موجود وبنيته غير مطابقة** → يُرفع `MigrationGateError` برسالة تسرد الاختلافات، فيُنفّذ المحرك **`ROLLBACK` ولا يُسجَّل الترحيل في `schema_migrations`** — والجدول القائم وصفوفه تبقى كما هي (بلا `DROP` ولا إعادة إنشاء) — **وتُسجَّل تفاصيل الخطأ في `migration_errors`** باتصال مستقل بعد الرجوع (§3.0 · شرط5.9).
- **نقل الأرصدة (backfill) مؤجَّل إلى `0010_warehouse_backfill`** — آخر مرحلة، **بعد تفعيل مزامنة المخزون `sync_main_stock` (§7.1)** (قرار الخيار ج2).

#### `0003_audit_log` (معتمد ومُنفَّذ)

```sql
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,
  user_id INTEGER,
  username TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,
  entity TEXT DEFAULT '',
  entity_id TEXT DEFAULT '',
  before_json TEXT,
  after_json TEXT,
  correlation_id TEXT NOT NULL DEFAULT '',
  device TEXT DEFAULT '',
  ip TEXT DEFAULT '',
  result TEXT NOT NULL DEFAULT 'ok'
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_log(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log(action, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_corr ON audit_log(correlation_id);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity, entity_id);
```

#### `0004_inventory` · `0005_transfers` · `0006_purchase_orders` · `0007_loyalty_promotions` · `0008_branches_sync_devices` — (منفَّذ: `0004`–`0008`)

الـSQL الكامل مطابق حرفياً للفقرات §3.3 · §3.4 · §3.5 · §3.6 · §3.7 أعلاه (كلها `IF NOT EXISTS` داخل معاملة مستقلة).

#### `0009_indexes_legacy` — (منفَّذ ✓)

الفهرس الكامل مطابق للفقرة §4. **التحقق قبل الإضافة:** 20 نمط استعلام مُثبت في كود النظام + فهرسان وقائيان (`idx_sales_customer`/`idx_sales_user`) — رُصدت عند التنفيذ. على قاعدة جديدة بلا جداول `init_db` يتخطّى0009 بلا خطأ (الفهارس تُنشأ عند تشغيله على قاعدة فيها الجداول).

#### `0010_warehouse_backfill` — نقل الأرصدة إلى MAIN (آخر مرحلة · **منفَّذ ✓ · مؤجَّل تشغيلياً**)

> **حالة التنفيذ:** الكود والبوابة والتحقق مُنفَّذة ومُختبرة — لكن النقل **لا يعمل اليوم**: `_sync_ready()` ترفض (`warehouses.py`/`sync_main_stock` وخطافات §7.2 غائبة) → `MigrationDeferredError` → المحرك يُؤجِّل بلا تسجيل ولا خطأ (`report["deferred"]`) ويُعيد المحاولة لاحقاً. آليات النقل (تغطية/هامش `1e-6`/NULL/عشرية/ROLLBACK بلا جزئية) مُختبرة باستدعاء مباشر في `_migration_0010_test.py`.

```sql
-- داخل BEGIN IMMEDIATE (نفس الترتيب: أنشئ MAIN إن غاب → انسخ → تحقق → COMMIT)
INSERT OR IGNORE INTO warehouses (code, name, is_default, active, address, created_at)
VALUES ('MAIN', 'المخزن الرئيسي', 1, 1, '', :now);

INSERT INTO warehouse_stock (warehouse_id, product_id, qty, updated_at)
SELECT w.id, p.id, COALESCE(p.stock, 0), :now
FROM products p
CROSS JOIN (SELECT id FROM warehouses WHERE code='MAIN') w
WHERE NOT EXISTS (
  SELECT 1 FROM warehouse_stock s
  WHERE s.warehouse_id = w.id AND s.product_id = p.id
);
-- (يشمل المنتجات برصيد 0 لضمان صفرية التطابق)

-- تحقق إلزامي قبل COMMIT — منتجًا بمنتج بهامش 1e-6 (قرار2026-11-28):
--   mismatch = SELECT COUNT(*) FROM products p
--     WHERE NOT EXISTS (
--       SELECT 1 FROM warehouse_stock s
--       WHERE s.warehouse_id = (SELECT id FROM warehouses WHERE code='MAIN')
--         AND s.product_id = p.id
--         AND ABS(s.qty - COALESCE(p.stock, 0)) < 1e-6)
--   يجب mismatch = 0  ⇒ يغطي اكتمال التغطية + التطابق + صفرية NULL/0،
--   ويستلزم رياضيًا SUM(COALESCE(stock,0)) == SUM(qty@MAIN).
--   أي فشل ≠ 0 ⇒ رفع استثناء ⇒ ROLLBACK كامل (لا جزئية)
```

**ضمانات وشروط التنفيذ (قرارات2026-11-28):**
- **مؤجَّل إلى آخر مرحلة** — لا يُنفَّذ إلا بعد تجهيز منطق المزامنة في التطبيق.
- **شرط سابق إلزامي:** تفعيل `sync_main_stock` (§7.1) وخطافات المرآة (§7.2) **يسبق** هذا النقل — وإلا انحراف فوري بين `products.stock` و`warehouse_stock[MAIN]` بلا مصلِّح (`reconcile_stock` §7.4 كاشف لا مصلِح).
- `products.stock` **قراءة فقط** — لا `UPDATE`/`INSERT` على `products` إطلاقاً (شرط5.11).
- **`INSERT` عادي مع `WHERE NOT EXISTS`** — ممنوع `INSERT OR IGNORE` على صفوف الأرصدة (لا إخفاء لانتهاكات `CHECK`/`UNIQUE` — الفشل صريح ⇒ تراجع) · `INSERT OR IGNORE` يبقى مسموحًا فقط لصف `MAIN` الدفاعي أعلاه.
- idempotent بثلاث طبقات: قفز `skipped` من المحرك + `NOT EXISTS` + `UNIQUE(warehouse_id, product_id)`.
- التطابق **منتَجًا بمنتج بهامش `1e-6`** داخل نفس المعاملة قبل `COMMIT` (أقوى من فحص SUM وحده).

###6.3 ملخص الترتيب

| الترتيب | الإصدار | النوع | لماذا هنا |
|---|---|---|---|
| — | محرك: `schema_migrations` + `migration_errors` | تحكم | قبل أي ترحيل، خارج معاملات |
| **1** | `0000_preflight_data` | بوابة بيانات | **فحص `products.stock` قبل إنشاء `warehouse_stock` (مع CHECK)** |
| 2 | `0001_warehouses` | بنية | `warehouses` + صف `MAIN` — **معتمد ومُسجَّل، بلا تغيير** |
| **3** | `0002_warehouse_stock` | بنية | `warehouse_stock` + الفهرسان — **بلا نقل بيانات** |
| 4 | `0003_audit_log` | بنية | التدقيق جاهز قبل أي جدول عمليات |
| 5–9 | `0004…0008` | بنية | جداول المرحلة2+ (لا تغيير قائم) |
| 10 | `0009_indexes_legacy` | أداء | فهارس الجداول القائمة (بأسماء مُتحقق منها) |
| **11** | `0010_warehouse_backfill` | **بيانات** | **آخر مرحلة — مؤجَّل: بعد تفعيل `sync_main_stock` (§7.1) فقط** |

###6.4 النسخ الاحتياطي والاسترجاع

**قبل أول ترحيل معلّق في كل تشغيل:**
```python
from database import backup_db          # موجود أصلاً — R4
dest = f"backups/pre_migration_{timestamp}_{from_version or 'empty'}.db"
backup_db(dest)     # ← SQLite Backup API (آمن مع WAL) + integrity_check
                    #   + حذف النسخة التالفة تلقائياً + raise عند الفشل
```
- **فشل النسخة (تالفة/غير متسقة) = إيقاف الترحيل قبل لمس أي شيء.**
- لا حذف تلقائي للنسخ (سياسة عدم الحذف — تُنظَّف يدوياً عند الحاجة).

**الاسترجاع الرسمي (تراجع):**
1. أوقف البرنامج كاملاً.
2. احذف/أعد تسمية `alasil.db` التالف/المرغوب تراجعه (+ ملفات `-wal` و`-shm` إن وُجدت).
3. انسخ نسخة الاحتياطية إلى `alasil.db`.
4. أعد التشغيل → المحرّك يعيد تقييد المعلَّق (النسخة القديمة بلا `schema_migrations` = كل شيء يُعاد تقييده؛ النسخة الجديدة = لا شيء).

**الاختبار:** بعد كل نسخة احتياطية في الاختبارات: `PRAGMA integrity_check == 'ok'` على ملف النسخة + فتحه وقراءة صف واحد من `sales`.

###6.5 سيناريوهات الفشل والتراجع

| # | السيناريو | السلوك المتوقع (مُتحقَّق في الاختبارات) |
|---|---|---|
| M1 | **قاعدة جديدة** | كل الترحيلات تُطبَّق تباعاً · `schema_migrations` =11 صفاً (0000–0010) · `products` فارغة → backfill ينسخ صفرياً · MAIN موجود |
| M2 | **قاعدة قديمة ببيانات فعلية** | بوابة0000 تمرّ → نسخ احتياطي → بنية → فهارس → نسخ الأرصدة → `SUM(products) == SUM(MAIN)` · **`products.stock` بلا أي تغيير** |
| M3 | نقل أرصدة | كل منتج له صف في `warehouse_stock[MAIN]` بقيمة `COALESCE(stock,0)` |
| M4 | تطابق المرآة | `ABS(products.stock − warehouse_stock[MAIN]) < 1e-6` لكل منتج |
| M5 | **فشل وسطي (استثناء SQL)** | `ROLLBACK` → `migration_errors` باتصال مستقل → توقف → القاعدة تعمل بالنسخة القديمة (لا جزئية) |
| M6 | **بوابة بيانات سالبة** | توقف **قبل** إنشاء `warehouse_stock` + رسالة بالأصناف المخالفة + لا تعديل لأي رصيد |
| M7 | تشغيل مرتين | النسخ المسجَّلة تُتخطى (version) → لا تغيير، لا خطأ |
| M8 | تعديل SQL بعد تسجيله | `checksum` ≠ مسجَّل → **رفض صريح** قبل التنفيذ |
| M9 | نسخة احتياطية تالفة | `backup_db` تحذفها وترفع خطأ → توقف قبل أي تنفيذ |
| M10 | WAL مفتوح أثناء النسخ | Backup API تقرأ من الاتصال مباشرة → نسخة متسقة |
| M11 | تعارض كتابة أثناء الترحيل | `BEGIN IMMEDIATE` + `busy_timeout` → إما انتظار ثم تنفيذ أو فشل واضح مُسجَّل |
| M12 | **حذف فاتورة فيها خصومات** | CASCADE + حذف صريح + قيد `audit_log` (`invoice.delete`) — بلا أيتام |
| M13 | نسخة قديمة من البرنامج على DB جديد | جداول إضافية تُتجاهل (لا DROP/إعادة تسمية) → توافق أمامي |
| M14 | حذف مستخدم له عمليات | `audit_log` يبقى كاملًا (username لقطة، بلا FK) |

---

##7. قواعد تحديث المخزون (الوثيقة المرجعية)

###7.1 الثابت المركزي

> **`products.stock` ≡ `warehouse_stock.qty WHERE warehouse_id = MAIN`** (D5/D9)
> يُصان عبر دالة واحدة `sync_main_stock(conn, product_id)` تُستدعى **داخل نفس الـTransaction** بعد أي حركة لمنتج في MAIN · لا استثناءات · لا استعلامات بيع تتغير (D6/D12).
>
> **شرط ترتيب (2026-11-28):** تفعيل `sync_main_stock` وخطافات المرآة (§7.2) **يسبق إلزامياً** `0010_warehouse_backfill` (§6.2/§6.3) — النقل قبل المزامنة = انحراف بين المرآتين بلا مصلِّح.

###7.2 جدول العمليات

| العملية | MAIN (`warehouse_stock`) | `products.stock` | مخازن أخرى | `stock_moves` | ملاحظة |
|---|---|---|---|---|---|
| بيع (POS/جملة) | −qty | −qty (مرآة) | لا يُمسّ | «بيع» كما هو | من MAIN فقط (D6/D7) |
| إرجاع فاتورة | +qty | +qty | لا يُمسّ | «إرجاع» | |
| حذف فاتورة | +qty | +qty | لا يُمسّ | «حذف فاتورة» | + `sale_discount_lines` CASCADE + audit |
| استلام شراء → MAIN | +qty | +qty | — | «شراء» | عبر سند الاستلام |
| استلام شراء → مخزن آخر | لا يُمسّ | **لا يتغير** (D5) | +qty | «شراء» | |
| تحويل صادر من MAIN | −qty | −qty | الوجهة +qty | «تحويل صادر» | Tx واحدة |
| تحويل وارد إلى MAIN | +qty | +qty | المصدر −qty | «تحويل وارد» | Tx واحدة |
| تحويل بين مخزنين غير MAIN | لا يُمسّ | لا يتغير | ±qty | «تحويل صادر/وارد» | |
| جرد (اعتماد) على MAIN | ±diff | ±diff | — | «جرد» | Tx واحدة |
| جرد (اعتماد) على آخر | لا يُمسّ | لا يتغير | ±diff | «جرد» | |
| تسوية `stock_adjust` | ±qty | ±qty | — | «تسوية» | |

###7.3 الضوابط الصارمة

1. **منع السالب:** فحص Python `new_qty >= 0` قبل كل `UPDATE` **+** `CHECK (qty >= 0)` في القاعدة (خط دفاع أخير) + بوابة `0000` للبيانات القديمة.
2. **التحويل:** `from ≠ to` (CHECK + فحص) · اعتماد مرة واحدة (`WHERE status='draft'` → rowcount) · **لا تعديل/حذف بعد الاعتماد** · Tx واحدة لكل الحركات.
3. **الاستلام:** تراكم `qty_received ≤ qty_ordered` (فحص + CHECK) · `UNIQUE(receipt_id, po_item_id)` · حالة `partial` تُحسب من البنود.
4. **`reconcile_stock()` (D9):** مقارنة `products.stock` ↔ `warehouse_stock[MAIN]` لكل منتج → تقرير فروقات **بلا أي تعديل تلقائي** · تقرير إجمالي المخزون = `SUM(warehouse_stock)` جميع المخازن (D8).
5. **Audit:** `audit(conn=…)` داخل الـTx · `correlation_id` مولَّد لكل عملية · لا حذف أبداً (D10) · لقطة `username`.
6. **خطافات دوال البيع/الشراء/الإرجاع/الحذف/التسوية:** إضافة استدعاء `sync_main_stock` داخل الـTx القائم — **لا تغيير أي استعلام قراءة** (D12).

---

##8. خريطة شروط الحماية (13 شرطاً ← نقطة الفرض)

| # | الشرط | الفرض على مستوى القاعدة | الفرض على مستوى التطبيق |
|---|---|---|---|
| 4.1 | منع المخزون السالب | `CHECK(qty>=0)` · `CHECK(qty>0)` للبنود | فحص `new_qty>=0` قبل كل حركة |
| 4.2 | لا `warehouse_stock` قبل فحص الأرصدة | ترتيب `0000 ← 0001 ← 0002` (§6.3) | المحرّك يرفض تجاوز البوابة |
| 4.3 | منع اعتماد التحويل مرتين | — | `UPDATE … WHERE status='draft'` + rowcount |
| 4.4 | منع التحويل لنفس المخزن | `CHECK (from<>to)` | فحص مبكر برسالة عربية |
| 4.5 | منع التعديل بعد الاعتماد | — | كل CRUD مشترط `status='draft'` |
| 4.6 | Tx واحدة للتحويل | `BEGIN IMMEDIATE` | دالة واحدة تجمع كل الحركات |
| 4.7 | منع تكرار استلام بند PO | `UNIQUE(receipt_id, po_item_id)` | فحص مسبق برسالة واضحة |
| 4.8 | دعم الاستلام الجزئي | `qty_received` تراكمي | حساب حالة `partial` من البنود |
| 4.9 | عدم تجاوز الكمية المطلوبة | `CHECK (qty_received<=qty_ordered)` | فحص `+qty` قبل الإضافة |
| 4.10 | `correlation_id` في audit | عمود + فهرس | مولَّد لكل عملية يجمع صفوفها |
| 4.11 | اسم المستخدم وقت العملية | `username`/`*_by_name` لقطات | يُقرأ من الجلسة عند الكتابة |
| 4.12 | لا حذف audit عند حذف مستخدم | **بلا FK** + لا دالة حذف | سياسة: لا `DELETE` إطلاقاً |
| 4.13 | أخطاء Migration خارج Tx الفاشلة | `migration_errors` (محرك، autocommit) | ربط بعد ROLLBACK باتصال مستقل |

---

##9. خطة الاختبارات (تصميم — تُنفَّذ في المرحلة3، موافقة مطلوبة أولاً)

###9.1 الملفات الأربعة الجديدة

**`tests/_migration_test.py`** — الترحيل والنسخ الاحتياطي:
| # | السيناريو | إدعاء الاختبار |
|---|---|---|
| T1 | قاعدة جديدة | `init + run_migrations` →11 إصداراً (0000–0010) في `schema_migrations` · MAIN موجود |
| T2 | قاعدة قديمة ببيانات فعلية | fixture (منتجات+مبيعات+عملاء حقيقيون) → ترحيل → كل صفوف `sales/customers/products` **بالعدد والقيم نفسها** قبل/بعد |
| T3 | نقل الأرصدة إلى MAIN | لكل منتج: `warehouse_stock[MAIN].qty == COALESCE(stock,0)` |
| T4 | تطابق المرآة | `reconcile` =0 فروقات بعد الترحيل |
| T5 | منتجات سالبة (بوابة) | `stock=-5` → توقف **قبل** وجود `warehouse_stock` + `migration_errors` سطر + لا تعديل للرصيد |
| T6 | فشل SQL محقَّن | استثناء في وسط ترحيل → ROLLBACK (لا أثر) + سطر خطأ + التطبيق يعمل على القديمة |
| T7 | نسخة احتياطية سليمة | ملف موجود + `integrity_check=='ok'` + قراءة `sales` منه |
| T8 | عدم التكرار | تشغيل ثانٍ → `schema_migrations` بلا تغيير + checksum ثابت |
| T9 | checksum معدَّل | تغيير نص ترحيل مسجَّل → رفض واضح |
| T10 | `products.stock` مقدَّس | قبل/بعد الترحيل: نفس القيم بالضبط (لا UPDATE إطلاقاً) |

**`tests/_warehouse_test.py`** — المخازن والتحويل والجرد:
| # | السيناريو | إدعاء الاختبار |
|---|---|---|
| W1 | مخازن متعددة | MAIN + WH-02 يُنشأان · `warehouse_stock` منفصل لكل منتج/مخزن |
| W2 | تحويل بين مخزنين | نجاح Tx واحدة · الرصيدين تغيّرا · مرآة `products.stock` عند لمس MAIN · `stock_moves` مسجَّل |
| W3 | تحويل مكرر (اعتماد مزدوج) | محاولة ثانية → مرفوض (rowcount=0) |
| W4 | تحويل لنفس المخزن | مرفوض على مستويي CHECK والتطبيق |
| W5 | تعديل بعد الاعتماد | `UPDATE/DELETE` بعد `sent` →0 صف/مرفوض |
| W6 | سالب | خصم أكبر من الرصيد → رفض + لا تغيير (Rollback) |
| W7 | جرد وتسوية | جرد `diff` يُطبَّق على MAIN + مرآة · تسوية معاملة · سجل `audit_log` |
| W8 | نطاق reconcile | منتج في WH-02 فقط → `reconcile` (MAIN) لا يشكو · إجمالي التقارير = `SUM` الجميع |

**`tests/_po_test.py`** — المشتريات:
| # | السيناريو | إدعاء الاختبار |
|---|---|---|
| P1 | استلام جزئي | مرحلتان → `qty_received` تراكم · `status='partial'` |
| P2 | تجاوز الكمية | `qty_received+qty > qty_ordered` → رفض (فحص + CHECK) |
| P3 | تكرار بند في السند | نفس `po_item_id` مرتين في سند واحد → `UNIQUE` يرفض |
| P4 | اكتمال الطلب | اكتمال كل البنود → `received` · سند بلا PO ينجح (مستقل) |

**`tests/_audit_test.py`** — التدقيق:
| # | السيناريو | إدعاء الاختبار |
|---|---|---|
| A1 | سلامة السجل | عملية ناجحة → سطر `ok` بالحق كاملة (username, before/after) |
| A2 | تراجع Tx | رفع استثناء بعد كتابة audit → **القيد اختفى مع العملية** |
| A3 | correlation_id | عملية بيع/تحويل متعددة الصفوف → نفس الـid |
| A4 | حذف مستخدم | حذف user له عمليات → سجلاته تبقى (username محفوظ) |
| A5 | حذف فاتورة بخصومات | `sale_discount_lines` =0 (CASCADE+صريح) + قيد `invoice.delete` |

###9.2 Regression الإلزامي (شرط10 — بعد كل ميزة في المرحلة3)

> **تنبيه نطاق (تحديث 2026-11-28):** هذا القسم **تاريخي** — نتائج الحزم الـ14 تخص بيئة تلك الجولة.
> في **البيئة الحالية**، بعض هذه الاختبارات (مثل `_scan_cart_thermal_test` و`_invoice_ops_test`)
> هي Qt/PySide6 وتُحجب بـ`libGL.so.1` (لم تُحتسب PASS). راجع
> `docs/validation_evidence/CURRENT_VALIDATION_STATUS.md` للحالة الحالية.

تشغيل الحزم الـ14 القائمة **ALL OK** — الأهم: `_scan_cart_thermal_test` (26 إدعاء = البيع سليم بعد خطاف المرآة) و`_db_test` و`_invoice_ops_test`.

**أمر التشغيل المعتمد:**
```bash
cd /home/user/ALasil && timeout 180 env QT_QPA_PLATFORM=offscreen \
  LD_LIBRARY_PATH=$PWD/_stubs QT_QPA_FONTDIR=/usr/share/fonts/truetype/dejavu \
  .venv/bin/python -u tests/<name>.py
```

---

##10. مخاطر التوافق مع الإصدار الحالي

| المخاطرة | الاحتمال/الأثر | التخفيف (مدمج في التصميم) |
|---|---|---|
| بوابة سالب توقف الترحيل على قاعدة تاجر فعلية | متوسط/مرتفع | توقف آمن بلا تعديل بيانات + رسالة بالأصناف + إصلاح يدوي موثّق (شرط5.11) |
| نسيان خطاف مرآة في دالة بيع | مرتفع/مرتفع | جدول تشغيلات §7.2 ملزم + Regression + `reconcile` |
| `executescript` يكسر المعاملة (G1/G2) | مرتفع/مرتفع | تنفيذ جمل مفردة — مُوثَّق §6.1 |
| تعارض الترحيل مع ALTERs ad-hoc القائمة | منخفض/منخفض | الترتيب: ALTERs أولاً (كما هي) ثم المحرّك — كلاهما إضافي/idempotent |
| `foreign_keys=ON` يجعل جداولنا الجديدة تُفرض فوراً (R2) | منخفض/مرتفع موجب | كل FK مُراجع في §5.2 · لا FK على `audit_log`/`sync_log` (عمداً) |
| `stock INTEGER` مقابل `qty REAL` | منخفض/منخفض | مطابقة عددية + فهرس `reconcile` |
| `products.stock` NULL قديم | متوسط/منخفض | `COALESCE` في كل القراءات والبوابة والـbackfill |
| سباق ترقيم `TRF/PO/CNT` | منخفض/مرتفع | `UNIQUE` + توليد داخل `BEGIN IMMEDIATE` + إعادة محاولة |
| حجم `audit_log` بلا حد (D10) | متوسط/منخفض | فهارس §3.2 · أرشفة يدوية لاحقة **بموافقة منفصلة** |
| WAL + تطبيق مفتوح أثناء الترحيل | منخفض/متوسط | نقطة الإقلاع قبل الواجهة (R9) + `BEGIN IMMEDIATE` |
| حذف منتج/مخزن يُرفض الآن بـFK | منخفض/متوسط | مقصود (سلامة) · مُوثَّق في اختبارات التوافق · السلوك الحالي للقائم لا يتغير |
| نسخة قديمة من البرنامج على DB جديد | منخفض/منخفض | جداول إضافية تُتجاهل — توافق أمامي |
| قاعدة تجريبية منفصلة (DEMO) تُنسى | منخفض/متوسط | المحرّك يُستدعى على `DB_PATH` و`DEMO_DB_PATH` معاً |

---

##11. ملفات التنفيذ المقترحة (المرحلة3 — بعد موافقة صريحة فقط)

| الحالة | الملف | المحتوى | حالة التنفيذ |
|---|---|---|---|
| 🆕 | `migrations.py` | المحرّك + `0000–0010` + البوابة + checksum + `backup_db` | ✅ **منفَّذ**: `0000`–`0010` — `0010` **مؤجَّل تشغيلياً** (`MigrationDeferredError` حتى جاهزية `sync_main_stock` §7.1) |
| 🆕 | `audit.py` | `audit(conn, …)` + `correlation_id` + سياسة عدم الحذف | 📋 مخطط — لم يُنشأ بعد |
| 🆕 | `warehouses.py` | MAIN + `sync_main_stock` + `reconcile_stock` + التحويلات | 📋 مخطط — لم يُنشأ بعد |
| 🆕 | `inventory.py` | الجرد والتسوية | 📋 مخطط — لم يُنشأ بعد |
| 🆕 | `purchase_orders.py` | PO + الاستلام الجزئي | 📋 مخطط — لم يُنشأ بعد |
| 🆕 | `tests/_migration_test.py` · `_warehouse_test.py` · `_po_test.py` · `_audit_test.py` | §9.1 | 📋 مخطط — هذه الملفات غير موجودة بعد (تغطية `0000–0002` موجودة في `tests/_migration_0000_0001_test.py` · `_migration_0002_test.py` · `_migrations_engine_test.py`) |
| ✏️ محدود | `database.py` | سطر واحد: استدعاء `run_migrations` في نهاية `init_db()` + خطافات المرآة في دوال البيع/الشراء/الإرجاع/الحذف/التسوية (بلا تغيير استعلامات قراءة) | 📋 مخطط — **لم يُعدَّل بعد** (بلا استدعاء `run_migrations`) |
| ✏️ محدود | `main.py` | صفحات الواجهة (لاحقاً — ليس في أول خطوة) | 📋 مخطط — لم يُعدَّل بعد |
| 🚫 بلا تغيير | `receipt.py` · استعلامات البيع · الجداول القائمة ·14 حزمة اختبار موجودة | D1/D12 | ✅ مُلتزم به — بلا تغيير (كما هو) |

**ترتيب التنفيذ المقترح (كل خطوة: اختبارات + ALL OK قبل التالية — شرط10):**
1. `migrations.py` + `_migration_test` (قاعدة قديمة ببيانات فعلية) ← بوابة + نسخ احتياطي + تطابق.
2. `warehouses.py` (MAIN + مرآة + reconcile) + `_warehouse_test`.
3. خطافات المرآة في دوال البيع + Regression شامل.
4. التحويلات → الجرد → `audit.py` → المشتريات (كلها بنفس النمط).

---

##12. نقاط تحتاج قرارك الصريح

1. **نقطة تشغيل الترحيل:** نهاية `init_db()` (سطر واحد يغطي النداءين في main.py) — **مقترح: نعم** — أم في `main.py` بعد كل استدعاء؟
2. **تسجيل الترحيلات في `audit_log`** إضافة إلى `schema_migrations`؟ **مقترح: لا** (الوسيلة تكفي وتفادي تضخّم) — أم توثيق كل ترحيل كقيد `migration.*`؟
3. **سياسة النسخ الاحتياطية:** بلا حذف تلقائي (يُنظَّف يدوياً) — **مقترح: نعم** — أم الاحتفاظ بآخر N نسخ تلقائياً؟
4. **`warehouse_stock.qty REAL` مقابل `products.stock INTEGER`:** مطابقة عددية (5 = 5.0) — **مقترح: موافق** — أم جعل `qty INTEGER` ليطابق؟
5. **حذف منتج/مخزن له رصيد في `warehouse_stock`:** ~~مفتوح~~ → **مُحسم (خيار B —2026-11-28):** الرفض على مستوى القاعدة بـ`NO ACTION` (§5.2) — حذف ممنوع ما دامت هناك أرصدة/سجلات مرتبطة. لا يلزم قرار إضافي.
6. **الاستلام بدون طلب شراء (سند مستقل):** مسموح — **مقترح: نعم (توافق مع `purchases` القائم)** — أم إلزام الربط بـPO؟

---

*انتهت الوثيقة. التنفيذ (أي SQL فعلي أو كود أو تعديل ملفات تشغيل) موقوف بانتظار موافقة صريحة على هذه الوثيقة + الإجابات على فقرة12.*
