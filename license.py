"""ALASIL activation — signed AL2 license tokens (Ed25519).

التصميم (§4):
- التوقيع Ed25519 محلياً بالمفتاح العام فقط — لا اتصال بالإنترنت.
- صيغة الرمز: AL2.<base64url(payload)>.<base64url(signature)>
- المفتاح الخاص حصراً بأداة البائع خارج المستودع
  (المسار الافتراضي: ~/.alasil_vendor/ed25519_private.pem).
- ربط الجهاز: حقل payload.device = machine_id() ويجب أن يطابق.
- الخطط: trial (تجربة14 يوماً) · annual (سنوي) · multi_year (سنوات) · lifetime (مدى الحياة).
- الانتهاء/التالف/المعدَّل → رفض مع رسالة واضحة، والحالة تُحفظ في
  %APPDATA%/ALASIL/license.json (لا فقدان بيانات عند الانتهاء — قاعدة
  البيانات لا تقرأ الترخيص إطلاقاً).
"""
import base64
import hashlib
import json
import os
import uuid
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "ALASIL"
LICENSE_FILE = APP_DIR / "license.json"

TRIAL_DAYS = 14
FORMAT = "AL2"
PLANS = ("trial", "annual", "multi_year", "lifetime")

# المفاتيح العامة المضمَّنة (المفتاح الخاص خارج المستودع — أداة البائع).
# kid → base64url(32 bytes raw public key).
# تدوير المفاتيح: القيمة القديمة ALASIL-PRIMARY محفوظة حرفياً للتحقق
# من الرموز الصادرة سابقاً؛ الجديد ALASIL-PRIMARY-2026 للإصدارات الجديدة.
# (لا يُحذف ولا يُستبدل أي kid — التحقق من كليهما متوازٍ.)
PUBLIC_KEYS = {
    "ALASIL-PRIMARY": "2pNaBeaC6YhBXOgtWerIV1gKE4LyAMW7P0DgcOYmYdk",
    "ALASIL-PRIMARY-2026": "gWsiZGd1whkJIen8fepIP7-6qlRzksvmYq38-3-BhNk",
}


def machine_id():
    """معرّف الجهاز (لربط الرمز وعرضه في ERP)."""
    raw = f"{uuid.getnode()}|{Path.home()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16].upper()


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def verify_token(token, *, device=None, today=None):
    """يتحقق من رمز AL2 محلياً.

    يُرجع (payload, status, message):
      payload=None عند أي رفض؛ status ∈
      valid | expired | device_mismatch | bad_signature | invalid | malformed
    """
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )

    if device is None:
        device = machine_id()
    today = today or date.today()

    if not isinstance(token, str) or len(token) > 16384:
        return None, "invalid", "الرمز تالف (نوع أو طول غير صالح)"
    tok = token.strip()
    parts = tok.split(".")
    if len(parts) != 3 or parts[0] != FORMAT:
        return None, "invalid", "الرمز غير بصيغة AL2"
    _, body_b64, sig_b64 = parts
    try:
        payload_raw = _b64d(body_b64)
        signature = _b64d(sig_b64)
    except Exception:
        return None, "invalid", "الرمز تالف (ترميز غير صالح)"

    try:
        payload = json.loads(payload_raw.decode("utf-8"))
    except Exception:
        return None, "invalid", "الرمز تالف (قراءة غير صالحة)"
    if not isinstance(payload, dict):
        return None, "invalid", "الرمز تالف (محتوى غير صالح)"

    # حقول إلزامية صارمة (ناقص/معدَّل = رفض)
    required = ("fmt", "kid", "plan", "device", "issued", "expires")
    if any(k not in payload for k in required):
        return None, "malformed", "حقول الرمز ناقصة"
    if payload["fmt"] != FORMAT or payload["plan"] not in PLANS:
        return None, "malformed", "بيانات الرمز غير صالحة"

    pub_b64 = PUBLIC_KEYS.get(str(payload["kid"]))
    if not pub_b64:
        return None, "bad_signature", "مفتاح تحقق غير معروف"
    try:
        public = Ed25519PublicKey.from_public_bytes(_b64d(pub_b64))
        public.verify(signature, payload_raw)
    except InvalidSignature:
        return None, "bad_signature", "توقيع غير صالح (رمز معدَّل)"
    except Exception:
        return None, "bad_signature", "توقيع غير صالح (رمز معدَّل)"

    # التوقيع سليم — الآن الربط والانتهاء
    if str(payload["device"]) != str(device):
        return None, "device_mismatch", "الرمز مربوط بجهاز آخر"

    expires = payload["expires"]
    if expires is None:
        return payload, "valid", "مدى الحياة"
    try:
        exp_date = date.fromisoformat(str(expires))
    except Exception:
        return None, "malformed", "تاريخ انتهاء غير صالح"
    if today > exp_date:
        return payload, "expired", f"انتهى في {exp_date.isoformat()}"
    return payload, "valid", f"صالح حتى {exp_date.isoformat()}"


