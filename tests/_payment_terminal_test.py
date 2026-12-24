# -*- coding: utf-8 -*-
"""المرحلة1 — payment_terminal: النواة + النقل + السجل + المحاكي.

تغطية التصحيحات الستة في المراجعة:
K1) amount_minor: int (لا float) + ترتيب Dataclass: إلزامي قبل افتراضي
K2) registry: stubs (Ingenico/Verifone/PAX) غير متاحة — صفر بروتوكول مفترض
K3) إنتاج: Simulator يُرفض في وضع الإنتاج (production_safe=False)
K4) Idempotency: إعادة تقديم نفس المفتاح بلا استدعاء الجهاز · لا خصم مزدوج ·
    إعادة الإرسال بعد TIMEOUT/انقطاع ممنوعة إلا بالاستعلام أو قرار يدوي
    (idempotency_key وحده لا يُعتبر ضماناً — الحماية في Manager)
K5) التزامن: عملية واحدة في كل وقت — ConcurrencyError · خصم واحد فقط
K6) انقطاع الاتصال: قبل الإرسال (إعادة مسموحة) · أثناء العملية (ممنوعة
    بدون استعلام) · استعلام يُحوّل timeout_after_approve إلى APPROVED
    دون أي خصم إضافي
K7) حالات: لا APPROVED من أي استثناء · حالات نهائية لا تُغيَّر
K8) Simulator: سلوكيات approve/decline/timeout/drop/error + عدّادات شفافة
K9) transports: TCP (إرسال/استقبال/انقطاع) · Loopback · Serial/USB بلا تبعيات

عزل: لا قواعد بيانات إطلاقاً · لا قواعد عميل · بلا تبعيات خارجية.
"""
import dataclasses
import importlib.util
import socket
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import payment_terminal as pt
from payment_terminal import (
    AdapterNotAvailableError,
    ConnectionFailedError,
    ConcurrencyError,
    LoopbackTransport,
    PaymentError,
    PaymentRequest,
    PaymentResult,
    PaymentStatus,
    RetryRequiresQueryError,
    SimulatorAdapter,
    SerialTransport,
    TcpTransport,
    TerminalManager,
    TransportError,
    UnsupportedOperationError,
    UsbTransport,
    new_idempotency_key,
)


def ok(msg: str) -> None:
    print(f"OK: {msg}")


# ===== K1) amount_minor + ترتيب الـDataclass =====
fields = dataclasses.fields(PaymentRequest)
seen_default = False
for f in fields:
    has_def = (f.default is not dataclasses.MISSING
               or f.default_factory is not dataclasses.MISSING)
    if has_def:
        seen_default = True
    else:
        assert not seen_default, f"حقل إلزامي بعد افتراضي: {f.name}"
assert [f.name for f in fields[:2]] == ["amount_minor", "idempotency_key"], \
    [f.name for f in fields]
rf = dataclasses.fields(PaymentResult)
assert rf[0].name == "status" and rf[0].default is dataclasses.MISSING
req = PaymentRequest(amount_minor=1500, idempotency_key="k1")
assert isinstance(req.amount_minor, int) and not isinstance(req.amount_minor, bool)
for bad in (dict(amount_minor=10.5, idempotency_key="x"),
            dict(amount_minor=True, idempotency_key="x"),
            dict(amount_minor=0, idempotency_key="x"),
            dict(amount_minor=-5, idempotency_key="x"),
            dict(amount_minor=100, idempotency_key=""),
            dict(amount_minor=100, idempotency_key="  ")):
    try:
        PaymentRequest(**bad)
        raise AssertionError(f"لم يرفض: {bad}")
    except ValueError:
        pass
assert new_idempotency_key() != new_idempotency_key()
ok("K1) amount_minor=int مُvalidated · ترتيب Dataclass إلزامي←افتراضي · "
   "رفض bool/float/0/مفتاح فارغ")

# ===== K2) السجل — stubs غير متاحة =====
info = pt.registry.get("simulator")
assert info.available and info.production_safe is False
for aid in ("ingenico", "verifone", "pax"):
    i = pt.registry.get(aid)
    assert i.available is False and i.docs_required is True, (aid, i)
    try:
        pt.registry.create(aid)
        raise AssertionError(f"{aid} أُنشئ رغم عدم توفره!")
    except AdapterNotAvailableError:
        pass
try:
    pt.registry.create("no-such-device")
    raise AssertionError("جهاز غير مسجَّل أُنشئ!")
