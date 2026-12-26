# -*- coding: utf-8 -*-
"""المرحلة3A — الدفع اليدوي + إعدادات pterm.* + stubs مستقلة + سلامة الإنتاج.

A) ManualAdapter: العقد · قيود القرارات (رفض/تأكيد) · استعلام · بلا نقل
B) التكامل مع TerminalManager: ERROR قابلة لإعادة · لا UNKNOWN من اليدوي ·
   source='manual' في السجل · replay · قرار يدوي CANCELLED
C) stubs المستقلة (Ingenico/Verifone/PAX): تُرفض الإنشاء · كل method يرفع ·
   صفر بروتوكول (فحص المصدر: لا socket ولا transports)
D) سلامة الإنتاج: المحاكي لا يظهر كجهاز حقيقي · manual يُنشأ بلا علم
E) config: مفاتيح pterm.* · افتراضات · حفظ/قراءة · رفض القيم الخاطئة ·
   ملف تالف/معدَّل يدوياً · ذرّية set_many · KNOWN_ADAPTERS متزامن مع السجل
F) استيراد بلا آثار جانبية (لا ملف حتى set())

عزل تام: SQLite ملف مؤقت · إعدادات ملف مؤقت · لا database · لا Qt ·
لا Migration · لا تبعيات خارجية.
"""
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import payment_terminal as pt
from payment_terminal import (
    AdapterNotAvailableError,
    BaseTerminalAdapter,
    ConnectionFailedError,
    ConfigError,
    ConfigStore,
    ManualAdapter,
    PaymentError,
    PaymentRequest,
    PaymentResult,
    PaymentStatus,
    TerminalManager,
    UnsupportedOperationError,
    registry,
)
from payment_terminal.storage import PaymentStore, create_table

WORK = Path(tempfile.mkdtemp(prefix="ptx_manual_"))
print(f"   [عزل] WORK={WORK}")


def ok(msg: str) -> None:
    print(f"OK: {msg}")


def req(key: str, amount: int = 1000) -> PaymentRequest:
    return PaymentRequest(amount_minor=amount, idempotency_key=key)


# ===== A) ManualAdapter: العقد وقيود القرارات =====
man = ManualAdapter()
assert isinstance(man, BaseTerminalAdapter)
assert man.adapter_id == "manual"
assert man.writes_to_device is False
assert man.production_safe is True
caps = man.get_capabilities()
assert caps.query_status is True and caps.cancel is False
try:
    man.cancel("REF-1")
    raise AssertionError("إلغاء manual مقبول رغم cancel=False!")
except UnsupportedOperationError:
    pass
try:
    man.purchase(req("a0"))
    raise AssertionError("شراء بلا connect مقبول!")
except ConnectionFailedError as e:
    assert e.pre_write is True
man.connect()
assert man.is_connected() is True
try:
    man.purchase(req("a0"))
    raise AssertionError("شراء بلا قرار مقبول!")
except PaymentError as e:
    assert "قرار يدوي" in str(e)
# قيود التسجيل
cases = [
    ("مفتاح فارغ", lambda: man.register_decision("  ", PaymentStatus.APPROVED,
                                                  auth_code="X")),
    ("حالة غير قرار بشري",
     lambda: man.register_decision("a1", PaymentStatus.PENDING)),
    ("UNKNOWN كقرار",
     lambda: man.register_decision("a1", PaymentStatus.UNKNOWN)),
    ("APPROVED بلا مرجع تفويض",
     lambda: man.register_decision("a1", PaymentStatus.APPROVED)),
    ("APPROVED بمرجع مسافات",
     lambda: man.register_decision(
         "a1", PaymentStatus.APPROVED, auth_code="   ")),
    ("DECLINED بلا سبب",
     lambda: man.register_decision("a1", PaymentStatus.DECLINED)),
]
for why, fn in cases:
    try:
        fn()
        raise AssertionError(f"تسجيل مرفوض ({why}) مقبول!")
    except ValueError:
        pass
# تغيير قرار مسجَّل مرفوض · إعادة تسجيل مطابق idempotent
man.register_decision("a-ok", PaymentStatus.APPROVED, auth_code="AUTH-77",
                      message="تأكيد يدوي")
try:
    man.register_decision("a-ok", PaymentStatus.DECLINED, message="أو رفض")
    raise AssertionError("تغيير قرار مسجَّل مقبول!")
except ValueError as e:
    assert "لا يُغيَّر" in str(e)
