"""خادم محلي لجعل الهاتف قارئ باركود للكاشير."""
from __future__ import annotations

import json
import queue
import hmac
import logging
from security import valid_scan_token as valid_token
import time
import socket
import threading
from http.server import BaseHTTPRequestHandler
from http_security import BoundedHTTPServer
from urllib.parse import parse_qs, urlparse, unquote

PORT = 8765
TOKEN = ""
SCAN_QUEUE: queue.Queue[str] = queue.Queue(maxsize=200)

# حماية §11 — حالة في الذاكرة فقط (لا أسرار مكتوبة)
MAX_BODY = 8 * 1024            # سقف8KB لطلب مسح واحد
MAX_CODE_LEN = 64              # أطول باركود معقول
QUEUE_CAP = 200                # امتلاء الطابور = رفض429
DEDUPE_MS = 1200               # نفس الرمز خلال1.2ث = مكرر (منع تكرار)
RATE_LIMIT = 30                # طلبات مسح/10 ثوانٍ لكل عنوان
RATE_WINDOW = 10.0
_rate: dict[str, list] = {}    # ip -> [window_start, count]
_rate_lock = threading.Lock()
_last_code = {"code": "", "ts": 0.0}
_last_lock = threading.Lock()
_recent_codes: dict[str, float] = {}
_start_lock = threading.RLock()
_log = logging.getLogger(__name__)


class ScannerStartError(RuntimeError):
    """Safe user-facing startup failure; never contains source exception text."""


def _rate_ok(ip: str) -> bool:
    now = time.monotonic()
    with _rate_lock:
        for key in [key for key, rec in _rate.items() if now - rec[0] > RATE_WINDOW]:
            del _rate[key]
        rec = _rate.get(ip)
        if rec is None:
            if len(_rate) >= 4096:
                return False  # bounded memory, fail closed
            _rate[ip] = [now, 1]
            return True
        rec[1] += 1
        return rec[1] <= RATE_LIMIT


def _enqueue(code: str, server=None) -> str:
    """Atomic dedupe + bounded queue admission; a rejected scan can be retried."""
    now = time.monotonic()
    with _last_lock:
        if server is not None and not server.accepting:
            return "stopped"
        for key in [key for key, ts in _recent_codes.items()
                    if (now - ts) * 1000 >= DEDUPE_MS]:
            del _recent_codes[key]
        if code in _recent_codes:
            return "duplicate"
        if len(_recent_codes) >= QUEUE_CAP:
            return "full"
        try:
            SCAN_QUEUE.put_nowait(code)
        except queue.Full:
            return "full"
        _recent_codes[code] = now
        _last_code.update(code=code, ts=now)
        return "accepted"