except AdapterNotAvailableError:
    pass
try:
    pt.registry.register("simulator", "مكرر")
    raise AssertionError("تسجيل مكرر مقبول!")
except ValueError:
    pass
pt.registry.register("tmp_dev", "جهاز مؤقت")
assert pt.registry.is_available("tmp_dev")
pt.registry.unregister("tmp_dev")
assert not pt.registry.is_available("tmp_dev")
# محاولة إنشاء stub مباشرة → يرفع مع رسالته الواضحة (لا بروتوكول)
try:
    pt.adapters.IngenicoAdapter()
    raise AssertionError("stub قابل للإنشاء!")
except AdapterNotAvailableError as e:
    assert "الوثائق الرسمية" in str(e)
ok("K2) registry: simulator متاح/غير إنتاجي · ingnico/verifone/pax "
   "available=False بلا إنشاء · رسالة الوثائق الرسمية واضحة")

# ===== K3) حماية الإنتاج =====
try:
    TerminalManager(SimulatorAdapter())
    raise AssertionError("المحاكي مقبول في الإنتاج!")
except AdapterNotAvailableError:
    pass
try:
    TerminalManager.from_registry("simulator")
    raise AssertionError("المحاكي مقبول عبر السجل في الإنتاج!")
except AdapterNotAvailableError:
    pass
m0 = TerminalManager(SimulatorAdapter(), allow_non_production=True)
m0b = TerminalManager.from_registry("simulator", allow_non_production=True)
assert m0.adapter.adapter_id == "simulator" == m0b.adapter.adapter_id
ok("K3) Simulator مرفوض افتراضياً في وضع الإنتاج · مقبول بـ"
   "allow_non_production فقط")


def make(behavior="approve", **kw):
    sim = SimulatorAdapter(behavior=behavior, **kw)
    mgr = TerminalManager(sim, allow_non_production=True)
    return sim, mgr


# ===== K4) Idempotency =====
sim, mgr = make()
r1 = PaymentRequest(amount_minor=9900, idempotency_key="idem-1",
                    local_ref="INV-TEST-1")
s1 = mgr.purchase(r1)
assert s1.status is PaymentStatus.APPROVED, s1.message
assert s1.sent and s1.attempt_count == 1
assert sim.charge_count == 1 and sim.attempt_counts["idem-1"] == 1
s2 = mgr.purchase(r1)                    # إعادة تقديم نفس الطلب
assert s2 is s1 and s2.replay_count == 1
assert sim.attempt_counts["idem-1"] == 1, "الجهاز استُدعي مرتين!"
assert sim.charge_count == 1, "خصم مزدوج!"
# طلب مختلف بنفس المفتاح → رفض صريح
try:
    mgr.purchase(PaymentRequest(amount_minor=100, idempotency_key="idem-1"))
    raise AssertionError("مفتاح أُعيد لطلب مختلف!")
except PaymentError as e:
    assert "طلب مختلف" in str(e)
ok("K4a) إعادة تقديم نفس المفتاح: بلا استدعاء جهاز · خصم واحد · "
   "مفتاح لطلب مختلف مرفوض")

# ===== K6/4b) timeout_after_approve: الاستعلام يُحوّل دون إعادة خصم =====
sim, mgr = make("timeout_after_approve")
r = PaymentRequest(amount_minor=5000, idempotency_key="tmt-1")
s = mgr.purchase(r)
assert s.status is PaymentStatus.UNKNOWN, s.status   # نتيجة مجهولة — لا APPROVED
assert s.sent and s.attempt_count == 1 and s.reconciliation_required
assert sim.charge_count == 1                            # خُصم فعلاً داخل الجهاز
try:
    mgr.purchase(r)
    raise AssertionError("إعادة إرسال بعد Timeout مقبولة!")
except RetryRequiresQueryError:
    pass
assert sim.attempt_counts["tmt-1"] == 1, "إعادة بعد Timeout وصلت للجهاز!"
s = mgr.query("tmt-1")
assert s.status is PaymentStatus.APPROVED, s.status
assert s.result.from_query and s.query_count == 1
assert sim.attempt_counts["tmt-1"] == 1 and sim.charge_count == 1, \
    "الاستعلام تسبب في خصم إضافي!"
s = mgr.purchase(r)                     # بعد النهائي → replay فقط
assert s.replay_count == 1 and sim.attempt_counts["tmt-1"] == 1
ok("K4b) Timeout: لا إعادة بلا استعلام · الاستعلام أعاد APPROVED "
   "بلا خصم ثانٍ (Idempotency حقيقية)")

