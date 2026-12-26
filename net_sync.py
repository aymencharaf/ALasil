# -*- coding: utf-8 -*-
"""ربط جهازين: خادم + عميل عبر الشبكة المحلية (§10).

المراجعة الأمنية (§10) — ما يُطبَّق هنا:
· كلمة سر الشبكة: **بلا افتراضي ضعيف** — وضع الخادم يشترط8 أحرف على الأقل
· المصادقة: **تحدٍّ + HMAC-SHA256 (nonce أحادي الاستخدام)** بدل كلمة سر
  ثابتة قابلة للتسجيل (منع Replay) — لا كلمة سر تمر في الطلب أبداً
· Rate Limiting:10 محاولات فاشلة/دقيقة للعنوان →429 (قفل مؤقت)
· أحجام الطلبات: سقف2MB للجسم (413) — بلا قراءة بلا حد
· التحقق من المدخلات: allowlist + BLOCK + isidentifier (كما كان) + مفاتيح
  get_setting الحساسة (net_password/scan_token…) ممنوعة عن RPC
· صلاحيات RPC: قائمة صريحة — لا استدعاء عابر للدوال
· التخزين: كلمة السر في إعدادات محلية (DB محلي مشفَّر بـ OS لا يتوفر) —
  المُعاد إرساله HMAC فقط · TLS: لا يُفرض هنا (شبكة محلية موثوقة) —
  مُوثَّق في SECURITY_REVIEW: على الشبكات غير الموثوقة يُفضَّل VPN/TLS
· الأسرار لا تُسجَّل (log_message صامت) — والفحص يمنع get_setting للحِزم

التوافق: كلا الطرفين من هذا المستودع (لا نسخة منشورة) — بروتوكول موحّد.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler
from http_security import BoundedHTTPServer
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

import database as db

PORT_DEFAULT = 9876
MAX_BODY = 2 * 1024 * 1024        # سقف2MB للطلب (§10 أحجام الطلبات)
AUTH_FAIL_LIMIT = 10               # محاولات فاشلة قبل القفل المؤقت
AUTH_FAIL_WINDOW = 60.0            # خلال60 ثانية
NONCE_TTL = 60.0                  # صلاحية التحدّي60 ثانية (مرة واحدة)
MIN_PASSWORD_LEN = 8               # الحد الأدنى لكلمة سر الشبكة

_server = None
_thread = None
_client = {"on": False, "host": "", "port": PORT_DEFAULT, "password": ""}

# حالة الخادم في الذاكرة (لا أسرار على القرص)
_nonces: dict[str, float] = {}
_nonces_lock = threading.Lock()
_auth_fails: dict[str, list] = {}   # ip -> [window_start, count]
_auth_lock = threading.Lock()

ALLOWED_RPC = {
    "fetch_categories", "fetch_products", "find_by_barcode", "save_sale",
    "sales_today", "recent_sales", "all_products", "upsert_product", "delete_product",
    "get_sale_by_invoice", "last_sale", "tax_rate",
    "upsert_category", "delete_category", "return_sale", "save_hold", "list_holds",
    "pop_hold", "report_overview", "list_customers", "get_customer", "upsert_customer",
    "add_debt", "pay_debt", "customer_ledger", "list_specs", "get_spec", "upsert_spec",
    "list_units", "list_suppliers", "upsert_supplier", "add_supplier_pay",
    "list_purchases", "save_purchase", "list_expenses", "add_expense",
    "open_session", "current_session", "cash_move", "close_session", "list_sessions",
    "list_cash_moves", "stock_adjust", "list_stock_moves", "low_stock", "profit_report",
    "get_setting",
}
BLOCK = {"get_conn", "q", "init_db", "ensure_erp", "ensure", "authenticate_user",
         "upsert_user", "deactivate_user", "set_user_password", "set_setting",
         "restore_db", "clear_demo_data", "apply_business_type", "set_current_user",
         "audit_event", "backup_db"}

# مفاتيح get_setting ممنوعة عن RPC (لا تسريب أسرار عبر الشبكة)
SENSITIVE_GET_KEYS = {"net_password", "net_host", "net_port", "net_mode",
                      "net_token", "scan_token"}


def _hash(pw: str) -> str:
    """بصمة كلمة السر للتخزين المحلي فقط (لا تُرسل أبداً)."""
    return hashlib.sha256(("alasil-net|" + (pw or "")).encode("utf-8")).hexdigest()


def password() -> str:
    return str(db.get_setting("net_password", "") or "")


def password_ok() -> bool:
    """كلمة سر قوية مُعدّة (§10: بلا افتراضي123456)."""
    return len(password()) >= MIN_PASSWORD_LEN


def mode() -> str:
    return str(db.get_setting("net_mode", "local") or "local")  # local|server|client


def is_client() -> bool:
    return mode() == "client"


def configure_client():
    _client["on"] = is_client()
    _client["host"] = db.get_setting("net_host", "192.168.1.10")
    try:
        _client["port"] = int(db.get_setting("net_port", str(PORT_DEFAULT)))
    except ValueError:
        _client["port"] = PORT_DEFAULT
    _client["password"] = password()


def _mac(pw: str, nonce: str) -> str:
    """HMAC-SHA256 كلمة السر على التحدّي — لا إعادة استخدام ممكنة."""
    return hmac.new((pw or "").encode("utf-8"), nonce.encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _issue_nonce() -> str:
    nonce = secrets.token_urlsafe(24)
    now = time.time()
    with _nonces_lock:
        # تنظيف المنتهية + سقف الحفظ بإزالة الأقدم أولاً
        # (مسح الكل كان يفقد تحديات مشروعة عند فيض — إصلاح موجَّه §10.5)
        dead = [k for k, t in _nonces.items() if now - t > NONCE_TTL]
        for k in dead:
            _nonces.pop(k, None)
        while len(_nonces) >= 1000:
            _nonces.pop(next(iter(_nonces)), None)  # الأقدم (ترتيب الإدراج)
        _nonces[nonce] = now
    return nonce


def _consume_nonce(nonce: str) -> bool:
    now = time.time()
    with _nonces_lock:
        born = _nonces.pop(str(nonce), None)
    return born is not None and (now - born) <= NONCE_TTL


def _auth_failed(ip: str) -> bool:
    """تسجيل محاولة فاشلة — True عند تجاوز الحد (قفل مؤقت)."""
    now = time.time()
    with _auth_lock:
        rec = _auth_fails.get(ip)
        if rec is None or now - rec[0] > AUTH_FAIL_WINDOW:
            for key in [key for key, value in _auth_fails.items()
                        if now - value[0] > AUTH_FAIL_WINDOW]:
                del _auth_fails[key]
            if len(_auth_fails) >= 4096:
                return True
            _auth_fails[ip] = [now, 1]
            return False
        rec[1] += 1
        return rec[1] >= AUTH_FAIL_LIMIT


def _auth_locked(ip: str) -> bool:
    now = time.time()
    with _auth_lock:
        rec = _auth_fails.get(ip)
        return bool(rec and now - rec[0] <= AUTH_FAIL_WINDOW
                    and rec[1] >= AUTH_FAIL_LIMIT)


def _auth_reset(ip: str):
    with _auth_lock:
        _auth_fails.pop(ip, None)


def rpc(fn: str, args=None, kwargs=None):
    configure_client()
    if not password_ok():
        raise RuntimeError(
            "لم تُعيَّن كلمة سر شبكة (8 أحرف على الأقل) — الإعدادات ← الشبكة")
    # تحدٍّ أولاً (منع Replay)
    ping_url = f"http://{_client['host']}:{_client['port']}/ping"
    try:
        with urlopen(ping_url, timeout=12) as r:
            nonce = json.loads(r.read().decode("utf-8")).get("nonce") or ""
    except HTTPError as e:
        raise RuntimeError(f"رفض الخادم ({e.code})") from e
    except URLError as e:
        raise RuntimeError(
            f"تعذر الاتصال بالخادم {_client['host']}:{_client['port']} — {e.reason}"
        ) from e
    if not nonce:
        raise RuntimeError("الخادم لم يقدّم تحدّياً صالحاً")
    payload = json.dumps({
        "fn": fn,
        "args": args or [],
        "kwargs": kwargs or {},
        "nonce": nonce,
        "mac": _mac(_client["password"], nonce),
    }).encode("utf-8")
    url = f"http://{_client['host']}:{_client['port']}/rpc"
    req = Request(url, data=payload,
                  headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=12) as r:
            data = json.loads(r.read().decode("utf-8"))
    except HTTPError as e:
        raise RuntimeError(f"رفض الخادم ({e.code})") from e
    except URLError as e:
        raise RuntimeError(
            f"تعذر الاتصال بالخادم {_client['host']}:{_client['port']} — {e.reason}"
        ) from e
    if not data.get("ok"):
        raise RuntimeError(data.get("error") or "خطأ شبكة")
    return data.get("result")


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        return  # لا سجلات (§10/§11: عدم التسريب)

    def _send(self, code, obj):
        raw = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _ip(self):
        return self.client_address[0] if self.client_address else "?"

    def do_GET(self):
        if self.path == "/ping":
            # تحدٍّ أحادي الاستخدام لكل اتصال (§10 منع Replay)
            self._send(200, {"ok": True, "app": "ALASIL", "mode": "server",
                             "nonce": _issue_nonce()})
        else:
            self._send(404, {"ok": False})

    def do_POST(self):
        if self.path != "/rpc":
            self._send(404, {"ok": False})
            return
        ip = self._ip()
        if _auth_locked(ip):
            self._send(429, {"ok": False, "error": "محاولات كثيرة — انتظر قليلاً"})
            return
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            self._send(400, {"ok": False, "error": "Invalid framing"})
            return
        # سقف الحجم قبل القراءة (§10 أحجام الطلبات)
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > MAX_BODY:
            self._send(413, {"ok": False, "error": "حجم الطلب غير مقبول"})
            return
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            self._send(400, {"ok": False, "error": "JSON"})
            return
        if not isinstance(body, dict):
            self._send(400, {"ok": False, "error": "JSON"})
            return
        # المصادقة: تحدٍّ أحادي + HMAC (لا كلمة سر في الطلب)
        if not password_ok():
            self._send(503, {"ok": False,
                             "error": "كلمة سر الشبكة غير مُعدّة على الخادم"})
            return
        nonce = body.get("nonce")
        mac = body.get("mac")
        if (not isinstance(nonce, str) or not isinstance(mac, str)
                or re.fullmatch(r"[A-Za-z0-9_-]{32}", nonce) is None
                or re.fullmatch(r"[0-9a-f]{64}", mac) is None
                or not hmac.compare_digest(mac, _mac(password(), nonce))
                or not _consume_nonce(nonce)):
            if _auth_failed(ip):
                self._send(429, {"ok": False, "error": "محاولات كثيرة — انتظر قليلاً"})
            else:
                self._send(403, {"ok": False,
                                 "error": "مصادقة غير صحيحة أو تحدٍّ منتهٍ"})
            return
        _auth_reset(ip)
        fn = str(body.get("fn") or "")
        if fn in BLOCK or fn not in ALLOWED_RPC or ".." in fn or not fn.isidentifier():
            self._send(403, {"ok": False, "error": "دالة غير مسموحة"})
            return
        args = body.get("args", [])
        kwargs = body.get("kwargs", {})
        if not isinstance(args, list) or not isinstance(kwargs, dict):
            self._send(400, {"ok": False, "error": "args/kwargs"})
            return
        # مفاتيح get_setting الحساسة ممنوعة (§10 تخزين الأسرار)
        if fn == "get_setting":
            key = None
            if args:
                key = args[0]
            elif "key" in kwargs:
                key = kwargs.get("key")
            if str(key) in SENSITIVE_GET_KEYS:
                self._send(403, {"ok": False, "error": "مفتاح حساس غير مسموح"})
                return
        func = getattr(db, fn, None)
        if not callable(func):
            self._send(404, {"ok": False, "error": "غير موجودة"})
            return
        try:
            args = body.get("args") or []
            kwargs = body.get("kwargs") or {}
            if not isinstance(args, list) or not isinstance(kwargs, dict):
                self._send(400, {"ok": False, "error": "معاملات غير صالحة"})
                return
            result = func(*args, **kwargs)
            self._send(200, {"ok": True, "result": result})
        except PermissionError:
            self._send(403, {"ok": False, "error": "Operation not permitted"})
        except Exception:
            logging.getLogger(__name__).error("LAN RPC operation failed")
            self._send(500, {"ok": False, "error": "Operation failed"})


def start_server():
    global _server, _thread
    if _thread and _thread.is_alive():
        return True, int(db.get_setting("net_port", str(PORT_DEFAULT)))
    # §10: بلا كلمة سر قوية = بلا خادم (لا افتراضي123456)
    if not password_ok():
        return False, ("عيّن كلمة سر شبكة من8 أحرف على الأقل "
                       "في الإعدادات ← الشبكة أولاً")
    port = int(db.get_setting("net_port", str(PORT_DEFAULT)) or PORT_DEFAULT)
    _server = BoundedHTTPServer(("0.0.0.0", port), Handler)
    _thread = threading.Thread(target=_server.serve_forever, daemon=True)
    _thread.start()
    return True, port


def stop_server():
    global _server, _thread
    if _server:
        _server.shutdown()
        _server.server_close()
        _server = None
    _thread = None
    with _nonces_lock:
        _nonces.clear()
    with _auth_lock:
        _auth_fails.clear()