man.register_decision("a-ok", PaymentStatus.APPROVED, auth_code="AUTH-77",
                      message="تأكيد يدوي")   # مطابق → ساكت
# التأكيد
res = man.purchase(req("a-ok"))
assert res.status is PaymentStatus.APPROVED and res.auth_code == "AUTH-77"
assert res.from_query is False and res.occurred_at
assert man.purchase_calls == 2   # a0 بلا قرار + a_ok المؤكَّد
# الرفض + الإلغاء
man.register_decision("a-no", PaymentStatus.DECLINED, message="رصيد غير كافٍ")
assert man.purchase(req("a-no")).status is PaymentStatus.DECLINED
man.register_decision("a-x", PaymentStatus.CANCELLED)
cx = man.purchase(req("a-x"))
assert cx.status is PaymentStatus.CANCELLED and cx.message == "إلغاء يدوي"
# الاستعلام: بلا قرار → UNKNOWN · بقرار → من_query
q0 = man.query_status("a-none")
assert q0.status is PaymentStatus.UNKNOWN
q1 = man.query_status("a-ok")
assert q1.status is PaymentStatus.APPROVED and q1.from_query is True
# قطع الاتصال يعيد رفضاً بـpre_write
man.disconnect()
try:
    man.purchase(req("a-ok"))
    raise AssertionError("شراء بلا اتصال بعد disconnect مقبول!")
except ConnectionFailedError as e:
    assert e.pre_write is True
ok("A) ManualAdapter: عقد سليم · قيود6 حالات رفض · تأكيد بمرجع تفويض · "
   "رفض تغيير القرار · استعلام يدوي · pre_write بلا نقل")

# ===== B) التكامل مع TerminalManager =====
store = PaymentStore(WORK / "manual.db")
conn = sqlite3.connect(str(store.path))
create_table(conn)
conn.close()
sim_manual = ManualAdapter()
mgr = TerminalManager(sim_manual, store=store)
# شراء بلا قرار → ERROR قابلة لإعادة (لا UNKNOWN — لا نقل أصلاً)
s = mgr.purchase(req("b1"))
assert s.status is PaymentStatus.ERROR and s.sent is False
assert s.retryable and s.attempt_count == 1 and s.source == "manual"
row = store.get("b1")
assert row["status"] == "error" and row["sent"] == 0
assert row["source"] == "manual" and row["confirmed_at"] is None
# تسجيل قرار ثم إعادة بنفس المفتاح → APPROVED نهائي
sim_manual.register_decision("b1", PaymentStatus.APPROVED, auth_code="AUTH-1")
s = mgr.purchase(req("b1"))
assert s.status is PaymentStatus.APPROVED and s.is_final and s.confirmed_at
assert s.attempt_count == 2 and sim_manual.purchase_calls == 2
row = store.get("b1")
assert row["status"] == "approved" and row["confirmed_at"] and row["sent"] == 0
# replay بلا استدعاء جديد
s = mgr.purchase(req("b1"))
assert s.replay_count >= 1 and sim_manual.purchase_calls == 2
# جلسة جديدة: ERROR → query قبل القرار → تبقى ERROR + query_count
s = mgr.purchase(req("b2"))
assert s.status is PaymentStatus.ERROR
s = mgr.query("b2")
assert s.status is PaymentStatus.ERROR and s.query_count == 1
assert "لا قرار" in s.message or "لا قرار يدوي" in store.get("b2")["message"]
# قرار CANCELLED يدوي على جلسة sent=0 → مسموح بـresolve_manual أيضاً
s = mgr.resolve_manual("b2", PaymentStatus.CANCELLED, "المشغّل ألغى")
assert s.status is PaymentStatus.CANCELLED and s.is_final
# استثناء داخلي في اليدوي → ERROR لا UNKNOWN (writes_to_device=False)
mgr2 = TerminalManager(ManualAdapter(), store=store)
mgr2.adapter.purchase = lambda r: (_ for _ in ()).throw(
    RuntimeError("انفجار داخلي"))
s = mgr2.purchase(req("b3"))
assert s.status is PaymentStatus.ERROR and s.sent is False, s.status
assert "RuntimeError" in s.message
ok("B) manager+manual: ERROR قابلة لإعادة بلا UNKNOWN · source='manual' "
   "محفوظ · replay · query بلا حسم · CANCELLED يدوي · استثناء داخلي→ERROR")

