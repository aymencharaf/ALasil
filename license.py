"""ALASIL activation — trial period + static activation key.

- البرنامج يفتح بدون تفعيل لمدة TRIAL_DAYS أيام من أول تشغيل.
- بعد انتهاء الفترة: صفحة التفعيل (للمدير) — إدخال الكود الثابت.
- التفعيل متوفر أيضاً من شاشة الإعدادات (تفعيل مبكر).
- بدون مفاتيح ولا توقيع رقمي: كود واحد ثابت لكل النسخ.
"""
import json
import os
import uuid
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "ALASIL"
LICENSE_FILE = APP_DIR / "license.json"

TRIAL_DAYS = 3

# كود التفعيل الثابت — يُسلَّم للعميل مرة واحدة ويفتح النسخة نهائياً.
# تغييره يُبطل أي تفعيلات قديمة (لم تُوزَّع أي نسخة بالكود السابق).
ACTIVATION_KEY = "AL3-3BV6-NU7P-9P77"


def machine_id():
    """معرّف الجهاز (للعرض فقط في ERP — لم يعد شرط تفعيل)."""
    raw = f"{uuid.getnode()}|{Path.home()}"
    import hashlib
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16].upper()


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
    return max(0, TRIAL_DAYS - used)


def trial_expired():
    return trial_days_left() <= 0


def is_activated():
    return bool(_load_state().get("activated"))


def activation_required():
    """صفحة التفعيل تظهر فقط عند انتهاء الفترة دون تفعيل."""
    return (not is_activated()) and trial_expired()


def activation_status():
    """حالة كاملة لعرضها في الإعدادات."""
    state = _load_state()
    activated = bool(state.get("activated"))
    days_left = trial_days_left()
    return {
        "activated": activated,
        "activated_at": str(state.get("activated_at") or ""),
        "days_left": days_left,
        "first_run": str(state.get("first_run") or ""),
        "trial": (not activated) and days_left > 0,
        "expired": (not activated) and days_left <= 0,
    }


def activate(key):
    """تفعيل دائم بمطابقة الكود الثابت (غير حساس لحالة الأحرف)."""
    entered = (key or "").strip()
    if not entered:
        return False, "أدخل كود التفعيل"
    if entered.upper() != ACTIVATION_KEY.upper():
        return False, "كود التفعيل غير صحيح"

    state = _load_state()
    state["activated"] = True
    state["activated_at"] = date.today().isoformat()
    _save_state(state)
    return True, "تم التفعيل الدائم — البرنامج مفتوح بالكامل"