# ===== K6c) فشل قبل الإرسال → إعادة مسموحة =====
sim, mgr = make(connect_fail=True)
r = PaymentRequest(amount_minor=700, idempotency_key="pre-1")
s = mgr.purchase(r)
assert s.status is PaymentStatus.ERROR and s.sent is False
assert s.retryable is True and s.attempt_count == 0
sim.connect_fail = False
s = mgr.purchase(r)                     # إعادة مسموحة — لم يصل أي بايت
assert s.status is PaymentStatus.APPROVED and s.attempt_count == 1
assert sim.charge_count == 1 and sim.attempt_counts["pre-1"] == 1
ok("K6c) فشل قبل الإرسال (sent=False): إعادة بنفس المفتاح مسموحة "
   "وخصم واحد فقط")

# ===== K6d) انقطاع أثناء العملية → لا إعادة · استعلام · قرار يدوي =====
sim, mgr = make("drop")
r = PaymentRequest(amount_minor=300, idempotency_key="drop-1")
s = mgr.purchase(r)
assert s.status is PaymentStatus.UNKNOWN and s.sent is True
assert s.reconciliation_required and s.attempt_count == 1
try:
    mgr.purchase(r)
    raise AssertionError("إعادة بعد انقطاع مقبولة!")
except RetryRequiresQueryError:
    pass
assert sim.attempt_counts["drop-1"] == 1
s = mgr.query("drop-1")                 # مفتاح مجهول عند الجهاز → بلا تغيير
assert s.status is PaymentStatus.UNKNOWN and s.query_count == 1
# تصحيح1: لا CANCELLED بمجرد القرار على مجهولة
try:
    mgr.resolve_manual("drop-1", PaymentStatus.CANCELLED)
    raise AssertionError("تحويل مجهول إلى CANCELLED مقبول!")
except ValueError:
    pass
s = mgr.resolve_manual("drop-1")        # UNKNOWN → علامة تسوية، لا حسم
assert s.status is PaymentStatus.UNKNOWN and s.reconciliation_required
assert s.is_final is False
try:
    mgr.purchase(r)                     # ما زالت محتملة الإرسال → ممنوع
    raise AssertionError("إعادة بعد التسوية مقبولة!")
except RetryRequiresQueryError:
    pass
assert sim.attempt_counts["drop-1"] == 1
ok("K6d) انقطاع أثناء العملية: UNKNOWN+تسوية · ممنوع إعادة · "
   "رفض CANCELLED بالقرار · لا خصم إضافي")

# ===== K4c) استعلام غير مدعوم → قرار يدوي إجباري =====
sim, mgr = make("timeout", support_query=False)
r = PaymentRequest(amount_minor=250, idempotency_key="noq-1")
s = mgr.purchase(r)
assert s.status is PaymentStatus.UNKNOWN
try:
    mgr.query("noq-1")
    raise AssertionError("استعلام بلا دعم مقبول!")
except UnsupportedOperationError:
    pass
assert mgr.get("noq-1").reconciliation_required is True
try:
    mgr.purchase(r)
    raise AssertionError("إعادة بلا استعلام مقبولة!")
except RetryRequiresQueryError:
    pass
try:
    mgr.resolve_manual("noq-1", PaymentStatus.APPROVED)
    raise AssertionError("قبول يدوي في المرحلة1 مقبول!")
except ValueError as e:
    assert "manual.py" in str(e)
# تصحيح1: مجهولة النتيجة → CANCELLED بمجرد القرار = مرفوض
try:
    mgr.resolve_manual("noq-1", PaymentStatus.CANCELLED)
    raise AssertionError("تحويل مجهول إلى CANCELLED مقبول!")
except ValueError as e:
    assert "تسوية" in str(e) or "CANCELLED" in str(e)
s = mgr.resolve_manual("noq-1")        # الافتراضي UNKNOWN → علامة تسوية
assert s.status is PaymentStatus.UNKNOWN and s.reconciliation_required
assert s.is_final is False
assert sim.attempt_counts["noq-1"] == 1
ok("K4c) استعلام غير مدعوم → تسوية إجبارية · رفض إعادة · رفض قبول يدوي · "
   "رفض تحويل مجهول إلى CANCELLED (تصحيح1)")

# ===== K5) التزامن =====
sim, mgr = make(latency_s=0.3)
barrier = threading.Barrier(2)
out = {}