# ===== C) stubs المستقلة: بلا بروتوكول =====
for vid, cls_name in [("ingenico", "IngenicoAdapter"),
                      ("verifone", "VerifoneAdapter"),
                      ("pax", "PAXAdapter")]:
    path = ROOT / "payment_terminal" / "adapters" / f"{vid}.py"
    assert path.exists(), f"ملف stub مفقود: {path}"
    info = registry.get(vid)
    assert info.available is False and info.docs_required is True
    try:
        registry.create(vid)
        raise AssertionError(f"إنشاء {vid} مقبول!")
    except AdapterNotAvailableError as e:
        assert "وثائق" in str(e) or "مدعوم" in str(e)
    cls = getattr(pt.adapters, cls_name)
    ghost = object.__new__(cls)          # تجاوز __init__ المتعمَّد
    for method in (ghost.connect, ghost.disconnect, ghost.is_connected,
                   ghost.purchase):
        try:
            if method.__name__ == "purchase":
                method(req("c1"))
            else:
                method()
            raise AssertionError(f"{cls_name}.{method.__name__} صامت!")
        except AdapterNotAvailableError:
            pass
    src = path.read_text(encoding="utf-8")
    for banned in ("import socket", "transports", "TcpTransport",
                   "SerialTransport", "UsbTransport", "LoopbackTransport"):
        assert banned not in src, f"{vid}.py يحتوي {banned}!"
# manual أيضاً بلا نقل
man_src = (ROOT / "payment_terminal" / "manual.py").read_text(encoding="utf-8")
for banned in ("import socket", "transports", "TcpTransport", "SerialTransport"):
    assert banned not in man_src, f"manual.py يحتوي {banned}!"
ok("C) stubs مستقلة×3: إنشاء مرفوض ·4 methods ترفع · صفر socket/transports "
   "في المصدر · manual بلا نقل أيضاً")

# ===== D) سلامة الإنتاج: المحاكي ليس جهازاً حقيقياً =====
assert registry.get("simulator").production_safe is False
try:
    TerminalManager.from_registry("simulator")
    raise AssertionError("محاكي في وضع الإنتاج مقبول!")
except AdapterNotAvailableError as e:
    assert "إنتاج" in str(e) or "إنتاجي" in str(e) or "الإنتاج" in str(e)
ok_sim = TerminalManager.from_registry("simulator",
                                       allow_non_production=True)
assert ok_sim.adapter.adapter_id == "simulator"
mgr_m = TerminalManager.from_registry("manual")   # بلا علم إنتاج أصلاً
assert mgr_m.adapter.adapter_id == "manual"
assert registry.get("manual").production_safe is True
# كل الأجهزة المعلَنة غير الآمنة للإنتاج تظهر في السجل بعلمتها
for a in registry.all_adapters():
    if a.adapter_id == "simulator":
        assert a.production_safe is False
ok("D) المحاكي production_safe=False ومرفوض في الإنتاج · manual يُنشأ "
   "بلا allow_non_production · العلامة ظاهرة في all_adapters")

# ===== E) config: مفاتيح pterm.* =====
cfg_path = WORK / "pterm.json"
cfg = ConfigStore(cfg_path)
# لا آثار جانبية: الاستيراد والقراءة لا ينشئان ملفاً
assert cfg.as_dict() == pt.PTERM_DEFAULTS
assert not cfg_path.exists(), "قراءة أنشأت ملفاً!"
# حفظ + دورة قراءة عبر مخزن جديد
cfg.set("pterm.port", 8080)
cfg.set_many({"pterm.host": "192.168.1.10", "pterm.timeout_s": 45,
              "pterm.currency": "EUR", "pterm.terminal_id": "TPE-01",
              "pterm.adapter": "manual"})
assert cfg.get("pterm.port") == 8080
cfg2 = ConfigStore(cfg_path)
assert cfg2.get("pterm.port") == 8080 and cfg2.get("pterm.host") == "192.168.1.10"
assert cfg2.get("pterm.timeout_s") == 45.0 and cfg2.get("pterm.currency") == "EUR"
# قيم صحيحة متنوعة
cfg.set_many({"pterm.port": 0, "pterm.baudrate": 115200,
              "pterm.timeout_s": 300, "pterm.serial_port": "/dev/ttyUSB0",
              "pterm.enabled": False, "pterm.production_mode": True,
              "pterm.host": "", "pterm.terminal_id": "",
              "pterm.transport": "tcp", "pterm.adapter": "simulator"})
cfg.set("pterm.transport", "serial")
cfg.set("pterm.transport", "tcp")
for k in ("ingenico", "verifone", "pax", "simulator"):
    cfg.set("pterm.adapter", k)
