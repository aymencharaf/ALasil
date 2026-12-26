# -*- coding: utf-8 -*-
"""المرحلة2 — payment_terminal.storage: الجدول0011 المقترح + write-ahead + الاستعادة.

S1) بنية الجدول والفهارس: table · UNIQUE idempotency · transaction_id
    فهرس عادي غير فريد (M1) · idx_ptx_invoice · idx_ptx_status · CHECKs
S2) write-ahead: الصف pending موجود **قبل** استدعاء الجهاز · sent=1 يُحفظ
    **قبل** استدعاء الجهاز (تصحيح2) · بعد النتيجة يُحدَّث بالكامل
S3) فشل الحفظ يمنع الإرسال: save_write_ahead يرفع StorageError → الجهاز
    لا يُستدعى أبداً
S4) استعادة بعد انقطاع البرنامج: صف UNKNOWN(sent=1) → مدير جديد من نفس
    الملف → إعادة إرسال ممنوعة (RetryRequiresQueryError) → الاستعلام يحسم
    إلى APPROVED ويُحفظ مع confirmed_at
S5) APPROVED غير مرتبطة بفواتير: invoice_no NULL عند التأكيد · link_invoice
    يملأه ويحدّثه مرة واحدة · ربط مفتاح مفقود/غير APPROVED مرفوض
S6) منع التكرار: write-ahead مكرر (UNIQUE idempotency) · transaction_id
    مكرر مسموح في القاعدة ويُستظهر استعلامياً (M1) · قيود CHECK
S10) M3: استعلامات التسوية الخمسة + المجهولة لا تُعاد تلقائياً
S11) M2: قيود الاتتساق ترفض الخاطئ (5) ولا تمنع الصحيح (5)
S7) فشل التحديث بعد APPROVED: StorageError يُرفع · الصف يبقى sent=1 pending
    → مدير جديد: إعادة ممنوعة · الاستعلام يحسم ويُكمل التسجيل
S8) cross-restart idempotency: صف نهائي في القاعدة → مدير جديد يعيد التقديم
    بلا أي استدعاء للجهاز · list_non_final يستدعي غير المنتهية فقط
S9) جدول مفقود → StorageError واضحة بذكر0011 (لا تنفيذ Migration)

عزل تام: SQLite ملف مؤقت لكل حالة · لا database.py · لا Migration ·
لا قواعد عملاء · لا تبعيات خارجية.
"""
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import payment_terminal as pt
from payment_terminal import (
    PaymentError,
    PaymentRequest,
    PaymentStatus,
    RetryRequiresQueryError,
    SimulatorAdapter,
    TerminalManager,
)
from payment_terminal.storage import (
    PAYMENT_TRANSACTIONS_DDL,
    PAYMENT_TRANSACTIONS_INDEXES,
    RECONCILIATION_QUERIES,
    PaymentStore,
    StorageError,
    create_table,
)

WORK = Path(tempfile.mkdtemp(prefix="ptx_store_"))
print(f"   [عزل] WORK={WORK}")


def ok(msg: str) -> None:
    print(f"OK: {msg}")


def fresh_store(name: str) -> PaymentStore:
    path = WORK / f"{name}.db"
    conn = sqlite3.connect(str(path))
    create_table(conn)
    conn.close()
    return PaymentStore(path)


def make_mgr(store, behavior="approve", **kw):
    sim = SimulatorAdapter(behavior=behavior, **kw)
    mgr = TerminalManager(sim, allow_non_production=True, store=store)
    return sim, mgr


def req(key: str, amount: int = 1000) -> PaymentRequest:
    return PaymentRequest(amount_minor=amount, idempotency_key=key)