def worker(i):
    barrier.wait()
    try:
        out[i] = mgr.purchase(
            PaymentRequest(amount_minor=1000, idempotency_key=f"cc-{i}"))
    except ConcurrencyError as e:
        out[i] = e


threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
for t in threads:
    t.start()
for t in threads:
    t.join(timeout=10)
sessions = [v for v in out.values() if isinstance(v, pt.PaymentSession)]
errors = [v for v in out.values() if isinstance(v, ConcurrencyError)]
assert len(sessions) == 1 and len(errors) == 1, (sessions, errors)
assert sessions[0].status is PaymentStatus.APPROVED
assert sim.charge_count == 1 and sim.max_concurrent == 1
ok("K5a) مفتاحان متزامنان: واحدة نجحت + ConcurrencyError · خصم واحد "
   "· لا تزامن على الجهاز (max_concurrent=1)")

sim, mgr = make(latency_s=0.3)
barrier2 = threading.Barrier(5)
out2 = {}
key_same = "same-key"


def worker_same(i):
    barrier2.wait()
    try:
        out2[i] = mgr.purchase(
            PaymentRequest(amount_minor=1000, idempotency_key=key_same))
    except ConcurrencyError as e:
        out2[i] = e


threads = [threading.Thread(target=worker_same, args=(i,)) for i in range(5)]
for t in threads:
    t.start()
for t in threads:
    t.join(timeout=10)
final = mgr.get(key_same)
assert final is not None and final.status is PaymentStatus.APPROVED
assert sim.charge_count == 1, f"خصم مزدوج تحت التزامن: {sim.charge_count}"
assert sim.attempt_counts[key_same] == 1, sim.attempt_counts
for v in out2.values():
    if isinstance(v, pt.PaymentSession):
        assert v.status is PaymentStatus.APPROVED
    else:
        assert isinstance(v, ConcurrencyError)
ok("K5b)5 خيوط بنفس المفتاح: خصم واحد · استدعاء جهاز واحد · "
   "البقية ConcurrencyError أو replay معتمد")

# ===== K7/K8) حالات وسلوكيات المحاكي =====
sim, mgr = make("decline")
s = mgr.purchase(PaymentRequest(amount_minor=10, idempotency_key="dec-1"))
assert s.status is PaymentStatus.DECLINED and s.is_final
sim, mgr = make("error")
s = mgr.purchase(PaymentRequest(amount_minor=10, idempotency_key="err-1"))
assert s.status is PaymentStatus.UNKNOWN and "نتيجة مجهولة" in s.message
assert s.reconciliation_required
try:
    SimulatorAdapter(behavior="nope")
    raise AssertionError("سلوك مجهول مقبول!")
except ValueError:
    pass
# حالات نهائية غير قابلة للتعديل + query على منتهٍ بلا استدعاء
sim, mgr = make()
r = PaymentRequest(amount_minor=10, idempotency_key="fin-1")
mgr.purchase(r)
q = mgr.query("fin-1")
assert q.status is PaymentStatus.APPROVED and q.query_count == 0
assert pt.FINAL_STATES == frozenset({PaymentStatus.APPROVED,
                                     PaymentStatus.DECLINED,
                                     PaymentStatus.CANCELLED})
assert pt.NON_FINAL_STATES == frozenset({PaymentStatus.PENDING,
                                         PaymentStatus.TIMEOUT,
                                         PaymentStatus.ERROR,
                                         PaymentStatus.UNKNOWN})
assert PaymentStatus.UNKNOWN.value == "unknown"
try:
    mgr.resolve_manual("missing-key")
    raise AssertionError("مفتاح مفقود مقبول!")
except PaymentError:
    pass
ok("K7/K8) DECLINED/UNKNOWN سليمان · حالات نهائية مُحميّة · "
   "query على منتهٍ بلا استدعاء · مجموعتا الحالات معلَنة")

# K7b) إلغاء مؤكد = فقط بإثبات عدم الإرسال (sent=False)
sim, mgr = make(connect_fail=True)
r = PaymentRequest(amount_minor=5, idempotency_key="nc-1")
s = mgr.purchase(r)
assert s.status is PaymentStatus.ERROR and s.sent is False
s = mgr.resolve_manual("nc-1", PaymentStatus.CANCELLED,
                       "إلغاء مؤكد — أُثبت عدم الإرسال")