cfg.set("pterm.adapter", "manual")
# جدول القيم الخاطئة — كلها ConfigError
bad = [
    ("pterm.enabled", 1), ("pterm.enabled", "yes"), ("pterm.enabled", None),
    ("pterm.adapter", "strip"), ("pterm.adapter", ""), ("pterm.adapter", 5),
    ("pterm.host", "bad host"), ("pterm.host", "h@st"), ("pterm.host", 123),
    ("pterm.port", -1), ("pterm.port", 70000), ("pterm.port", 0.5),
    ("pterm.port", "8080"), ("pterm.port", True), ("pterm.port", None),
    ("pterm.serial_port", "a b"), ("pterm.serial_port", 5),
    ("pterm.serial_port", "x" * 65),
    ("pterm.baudrate", 0), ("pterm.baudrate", -1),
    ("pterm.baudrate", "115200"), ("pterm.baudrate", True),
    ("pterm.timeout_s", 0), ("pterm.timeout_s", -5), ("pterm.timeout_s", 301),
    ("pterm.timeout_s", "fast"), ("pterm.timeout_s", True),
    ("pterm.currency", "DZ"), ("pterm.currency", "dzz"),
    ("pterm.currency", "123"), ("pterm.currency", "EURO"),
    ("pterm.terminal_id", " x"), ("pterm.terminal_id", "x "),
    ("pterm.terminal_id", "y" * 65), ("pterm.terminal_id", 5),
    ("pterm.production_mode", 1), ("pterm.production_mode", "true"),
    ("pterm.transport", "irda"), ("pterm.transport", ""),
    ("pterm.transport", "TCP"), ("pterm.transport", 1),
    ("pterm.bogus", 1), ("other.key", 1), ("", 1),
]
for k, v in bad:
    try:
        cfg.set(k, v)
        raise AssertionError(f"قيمة خاطئة مقبولة: {k}={v!r}")
    except ConfigError:
        pass
# set_many ذرّي: قيمة خاطئة = لا تغيير
before = cfg_path.read_text(encoding="utf-8")
try:
    cfg.set_many({"pterm.port": 1234, "pterm.currency": "XX1"})
    raise AssertionError("set_many جزئي مقبول!")
except ConfigError:
    pass
assert cfg_path.read_text(encoding="utf-8") == before
assert cfg.get("pterm.port") != 1234
# ملف تالف / معدَّل يدوياً
bad_file = WORK / "corrupt.json"
bad_file.write_text("{not json", encoding="utf-8")
try:
    ConfigStore(bad_file).get("pterm.port")
    raise AssertionError("ملف تالف مقبول!")
except ConfigError as e:
    assert "تالف" in str(e)
bad_file.write_text("[1,2]", encoding="utf-8")
try:
    ConfigStore(bad_file).get("pterm.port")
    raise AssertionError("ملف قائمة مقبول!")
except ConfigError:
    pass
bad_file.write_text(json.dumps({"pterm.bogus": 1}), encoding="utf-8")
try:
    ConfigStore(bad_file).get("pterm.port")
    raise AssertionError("مفتاح معدَّل يدوياً مقبول!")
except ConfigError as e:
    assert "غير معروف" in str(e)
bad_file.write_text(json.dumps({"pterm.port": 99999}), encoding="utf-8")
try:
    ConfigStore(bad_file).get("pterm.port")
    raise AssertionError("قيمة يدوية خاطئة مقبولة!")
except ConfigError as e:
    assert "غير صالحة" in str(e) or "pterm.port" in str(e)
# reset
cfg.reset("pterm.port")
assert ConfigStore(cfg_path).get("pterm.port") == 0
try:
    cfg.reset("pterm.nope")
    raise AssertionError("reset مفتاح غريب مقبول!")
except ConfigError:
    pass
# المزامنة مع السجل
assert set(pt.config.KNOWN_ADAPTERS) == {a.adapter_id for a in registry.all_adapters()}
ok("E) pterm.*: افتراضات · حفظ/دورة قراءة ·44 قيمة خاطئة مرفوضة (مع "
   "transport) · رسائل ثنائية اللغة · set_many ذرّي · ملف تالف/معدَّل "
   "يدوياً مرفوض · reset · KNOWN=السجل")