# ===== S1) البنية والفهارس والقيود =====
store = fresh_store("s1")
conn = sqlite3.connect(str(store.path))
names = {r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='index'")}
assert "payment_transactions" in {r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='table'")}
assert "idx_ptx_txn" in names and "idx_ptx_invoice" in names \
    and "idx_ptx_status" in names
# UNIQUE idempotency_key
uniq = [r for r in conn.execute("PRAGMA index_list(payment_transactions)")
        if r[2] == 1]
assert any({i[2] for i in conn.execute(f"PRAGMA index_info({r[1]})")}
           == {"idempotency_key"} for r in uniq)
# transaction_id: فهرس عادي غير فريد (M1 — لا رفض مسبق للأرقام المشروعة)
txn_sql = conn.execute(
    "SELECT sql FROM sqlite_master WHERE name='idx_ptx_txn'").fetchone()[0]
assert "UNIQUE" not in txn_sql.upper(), "idx_ptx_txn يجب أن يكون عادياً (M1)"
# قيود CHECK مطبَّقة فعلياً
bad_status = ("INSERT INTO payment_transactions (idempotency_key, adapter,"
              " amount_minor, status, created_at, updated_at)"
              " VALUES ('k-bad','a',1,'bogus','t','t')")
for sql, why in [
    (bad_status, "حالة خارج CHECK"),
    (bad_status.replace("'bogus'", "'pending'").replace(
        "amount_minor,", "amount_minor,").replace(",1,", ",0,"), "مبلغ 0"),
    (bad_status.replace("'bogus'", "'pending'").replace(
        "'a',1,", "'a',1,'weird',") if False else
     ("INSERT INTO payment_transactions (idempotency_key, adapter,"
      " amount_minor, status, source, created_at, updated_at)"
      " VALUES ('k-src','a',1,'pending','weird','t','t')"), "source خارج CHECK"),
]:
    try:
        conn.execute(sql)
        raise AssertionError(f"{why} مقبول!")
    except sqlite3.IntegrityError:
        pass
conn.close()
ok("S1) جدول0011 المقترح: فهارس3 · UNIQUE idempotency · transaction_id "
   "فهرس عادي غير فريد (M1) · قيود CHECK مطبَّقة")

# ===== S2) write-ahead + sent قبل الاستدعاء =====
store = fresh_store("s2")


class BlockingAdapter(SimulatorAdapter):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.entered = threading.Event()
        self.release = threading.Event()

    def purchase(self, request):
        self.entered.set()
        assert self.release.wait(timeout=10), "release لم يصل"
        return super().purchase(request)


blk = BlockingAdapter()
mgr = TerminalManager(blk, allow_non_production=True, store=store)
mid = {}


def run():
    mid["s"] = mgr.purchase(req("s2-key"))


t = threading.Thread(target=run)
t.start()
assert blk.entered.wait(timeout=10)
row = store.get("s2-key")
assert row is not None, "write-ahead مفقود قبل الاستدعاء!"
assert row["status"] == "pending", row["status"]
assert row["sent"] == 1 and row["attempt_count"] == 1, \
    (row["sent"], row["attempt_count"])   # حُفظ قبل استدعاء الجهاز (تصحيح2)
blk.release.set()
t.join(timeout=10)
row = store.get("s2-key")
assert row["status"] == "approved" and row["sent"] == 1
assert row["attempt_count"] == 1 and row["confirmed_at"]
assert row["transaction_id"].startswith("SIM-TX-")
assert row["auth_code"] and row["amount_minor"] == 1000
ok("S2) write-ahead: صف pending قبل الاستدعاء · sent=1 محفوظ قبله · "
   "بعد النتيجة: approved + confirmed_at + transaction_id")

# ===== S3) فشل الحفظ يمنع الإرسال =====
class FailingStore(PaymentStore):
    def save_write_ahead(self, session):
        raise StorageError("محاكاة: قرص ممتلئ")


store3 = PaymentStore(WORK / "s3.db")
conn = sqlite3.connect(str(store3.path))
create_table(conn)
conn.close()
sim3 = SimulatorAdapter()
mgr3 = TerminalManager(sim3, allow_non_production=True, store=FailingStore(store3.path))
try:
    mgr3.purchase(req("s3-key"))
    raise AssertionError("فشل الحفظ لم يمنع الإرسال!")
except StorageError:
    pass
assert sim3.attempt_counts == {} and sim3.charge_count == 0, \
    "الجهاز استُدعي رغم فشل الحفظ!"
assert mgr3.get("s3-key") is None, "جلسة بلا سجل!"
ok("S3) فشل write-ahead → StorageError + الجهاز لم يُستدعَ (لا إرسال بلا سجل)")

# ===== S4) استعادة بعد انقطاع البرنامج =====
store4 = fresh_store("s4")
sim4 = SimulatorAdapter(behavior="timeout_after_approve")
mgr4 = TerminalManager(sim4, allow_non_production=True, store=store4)
s = mgr4.purchase(req("s4-key"))
assert s.status is PaymentStatus.UNKNOWN and s.reconciliation_required
row = store4.get("s4-key")
assert row["status"] == "unknown" and row["sent"] == 1
# «انقطاع»: مدير جديد من نفس الملف (نفس الجهاز الوهمي للاستعلام)
mgr4b = TerminalManager(sim4, allow_non_production=True, store=store4)
h = mgr4b.get("s4-key")
assert h is not None and h.status is PaymentStatus.UNKNOWN and h.sent
try:
    mgr4b.purchase(req("s4-key"))
    raise AssertionError("إعادة بعد الاستعادة مقبولة!")
except RetryRequiresQueryError:
    pass
assert sim4.attempt_counts["s4-key"] == 1, "إعادة وصلت للجهاز!"
s = mgr4b.query("s4-key")
assert s.status is PaymentStatus.APPROVED and s.confirmed_at
row = store4.get("s4-key")
assert row["status"] == "approved" and row["confirmed_at"]
ok("S4) استعادة بعد الانقطاع: UNKNOWN(sent=1) محفوظ · إعادة ممنوعة · "
   "الاستعلام يحسم APPROVED ويُثبّته في القاعدة")

# ===== S5) APPROVED غير مرتبطة بفواتير =====
store5 = fresh_store("s5")
sim5, mgr5 = make_mgr(store5)
s = mgr5.purchase(req("s5-key"))
assert s.status is PaymentStatus.APPROVED
row = store5.get("s5-key")
assert row["invoice_no"] is None, "فاتورة مربوطة دون طلب!"
mgr5.link_invoice("s5-key", "INV-9001")
assert store5.get("s5-key")["invoice_no"] == "INV-9001"
mgr5.link_invoice("s5-key", "INV-9002")       # تحديث لا تكرار
rows = [r for r in store5.rows() if r["invoice_no"]]
assert len(rows) == 1 and rows[0]["invoice_no"] == "INV-9002"
try:
    mgr5.link_invoice("no-such", "INV-1")
    raise AssertionError("ربط مفتاح مفقود مقبول!")
except PaymentError:
    pass
# محاولة ربط عملية غير APPROVED
sim5b, mgr5b = make_mgr(store5, behavior="decline")
mgr5b.purchase(req("s5-dec"))
try:
    mgr5b.link_invoice("s5-dec", "INV-2")
    raise AssertionError("ربط DECLINED مقبول!")
except PaymentError as e:
    assert "APPROVED" in str(e)
# ربط فارغ مرفوض من المخزن مباشرة
try:
    store5.link_invoice("s5-key", "  ")
    raise AssertionError("ربط فارغ مقبول!")
except StorageError:
    pass
ok("S5) APPROVED بلا فاتورة (NULL) · link_invoice يملأ ويحدّث مرة واحدة · "
   "مفتاح مفقود/غير APPROVED/فارغ مرفوض")

# ===== S6) منع التكرار والقيود =====
store6 = fresh_store("s6")
s1 = pt.PaymentSession(idempotency_key="dup", request=req("dup"),
                       status=PaymentStatus.PENDING, adapter_id="simulator")
store6.save_write_ahead(s1)
try:
    store6.save_write_ahead(s1)
    raise AssertionError("write-ahead مكرر مقبول!")
except StorageError as e:
    assert "قيود" in str(e) or "UNIQUE" in str(e) or "unique" in str(e).lower()
# transaction_id مكرر (M1): مسموح في القاعدة — يُستظهر استعلامياً فقط
sim6, mgr6 = make_mgr(store6)
mgr6.purchase(req("t1"))
mgr6.purchase(req("t2"))
conn = sqlite3.connect(str(store6.path))
conn.row_factory = sqlite3.Row
txn1 = conn.execute(
    "SELECT transaction_id FROM payment_transactions"
    " WHERE idempotency_key='t1'").fetchone()["transaction_id"]
conn.execute(
    "UPDATE payment_transactions SET transaction_id=?"
    " WHERE idempotency_key='t2'", (txn1,))   # لا يُرفض: فهرس عادي
conn.commit()
dups = [dict(r) for r in conn.execute(
    RECONCILIATION_QUERIES["duplicate_transaction_ids"])]
conn.close()
assert len(dups) == 1 and dups[0]["n"] == 2 \
    and dups[0]["transaction_id"] == txn1 \
    and set(dups[0]["keys"].split(",")) == {"t1", "t2"}, dups
# transaction_id فارغ/NULL متعدد (غير مفهرس جزئياً)
for i in range(3):
    sess = pt.PaymentSession(idempotency_key=f"empty-{i}",
                             request=req(f"empty-{i}"),
                             status=PaymentStatus.PENDING,
                             adapter_id="simulator")
    store6.save_write_ahead(sess)
ok("S6) UNIQUE idempotency يرفض التكرار · transaction_id مكرر مسموح "
   "ويُستظهر عبر duplicate_transaction_ids (M1) · '' متعدد مسموح")

# ===== S7) فشل التحديث بعد APPROVED =====
class FailingUpdateStore(PaymentStore):
    """يفشل عند تحديث النتيجة النهائية فقط (مرحلة sent تمر — write-ahead سليم)."""

    def update(self, session):
        if session.status is PaymentStatus.APPROVED:
            raise StorageError("محاكاة: فشل كتابة أثناء التحديث")
        super().update(session)


store7 = PaymentStore(WORK / "s7.db")
conn = sqlite3.connect(str(store7.path))
create_table(conn)
conn.close()
sim7 = SimulatorAdapter()
mgr7 = TerminalManager(sim7, allow_non_production=True,
                       store=FailingUpdateStore(store7.path))
try:
    mgr7.purchase(req("s7-key"))
    raise AssertionError("فشل التحديث لم يُرفع!")
except StorageError:
    pass
row = sqlite3.connect(str(store7.path)).execute(
    "SELECT status, sent FROM payment_transactions WHERE idempotency_key=?",
    ("s7-key",)).fetchone()
assert row is not None and row[0] == "pending" and row[1] == 1, row
# استعادة بمخزن سليم: إعادة ممنوعة (sent=1) → استعلام يحسم
mgr7b = TerminalManager(sim7, allow_non_production=True, store=store7)
try:
    mgr7b.purchase(req("s7-key"))
    raise AssertionError("إعادة بعد فشل التحديث مقبولة!")
except RetryRequiresQueryError:
    pass
s = mgr7b.query("s7-key")
assert s.status is PaymentStatus.APPROVED
row = store7.get("s7-key")
assert row["status"] == "approved" and row["confirmed_at"]
ok("S7) فشل تحديث بعد APPROVED → StorageError · الصف pending(sent=1) · "
   "الاستعادة تمنع إعادة الإرسال · الاستعلام يكمل التسجيل")

# ===== S8) idempotency عبر إعادة التشغيل + list_non_final =====
store8 = fresh_store("s8")
sim8, mgr8 = make_mgr(store8)
mgr8.purchase(req("s8-fin"))
mgr8.purchase(req("s8-unk", amount=500))
# حالة غير نهائية للقائمة: أنشئ واحدة معلقة يدوياً عبر مخزن آخر
pend = pt.PaymentSession(idempotency_key="s8-pend", request=req("s8-pend"),
                         status=PaymentStatus.PENDING, adapter_id="simulator")
store8.save_write_ahead(pend)
# مدير جديد بجهاز وهمي **чист** (بدون أي حالة) — الاستعادة من القاعدة فقط
sim8f = SimulatorAdapter()          # attempt_counts فارغ أصلاً
mgr8f = TerminalManager(sim8f, allow_non_production=True, store=store8)
s = mgr8f.purchase(req("s8-fin"))
assert s.is_final and s.replay_count == 1
assert sim8f.attempt_counts == {}, "جهاز نظيف استُدعي عند إعادة تقديم نهائي!"
assert sim8f.charge_count == 0
non_final = [r["idempotency_key"] for r in store8.list_non_final()]
assert "s8-pend" in non_final and "s8-fin" not in non_final, non_final
ok("S8) cross-restart: نهائي يُعاد بلا استدعاء جهاز (صفر charge) · "
   "list_non_final = غير المنتهية فقط")

# ===== S9) جدول مفقود =====
empty = PaymentStore(WORK / "no_table.db")
try:
    empty.get("x")
    raise AssertionError("جدول مفقود مقبول!")
except StorageError as e:
    assert "0011" in str(e) and "لم يُعتمد" in str(e)
try:
    empty.save_write_ahead(pt.PaymentSession(
        idempotency_key="y", request=req("y"),
        status=PaymentStatus.PENDING, adapter_id="a"))
    raise AssertionError("حفظ بلا جدول مقبول!")
except StorageError:
    pass
assert "database" not in sys.modules, "storage دخل database!"
ok("S9) جدول مفقود → StorageError تذكر0011 (بلا تنفيذ Migration) · "
   "بلا استيراد database")

# ===== S10) M3 — استعلامات التسوية + لا إعادة تلقائية للمجهول =====
store10 = fresh_store("s10")
c = sqlite3.connect(str(store10.path))


def _ins(key, status, sent=0, confirmed=None, recon=0, invoice=None,
         txn="", amount=100, adapter="simulator"):
    c.execute(
        """INSERT INTO payment_transactions
           (idempotency_key, transaction_id, adapter, invoice_no,
            amount_minor, status, sent, reconciliation_required,
            confirmed_at, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (key, txn, adapter, invoice, amount, status, sent, recon,
         confirmed, "t", "t"))
    c.commit()


_ins("q-appr", "approved", sent=1, confirmed="t")          # بلا فاتورة
_ins("q-appr2", "approved", sent=1, confirmed="t",
     invoice="INV-1")                                      # مربوطة
_ins("q-unk", "unknown", sent=1, recon=1)                  # تسوية + استعلام
_ins("q-pend-in", "pending", sent=1)                       # قيد الإرسال عند القطع
_ins("q-pend-out", "pending", sent=0)                      # لم يبدأ إرساله
_ins("q-tmt", "timeout", sent=1)                           # قابل للاستعلام
_ins("q-dec", "declined", sent=1, confirmed="t")           # نهائية
_ins("q-dup1", "declined", sent=1, confirmed="t", txn="TX-SAME")
_ins("q-dup2", "declined", sent=1, confirmed="t", txn="TX-SAME")
c.close()


def q(name):
    conn = sqlite3.connect(str(store10.path))
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(RECONCILIATION_QUERIES[name])]
    conn.close()
    return rows


assert [r["idempotency_key"] for r in q("approved_unlinked")] == ["q-appr"], \
    "approved_unlinked"
assert [r["idempotency_key"] for r in q("reconciliation_required")] \
    == ["q-unk"], "reconciliation_required"
assert {r["idempotency_key"] for r in q("pending_after_restart")} \
    == {"q-pend-in", "q-pend-out"}, "pending_after_restart"
assert {r["idempotency_key"] for r in q("queryable_from_device")} \
    == {"q-unk", "q-pend-in", "q-tmt"}, "queryable_from_device"
dups = q("duplicate_transaction_ids")
assert len(dups) == 1 and dups[0]["n"] == 2, dups

# المجهولة لا تُعاد إرسالها تلقائياً — جهاز نظيف + مدير جديد
sim10 = SimulatorAdapter()
mgr10 = TerminalManager(sim10, allow_non_production=True, store=store10)
try:
    mgr10.purchase(PaymentRequest(amount_minor=100,
                                  idempotency_key="q-unk"))
    raise AssertionError("إعادة تلقائية لعملية مجهولة مقبولة!")
except RetryRequiresQueryError:
    pass
assert sim10.attempt_counts == {} and sim10.charge_count == 0, \
    "جهاز استُدعي عند إعادة مجهولة!"
# والأمر المعتمد هو الاستعلام — بلا حسم بحالة مخترعة
s = mgr10.query("q-unk")
assert s.status is PaymentStatus.UNKNOWN and s.reconciliation_required
ok("M3/S10) استعلامات التسوية الخمسة صحيحة · المجهولة لا تُعاد تلقائياً "
   "(صفر استدعاء للجهاز) · الاستعلام لا يحسم بلا حالة من الجهاز")

# ===== S11) M2 — قيود الاتتساق: ترفض الخاطئ ولا تمنع الصحيح =====
store11 = fresh_store("s11")
c = sqlite3.connect(str(store11.path))

rejects = [
    ("عدّاد محاولة سالب",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, attempt_count, created_at, updated_at)"
     " VALUES ('n1','a',1,'pending',-1,'t','t')"),
    ("عدّاد استعلام سالب",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, query_count, created_at, updated_at)"
     " VALUES ('n2','a',1,'pending',-1,'t','t')"),
    ("نهائية بلا confirmed_at",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, sent, created_at, updated_at)"
     " VALUES ('n3','a',1,'approved',1,'t','t')"),
    ("unknown بلا sent (محاولة لم تقع)",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, reconciliation_required,"
     " created_at, updated_at)"
     " VALUES ('n4','a',1,'unknown',1,'t','t')"),
    ("unknown بلا علامة تسوية",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, sent, created_at, updated_at)"
     " VALUES ('n5','a',1,'unknown',1,'t','t')"),
    # قيود النصوص الفارغة — قرار اعتماد0011
    ("idempotency_key فارغ",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, created_at, updated_at)"
     " VALUES ('','a',1,'pending','t','t')"),
    ("idempotency_key مسافات فقط",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, created_at, updated_at)"
     " VALUES ('   ','a',1,'pending','t','t')"),
    ("adapter فارغ",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, created_at, updated_at)"
     " VALUES ('e1','',1,'pending','t','t')"),
    ("created_at فارغ",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, created_at, updated_at)"
     " VALUES ('e2','a',1,'pending','','t')"),
    ("updated_at فارغ",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, created_at, updated_at)"
     " VALUES ('e3','a',1,'pending','t','')"),
    ("currency فارغ",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, currency, status, created_at, updated_at)"
     " VALUES ('e4','a',1,'','pending','t','t')"),
    ("confirmed_at فارغ على نهائية",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, sent, confirmed_at,"
     " created_at, updated_at)"
     " VALUES ('e5','a',1,'approved',1,'','t','t')"),
]
for why, sql in rejects:
    try:
        c.execute(sql)
        c.rollback()
        raise AssertionError(f"M2: {why} — قيد مفقود!")
    except sqlite3.IntegrityError:
        c.rollback()

allowed = [
    ("إلغاء مؤكد sent=0 + confirmed_at",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, sent, confirmed_at,"
     " created_at, updated_at)"
     " VALUES ('y1','a',1,'cancelled',0,'t','t','t')"),
    ("قيد الإرسال pending sent=1 (write-ahead الثانية)",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, sent, created_at, updated_at)"
     " VALUES ('y2','a',1,'pending',1,'t','t')"),
    ("فشل اتصال مثبت error sent=0",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, sent, created_at, updated_at)"
     " VALUES ('y3','a',1,'error',0,'t','t')"),
    ("timeout غير نهائي confirmed_at NULL",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, sent, created_at, updated_at)"
     " VALUES ('y4','a',1,'timeout',1,'t','t')"),
    ("unknown سليم sent=1 recon=1",
     "INSERT INTO payment_transactions (idempotency_key, adapter,"
     " amount_minor, status, sent, reconciliation_required,"
     " created_at, updated_at)"
     " VALUES ('y5','a',1,'unknown',1,1,'t','t')"),
]
for why, sql in allowed:
    try:
        c.execute(sql)
        c.commit()
    except sqlite3.IntegrityError as exc:
        raise AssertionError(f"M2: حالة صحيحة مرفوضة ({why}): {exc}") from exc
c.close()
ok("M2/S11) قيود الاتتساق والنص الفارغ (قرار0011): ترفض12 حالة خاطئة "
   "(عدّادات · اتساق · فراغ idempotency/adapter/زمن/currency) · "
   "تقبل5 حالات تشغيلية صحيحة (CANCELLED sent=0 · pending قيد الإرسال · "
   "error ما قبل الاتصال)")

print("ALL OK")