assert s.status is PaymentStatus.CANCELLED and s.is_final and s.confirmed_at
ok("K7b) CANCELLED المؤكد متاح فقط مع إثبات عدم الإرسال (sent=False)")

# K7c) TIMEOUT/ERROR كحالة مُعادَلة من تصريح الجهاز (لا استنتاج)
class _DeclaringAdapter(pt.BaseTerminalAdapter):
    adapter_id = "declaring"
    display_name = "مُصرِّح"
    production_safe = True
    capabilities = pt.Capabilities(query_status=True)

    def __init__(self):
        self._c = False

    def connect(self):
        self._c = True

    def disconnect(self):
        self._c = False

    def is_connected(self):
        return self._c

    def purchase(self, request):
        return PaymentResult(status=PaymentStatus.TIMEOUT,
                             message="الجهاز: لم تُعالج")

    def query_status(self, key):
        return PaymentResult(status=PaymentStatus.DECLINED,
                             from_query=True, message="لم تُعالج")


mgr = TerminalManager(_DeclaringAdapter())
r = PaymentRequest(amount_minor=5, idempotency_key="dec-tmt")
s = mgr.purchase(r)
assert s.status is PaymentStatus.TIMEOUT and s.sent
try:
    mgr.purchase(r)
    raise AssertionError("إعادة بعد TIMEOUT مقبول!")
except RetryRequiresQueryError:
    pass
s = mgr.query("dec-tmt")
assert s.status is PaymentStatus.DECLINED and s.confirmed_at
ok("K7c) تصريح الجهاز TIMEOUT كحالة مُعادَلة · منع إعادة · "
   "الاستعلام يحسم إلى DECLINED نهائياً")

# ===== K9) طبقات النقل =====
srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", 0))
srv.listen(1)
port = srv.getsockname()[1]


def echo_server():
    conn, _ = srv.accept()
    try:
        data = conn.recv(1024)
        if data:
            conn.sendall(data)
    finally:
        conn.close()


th = threading.Thread(target=echo_server, daemon=True)
th.start()
t = TcpTransport("127.0.0.1", port, connect_timeout=3, rw_timeout=3)
try:
    t.send(b"x")            # قبل الفتح
    raise AssertionError("إرسال قبل الفتح مقبول!")
except ConnectionFailedError:
    pass
t.open()
assert t.is_open()
t.send(b"ping-ALASIL")
assert t.recv() == b"ping-ALASIL"
th.join(timeout=5)
try:
    t.recv(timeout=2)       # الطرف الآخر أغلق
    raise AssertionError("استقبال بعد إغلاق الطرف مقبول!")
except TransportError:
    pass
t.close()
assert not t.is_open()
srv.close()
ok("K9a) TcpTransport: إرسال/استقبال صدى · قبل الفتح يُرفض · "
   "انقطاع الطرف الآخر → TransportError")

lb = LoopbackTransport(echo=True)
lb.open()
lb.send(b"abc")
assert lb.recv() == b"abc"
lb.closed_by_peer = True
try:
    lb.send(b"z")
    raise AssertionError("إرسال بعد انقطاع الحلقة مقبول!")
except TransportError:
    pass
lb.close()
try:
    lb.recv()
    raise AssertionError("استقبال والحلقة مغلقة مقبول!")
except ConnectionFailedError:
    pass
ok("K9b) LoopbackTransport: صدى + انقطاع الطرف + غلق آمن")

if importlib.util.find_spec("serial") is None:
    try:
        SerialTransport("COM1").open()
        raise AssertionError("Serial بلا pyserial مقبول!")
    except PaymentError as e:
        assert "pyserial" in str(e)
    ok("K9c) SerialTransport بلا pyserial → PaymentError واضح "
       "(بلا تبعيات خارجية)")
else:
    print("SKIP: pyserial مثبت — تم تخطي فحص الغياب")
if importlib.util.find_spec("usb") is None:
    try:
        UsbTransport(0x1234, 0x5678).open()
        raise AssertionError("USB بلا pyusb مقبول!")
    except PaymentError as e:
        assert "pyusb" in str(e)
    ok("K9d) UsbTransport بلا pyusb → PaymentError واضح")
else:
    print("SKIP: pyusb مثبت — تم تخطي فحص الغياب")

# ===== نظافة الاستيراد: لا Qt ولا database =====
assert "PySide6" not in sys.modules and "database" not in sys.modules, \
    "payment_terminal دخل Qt أو database!"
ok("K10) النواة بلا Qt ولا database في sys.modules")

print("ALL OK")