# ===== F) فصل payment_source عن writes_to_device (تصحيح3A) =====
#1) القيم المستقلة المحددة
assert pt.BaseTerminalAdapter.payment_source == "device"
assert ManualAdapter.payment_source == "manual"
assert ManualAdapter.writes_to_device is False
from payment_terminal.simulator import SimulatorAdapter
assert SimulatorAdapter.payment_source == "device"
assert SimulatorAdapter.writes_to_device is True
#2) adapter لا يرسل لجهاز ≠ يدوي: مصدره device افتراضياً
class _HostOnlyAdapter(BaseTerminalAdapter):
    """دفع عبر مضيف (لا بايت لجهاز) — لكنه ليس دفعاً يدوياً."""
    adapter_id = "hostonly"
    display_name = "مضيف (بدون جهاز)"
    production_safe = True
    writes_to_device = False          # لا نقل — ومع ذلك source=device

    def __init__(self):
        self._c = False

    def connect(self):
        self._c = True

    def disconnect(self):
        self._c = False

    def is_connected(self):
        return self._c

    def purchase(self, request):
        return PaymentResult(status=PaymentStatus.APPROVED,
                             auth_code="HOST-1", message="عبر المضيف")


store_f = PaymentStore(WORK / "src.db")
conn = sqlite3.connect(str(store_f.path))
create_table(conn)
conn.close()
mgr_f = TerminalManager(_HostOnlyAdapter(), store=store_f)
s = mgr_f.purchase(req("f1"))
assert s.source == "device", f"مضيف صُنّف manual: {s.source}"
assert store_f.get("f1")["source"] == "device"
assert s.status is PaymentStatus.APPROVED
#3) قيم غير محددة تُرفض عند التأسيس
bad = ManualAdapter()
bad.payment_source = "cash"
try:
    TerminalManager(bad, store=store_f)
    raise AssertionError("payment_source غير محدد مقبول!")
except ValueError as e:
    assert "PAYMENT_SOURCES" in str(e) or "المسموح" in str(e)
#4) لا adapter غير manual يحمل المصدر manual (فحص السجل + الأصناف)
assert registry.create("manual").payment_source == "manual"
assert registry.create("simulator").payment_source == "device"
for vid in ("ingenico", "verifone", "pax"):
    cls = getattr(pt.adapters,
                  {"ingenico": "IngenicoAdapter",
                   "verifone": "VerifoneAdapter",
                   "pax": "PAXAdapter"}[vid])
    assert cls.payment_source == "device", vid
#5) الجلسة ترث المصدر لا سلوك الإرسال
assert TerminalManager(ManualAdapter())._find is not None  # تهيئة سليمة
ok("F) payment_source مستقل (device|manual): مضيف بلا نقل يبقى device · "
   "manual وحده manual · قيمة خاطئة تُرفض · session.source من المصدر")

# ===== G) استمرارية قرار الدفع اليدوي عبر الانقطاع =====
store_g = PaymentStore(WORK / "crash.db")
conn = sqlite3.connect(str(store_g.path))
create_table(conn)
conn.close()

# G1) انقطاع بعد تسجيل قرار APPROVED المحفوظ وقبل أي «نتيجة لاحقة»
m1 = TerminalManager(ManualAdapter(), store=store_g)
s = m1.purchase(req("g1"))                       # → ERROR (بلا قرار)
assert s.status is PaymentStatus.ERROR
m1.register_manual_decision("g1", PaymentStatus.APPROVED,
                            auth_code="AUTH-G1", message="تحويل وصل")
row = store_g.get("g1")
assert row["status"] == "approved" and row["auth_code"] == "AUTH-G1"
assert row["confirmed_at"] and row["sent"] == 0
assert row["status"] != "cancelled"             # لا تحوّل تلقائي أبداً
# «انقطاع»: مدير جديد + adapter جديد (ذاكرة نظيفة تماماً)
fresh = ManualAdapter()
m2 = TerminalManager(fresh, store=store_g)
h = m2.get("g1")
assert h.is_final and h.status is PaymentStatus.APPROVED
assert h.result.auth_code == "AUTH-G1"          # المرجع لم يضيع
s = m2.purchase(req("g1"))                      # replay — بلا استدعاء
assert s.replay_count >= 1 and s.result.auth_code == "AUTH-G1"
assert fresh.purchase_calls == 0, "إعادة تنفيذ بعد الاستعادة!"
for _ in range(5):                              # ضغط إعادة — لا تحصيل مزدوج
    m2.purchase(req("g1"))
rows = [r for r in store_g.rows() if r["idempotency_key"] == "g1"]
assert len(rows) == 1 and rows[0]["status"] == "approved"
assert fresh.purchase_calls == 0
# الاستعلام على النهائي: فوري بلا استدعاء
s = m2.query("g1")
assert s.status is PaymentStatus.APPROVED and fresh.purchase_calls == 0