def _save_state(state):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    temp_file = LICENSE_FILE.with_suffix(".tmp")
    temp_file.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temp_file.replace(LICENSE_FILE)
    try:
        LICENSE_FILE.chmod(0o600)
    except OSError:
        pass  # best-effort hardening (no-op on Windows)


def _load_state():
    """يقرأ حالة التفعيل؛ يُنشئ أول تشغيل (first_run) ويحفظه فوراً."""
    state = None
    try:
        if LICENSE_FILE.exists():
            data = json.loads(LICENSE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                state = data
    except Exception:
        state = None  # ملف تالف → نبدأ حالة جديدة

    if state is None:
        state = {}

    changed = False
    if not state.get("first_run"):
        state["first_run"] = date.today().isoformat()
        changed = True
    if "activated" not in state:
        state["activated"] = False
        changed = True
    if changed:
        _save_state(state)
    return state


def trial_days_left():
    """الأيام المتبقية في الفترة التجريبية (0 عند الانتهاء)."""
    state = _load_state()
    try:
        first = date.fromisoformat(str(state.get("first_run")))
    except Exception:
        first = date.today()
    used = (date.today() - first).days
    return min(TRIAL_DAYS, max(0, TRIAL_DAYS - used))


def trial_expired():
    return trial_days_left() <= 0


def is_activated():
    """True فقط إذا كان الرمز المحفوظ صالحاً الآن (توقيع+جهاز+انتهاء)."""
    state = _load_state()
    token = state.get("token")
    if not token:
        return False  # بلا رمز صالح = غير مفعَّل
    payload, status, _ = verify_token(token)
    if status == "valid":
        # ربط جزئي: حفظ payload.devices المقبول؟ — الجهاز مطابق بالفعل
        return True
    # رمز منتهٍ/معدَّل/جهاز آخر → غير مفعَّل (البيانات لا تُمس)
    return False


def activation_required():
    """صفحة التفعيل تظهر فقط عند انتهاء الفترة دون رمز صالح."""
    return (not is_activated()) and trial_expired()


def activation_status():
    """حالة كاملة لعرضها في الإعدادات."""
    state = _load_state()
    token = state.get("token")
    payload, status, msg = (verify_token(token) if token
                            else (None, "none", "لم يُفعَّل بعد"))
    activated = (status == "valid")
    days_left = trial_days_left()
    if activated:
        plan = payload.get("plan")
        expires = payload.get("expires")
        plan_ar = {"trial": "تجربة", "annual": "سنوي",
                   "multi_year": "سنوات", "lifetime": "مدى الحياة"}.get(plan, plan)
        status_word = "مدى الحياة" if expires is None else str(expires)
        st_status = "activated"
    else:
        plan_ar = ""
        status_word = msg
        st_status = "expired" if (not token and days_left <= 0) else (
            "invalid" if token else "trial")
    return {
        "status": st_status,
        "activated": activated,
        "activated_at": str(state.get("activated_at") or ""),
        "days_left": days_left,
        "first_run": str(state.get("first_run") or ""),
        "trial": (not activated) and days_left > 0,
        "expired": (not activated) and days_left <= 0,
        "plan": plan_ar,
        "expires": status_word,
        "token_status": status if token else "none",
    }


def activate(token):
    """تفعيل برقم AL2 موقَّع: تحقق محلي كامل ثم حفظ في AppData."""
    if not isinstance(token, str) or len(token) > 16384:
        return False, "الرمز غير صحيح"
    entered = token.strip()
    if not entered:
        return False, "أدخل رمز التفعيل"

    payload, status, msg = verify_token(entered)
    if status == "expired":
        return False, f"الرمز {msg} — اطلب رمزاً جديداً"
    if status == "device_mismatch":
        return False, "الرمز مربوط بجهاز آخر"
    if status == "bad_signature":
        return False, "توقيع الرمز غير صالح"
    if status == "malformed":
        return False, msg
    if status != "valid":
        return False, "الرمز غير صحيح — تأكد من نسخه كاملاً"

    state = _load_state()
    state["activated"] = True
    state["token"] = entered
    state["activated_at"] = date.today().isoformat()
    state["plan"] = payload.get("plan")
    state["expires"] = payload.get("expires")
    _save_state(state)
    plan_ar = {"trial": "تجربة", "annual": "سنة",
               "multi_year": "سنوات", "lifetime": "مدى الحياة"}.get(
                   payload.get("plan"), "مفعَّل")
    if payload.get("expires") is None:
        return True, f"تم التفعيل — خطة {plan_ar} (مدى الحياة)"
    return True, f"تم التفعيل — خطة {plan_ar} حتى {payload['expires']}"