SCAN_HTML = r"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1"/>
<title>ALASIL — قارئ باركود</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;font-family:Tahoma,sans-serif;background:#071a4a;color:#fff;text-align:center}
  h1{margin:14px 0 4px;font-size:22px}
  p{color:#9bb4e8;margin:0 16px 12px}
  #video,#view{width:100%;max-width:420px;border-radius:16px;background:#000}
  .ok{color:#4ade80;min-height:28px;font-weight:700}
  input{width:90%;max-width:360px;padding:12px;border:none;border-radius:12px;font-size:16px;margin:8px}
  button{background:#1e5cff;color:#fff;border:none;border-radius:12px;padding:12px 20px;font-weight:800;margin:6px}
  button.g{background:#22c55e}
</style>
</head>
<body>
  <h1>ALASIL POS</h1>
  <p>وجّه الكاميرا نحو الباركود — يُرسل تلقائياً للكاشير</p>
  <video id="video" playsinline autoplay muted></video>
  <canvas id="view" style="display:none"></canvas>
  <div class="ok" id="status">جاري تشغيل الكاميرا…</div>
  <div>
    <input id="manual" placeholder="أو اكتب الباركود هنا" inputmode="numeric"/>
    <br/>
    <button class="g" id="send">إرسال</button>
  </div>
<script>
const TOKEN = "TOKEN_PLACE";
const video = document.getElementById('video');
const status = document.getElementById('status');
let last = "", lastAt = 0;

async function postCode(code){
  code = (code||'').trim();
  if(!code) return;
  const now = Date.now();
  if(code === last && now-lastAt < 1500) return;
  last = code; lastAt = now;
  status.textContent = 'تم الإرسال: ' + code;
  try{
    await fetch('/scan?token='+TOKEN, {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({code})
    });
    if(navigator.vibrate) navigator.vibrate(80);
  }catch(e){ status.textContent = 'تعذر الاتصال بالكاشير'; }
}

document.getElementById('send').onclick = () => {
  postCode(document.getElementById('manual').value);
  document.getElementById('manual').value='';
};
document.getElementById('manual').addEventListener('keydown', e=>{
  if(e.key==='Enter') document.getElementById('send').click();
});

async function start(){
  try{
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' } }, audio:false
    });
    video.srcObject = stream;
    await video.play();
    status.textContent = 'الكاميرا جاهزة — امسح المنتج';
    if('BarcodeDetector' in window){
      const det = new BarcodeDetector({formats:['ean_13','ean_8','code_128','code_39','upc_a','upc_e','qr_code']});
      const loop = async () => {
        try{
          const codes = await det.detect(video);
          if(codes && codes[0]) postCode(codes[0].rawValue);
        }catch(_){}
        requestAnimationFrame(loop);
      };
      loop();
    } else {
      status.textContent = 'المتصفح لا يدعم القراءة التلقائية. اكتب الباركود أو استخدم Chrome على أندرويد.';
    }
  }catch(e){
    status.textContent = 'اسمح للكاميرا من إعدادات المتصفح. إن لم تعمل: اكتب الباركود يدوياً.';
  }
}
start();
</script>
</body></html>
"""


def lan_ip() -> str:
    ip = "127.0.0.1"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
    except OSError:
        pass
    return ip


def scan_url() -> str:
    with _start_lock:
        if not _server or not _thread or not _thread.is_alive():
            raise ScannerStartError("خادم المسح غير جاهز — أعد المحاولة من شاشة المسح")
        return f"http://{lan_ip()}:{_server.server_port}/?t={_server.scan_token}"


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)  # bound partial-body/header reads

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, fmt, *args):
        return

    def _ok(self, body: bytes, ctype="text/html; charset=utf-8"):
        # بلا Access-Control-Allow-Origin: كل التدفقات same-origin
        # (الصفحة تُخدم من هذا الخادم) — منع أي موقع خارجي قراءة الردود.
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if urlparse(self.path).path.startswith("/i/"):
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                             "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        # same-origin فقط — لا حاجة لتمكين CORS عابر للمواقع
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _token_ok(self, key="t") -> bool:
        qs = parse_qs(urlparse(self.path).query, keep_blank_values=True)
        values = qs.get(key, [])
        expected = self.server.scan_token
        return (len(values) == 1 and valid_token(values[0])
                and hmac.compare_digest(values[0], expected))

    def _request_allowed(self):
        ip = self.client_address[0] if self.client_address else "?"
        if not _rate_ok(ip):
            self.send_error(429)
            return False
        return True

    def do_GET(self):
        if not self._request_allowed():
            return
        path = urlparse(self.path).path
        if path in ("/", "/scan.html"):
            # §11 حماية رمز المسح: بلا ?t= صحيح = لا يُسلَّم الرمز
            if not self._token_ok():
                body = ("<!DOCTYPE html><html lang='ar' dir='rtl'><body "
                        "style='font-family:Tahoma;background:#071a4a;color:#fff;"
                        "text-align:center;padding:40px'>"
                        "<h2>رابط غير مكتمل</h2>"
                        "<p>افتح الرابط من شاشة الكاشير (يحمل الرمز).</p>"
                        "</body></html>")
                self._ok(body.encode("utf-8"))
                return
            html = SCAN_HTML.replace("TOKEN_PLACE", self.server.scan_token)
            self._ok(html.encode("utf-8"))
        elif path == "/ping":
            self._ok(b'{"ok":true}', "application/json")
        elif path.startswith("/i/"):
            # عرض الفاتورة = بيانات حساسة على الشبكة — الرمز مطلوب
            if not self._token_ok():
                self.send_error(403)
                return
            inv = unquote(path[3:])
            if not inv or len(inv) > 128 or any(ord(c) < 32 or ord(c) == 127 for c in inv):
                self.send_error(400)
                return
            try:
                import database as db
                import receipt as receipt_mod
                sale, items = db.get_sale_by_invoice(inv)
                if not sale:
                    self.send_error(404)
                    return
                cashier = "ALASIL"
                try:
                    u = db.get_user(sale.get("user_id"))
                    if u:
                        cashier = u.get("display_name") or cashier
                except Exception:
                    pass
                tpl = db.get_setting("invoice_template", "teal") or "teal"
                html = receipt_mod.receipt_html(sale, items, cashier, "ar", tpl)
                self._ok(html.encode("utf-8"))
            except Exception:
                _log.error("Scanner invoice rendering failed")
                self.send_error(500, "Invoice unavailable")
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._request_allowed():
            return
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        if u.path != "/scan":
            self.send_error(404)
            return
        if not self._token_ok("token"):
            self.send_error(403)
            return
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            self.send_error(400)
            return
        # سقف حجم الطلب قبل القراءة (§11 حدود حجم الطلبات)
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > MAX_BODY:
            self.send_error(413)
            return
        try:
            raw = self.rfile.read(n)
        except (TimeoutError, OSError):
            self.send_error(408)
            return
        if len(raw) != n:
            self.send_error(400)
            return
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_error(400)
            return
        if not isinstance(data, dict):
            self.send_error(400)
            return
        code = data.get("code") or data.get("barcode") or ""
        if not isinstance(code, str) or any(ord(c) < 32 or ord(c) == 127 for c in code):
            self.send_error(400)
            return
        code = code.strip()
        # التحقق من المدخلات: طول + بلا محارف تحكم (§10 التحقق من المدخلات)
        if not code or len(code) > MAX_CODE_LEN \
                or any(ord(c) < 32 or ord(c) == 127 for c in code):
            self.send_error(400)
            return
        result = _enqueue(code, self.server)
        if result == "duplicate":
            self._ok(b'{"ok":true,"dup":true}', "application/json")
        elif result == "full":
            self.send_error(429)
        elif result == "stopped":
            self.send_error(503)
        else:
            self._ok(b'{"ok":true}', "application/json")


_server = None
_thread = None


def start():
    global _server, _thread, TOKEN
    with _start_lock:
        # Never refresh/rotate a credential while its server is live.
        if _thread and _thread.is_alive():
            return scan_url()
        TOKEN = ""
        try:
            import database as db
            token = db.scan_token()
        except Exception:
            _log.error("Scanner initialization failed: token source unavailable")
            raise ScannerStartError("تعذر تشغيل الماسح: تعذر تحميل رمز المسح الآمن") from None
        if not valid_token(token):
            _log.error("Scanner initialization failed: invalid token configuration")
            raise ScannerStartError("تعذر تشغيل الماسح: رمز المسح الآمن غير صالح")
        server = None
        try:
            # LAN + USB tethering require all interfaces. Every sensitive route
            # authenticates with this immutable per-server credential.
            server = BoundedHTTPServer(("0.0.0.0", PORT), Handler)
            server.scan_token = token
            server.accepting = True
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
        except Exception:
            if server:
                server.server_close()
            _log.error("Scanner initialization failed: listener unavailable")
            raise ScannerStartError("تعذر تشغيل الماسح: منفذ المسح غير متاح") from None
        _server, _thread, TOKEN = server, thread, token
        return scan_url()


def stop():
    global _server, _thread, TOKEN
    with _start_lock:
        if _server:
            with _last_lock:
                _server.accepting = False
            _server.shutdown()
            _server.server_close()
        if _thread:
            _thread.join(timeout=6)
        _server = _thread = None
        TOKEN = ""
        poll_codes()
        with _last_lock:
            _recent_codes.clear()
            _last_code.update(code="", ts=0.0)
        with _rate_lock:
            _rate.clear()


def adb_available():
    import shutil
    return shutil.which("adb") is not None


def adb_devices():
    import subprocess
    if not adb_available():
        return []
    try:
        out = subprocess.check_output(["adb", "devices"], text=True, timeout=8)
    except Exception:
        return []
    lines = [ln.strip() for ln in out.splitlines()[1:] if ln.strip()]
    return [ln for ln in lines if "device" in ln and "offline" not in ln]


def adb_reverse():
    """يربط منفذ الهاتف 8765 بمنفذ البرنامج عبر USB (ADB)."""
    import subprocess
    try:
        url = scan_url()
    except ScannerStartError:
        return False, "خادم المسح غير جاهز"
    if not adb_available():
        return False, "ADB غير مثبت. ثبّت Android Platform Tools ثم أعد المحاولة."
    devs = adb_devices()
    if not devs:
        return False, "لا يوجد هاتف. فعّل تصحيح USB واقبل الرسالة على الهاتف."
    try:
        active_port = urlparse(url).port
        subprocess.check_output(
            ["adb", "reverse", f"tcp:{active_port}", f"tcp:{active_port}"],
            text=True, timeout=8,
        )
    except Exception:
        _log.error("Scanner ADB reverse failed")
        return False, "فشل ربط ADB — افحص اتصال الهاتف وتصريح USB"
    parts = urlparse(url)
    return True, parts._replace(netloc=f"127.0.0.1:{parts.port}").geturl()


def usb_tether_ips():
    """عناوين شائعة عند تفعيل مشاركة الإنترنت عبر USB."""
    ips = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip.startswith(("192.168.42.", "192.168.43.", "192.168.137.", "192.168.0.", "192.168.1.")):
                if ip not in ips:
                    ips.append(ip)
    except OSError:
        pass
    return ips


def poll_codes():
    out = []
    while True:
        try:
            out.append(SCAN_QUEUE.get_nowait())
        except queue.Empty:
            break
    return out