# G2) انقطاع قبل أي قرار → لا CANCELLED تلقائي → المسار الآمن يكتمل
m3 = TerminalManager(ManualAdapter(), store=store_g)
s = m3.purchase(req("g2"))
assert s.status is PaymentStatus.ERROR
# انقطاع → جديد
fresh3 = ManualAdapter()
m4 = TerminalManager(fresh3, store=store_g)
h = m4.get("g2")
assert h.status is PaymentStatus.ERROR and not h.is_final
assert h.status is not PaymentStatus.CANCELLED   # لا إلغاء تلقائي
s = m4.purchase(req("g2"))                      # إعادة مسموحة → ERROR مجدداً
assert s.status is PaymentStatus.ERROR
m4.register_manual_decision("g2", PaymentStatus.APPROVED,
                            auth_code="AUTH-G2")
s = m4.purchase(req("g2"))
assert s.status is PaymentStatus.APPROVED and s.result.auth_code == "AUTH-G2"
assert store_g.get("g2")["status"] == "approved"

# G3) رفضات register_manual_decision
try:
    TerminalManager(_HostOnlyAdapter(),
                    store=store_g).register_manual_decision(
                        "g1", PaymentStatus.APPROVED, auth_code="X")
    raise AssertionError("قرار على adapter غير manual مقبول!")
except PaymentError as e:
    assert "payment_source" in str(e)
try:
    m2.register_manual_decision("no-such", PaymentStatus.APPROVED,
                                auth_code="X")
    raise AssertionError("قرار بلا عملية مقبول!")
except PaymentError:
    pass
try:
    m2.register_manual_decision("g1", PaymentStatus.APPROVED,
                                auth_code="X")   # نهائية أصلاً
    raise AssertionError("قرار على منتهية مقبول!")
except PaymentError as e:
    assert "منتهية" in str(e)
try:
    m2.register_manual_decision("g2", PaymentStatus.APPROVED)   # بلا مرجع
    raise AssertionError("APPROVED بلا مرجع مقبول!")
except ValueError:
    pass
# تعارض مع تسجيل مباشر مختلف → يُرفض قبل الكتابة والصف لم يتغير
m5 = TerminalManager(ManualAdapter(), store=store_g)
m5.purchase(req("g3"))                          # ERROR
m5.adapter.register_decision("g3", PaymentStatus.DECLINED,
                             message="سبب مباشر")
try:
    m5.register_manual_decision("g3", PaymentStatus.APPROVED,
                                auth_code="AUTH-OTHER")
    raise AssertionError("تعارض قرار مقبول!")
except ValueError as e:
    assert "لا يُغيَّر" in str(e)
assert store_g.get("g3")["status"] == "error"   # لم يُكتب شيء

# G4) التسجيل المباشر في الذاكرة وحدها + انقطاع → لا CANCELLED ولا حفظ
#     (المسار الموثّق للمستقبل: register_manual_decision المحفوظ — أعلاه G1)
m6 = TerminalManager(ManualAdapter(), store=store_g)
m6.purchase(req("g4"))
m6.adapter.register_decision("g4", PaymentStatus.APPROVED,
                             auth_code="MEMORY-ONLY")
fresh6 = ManualAdapter()                        # انقطاع قبل أي حفظ
m7 = TerminalManager(fresh6, store=store_g)
h = m7.get("g4")
assert h.status is PaymentStatus.ERROR and not h.is_final
assert h.status is not PaymentStatus.CANCELLED
assert (h.result.auth_code if h.result else "") == ""
assert store_g.get("g4")["auth_code"] in ("", None)
# الاستدلال الآمن متاح: إعادة التسجيل عبر المسار المحفوظ ثم الشراء
m7.register_manual_decision("g4", PaymentStatus.APPROVED,
                            auth_code="AUTH-G4")
s = m7.purchase(req("g4"))
assert s.status is PaymentStatus.APPROVED and s.result.auth_code == "AUTH-G4"
assert store_g.get("g4")["auth_code"] == "AUTH-G4"
ok("G) استمرارية القرار: حفظ قبل الذاكرة · انقطاع بعد التسجيل يبقي "
   "AUTH+approved+replay بلا استدعاء · قبل القرار لا CANCELLED تلقائي · "
   "تعارض يُرفض قبل الكتابة · التسجيل المباشر وحده موثّق بحدوده")

print("ALL OK")
