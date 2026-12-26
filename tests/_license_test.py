#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Trial + AL2 signed-token activation acceptance (§4):
   - program opens WITHOUT activation:14-day trial from first run
   - expiry -> activation page condition (admin only) + settings has the UI
   - AL2 token activation (right / wrong / strip) + persistence
   - Ed25519 verification; license file tamper-safe; machine_id kept (ERP)
   - DB untouched by activation, login intact, every POS page navigates
   - security statics: no private key in code/specs, secrets gitignored
"""
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import traceback
from datetime import date, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Isolate license storage BEFORE importing license (APP_DIR is read at import).
_TMP = Path(tempfile.mkdtemp(prefix="alasil_lic_"))
os.environ["APPDATA"] = str(_TMP)

ROOT = Path(__file__).resolve().parents[1]  # repo root (this file lives in tests/)
sys.path.insert(0, str(ROOT))

errors = []


def check(cond, msg):
    if cond:
        print("ok:", msg)
    else:
        errors.append(msg)
        print("FAIL:", msg)


def sha256_file(path):
    p = Path(path)
    if not p.exists():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()


def db_snapshot(path):
    """محتوى كل الجداول منطقياً — مقارنة مستقلة عن توقيت ملفات WAL."""
    import sqlite3
    con = sqlite3.connect(str(path))
    out = {}
    for (t,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        try:
            out[t] = con.execute(
                f"SELECT * FROM '{t}' ORDER BY 1").fetchall()
        except Exception:
            out[t] = None
    con.close()
    return out


def set_first_run(days_ago):
    data = json.loads(lic.LICENSE_FILE.read_text(encoding="utf-8"))
    data["first_run"] = (date.today() - timedelta(days=days_ago)).isoformat()
    lic.LICENSE_FILE.write_text(json.dumps(data), encoding="utf-8")


def reset_state(**over):
    state = {"first_run": date.today().isoformat(), "activated": False}
    state.update(over)
    lic.LICENSE_FILE.write_text(json.dumps(state), encoding="utf-8")


try:
    # ================================================================= A. statics
    import license as lic

    src = (ROOT / "license.py").read_text(encoding="utf-8")
    check("ed25519" in src.lower() and "AL2" in src
          and "PUBLIC_KEYS" in src and "cryptography" in src,
          "license.py: Ed25519 + AL2 + public keys (§4)")
    check(not hasattr(lic, "ACTIVATION_KEY"),
          "static activation key removed (signature required)")
    check(lic.TRIAL_DAYS == 14, "trial length =14 days")
    check(not (ROOT / "license_public.txt").exists(),
          "license_public.txt removed (Ed25519 artifact)")
    check("PRIVATE KEY" not in src, "license.py contains no private key material")

    pos_spec = (ROOT / "ALASIL POS.spec").read_text(encoding="utf-8")
    check("license_private" not in pos_spec and "ALASIL ACTIV" not in pos_spec,
          "POS spec does not bundle the private key")
    check('"styles.qss"' in pos_spec and '"assets"' in pos_spec
          and '"business_types.json"' in pos_spec,
          "POS spec bundles styles/assets/business_types")

    ig = (ROOT / ".gitignore").read_text(encoding="utf-8")
    check("*.pem" in ig and "*.pass" in ig,
          "gitignore still excludes *.pem / *.pass")

    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    check("license_mod.activation_required()" in main_src,
          "main.py gates on activation_required (expiry only)")
    check("if license_mod.is_activated():" not in main_src,
          "main.py: old is_activated() startup gate removed")
    check("activate_from_settings" in main_src and "التفعيل الدائم" in main_src,
          "main.py: activation UI present in settings")
    check("الفترة التجريبية" in main_src,
          "main.py: trial status shown in settings")

    # ================================================================= B. trial lifecycle
    st = lic.activation_status()
    check(lic.LICENSE_FILE.exists(), "first run creates license.json")
    check(st["first_run"] == date.today().isoformat(), "first_run = today")
    check(st["days_left"] == 14 and st["trial"] and not st["expired"],
          "fresh trial:14 days remaining, not expired")
    check(not lic.activation_required(),
          "no activation page during trial (opens without activation)")
    check(not lic.is_activated(), "fresh state: not activated")

    set_first_run(1)
    check(lic.trial_days_left() == 13, "day1 ->13 days left")
    set_first_run(2)
    check(lic.trial_days_left() == 12, "day2 ->12 days left")
    set_first_run(14)
    check(lic.trial_days_left() == 0 and lic.trial_expired(),
          "day14 ->0 days, trial expired")
    check(lic.activation_required(),
          "expired + not activated -> activation page appears")
    set_first_run(30)
    check(lic.trial_days_left() == 0, "days left clamped at0")

    # ================================================================= C. activation
    ok, msg = lic.activate("")
    check(not ok and "أدخل" in msg, "empty key rejected with guidance")
    ok, msg = lic.activate("AL3-0000-0000-0000")
    check(not ok, f"non-AL2 key rejected ({msg})")
    check(not lic.is_activated(), "wrong key does not activate")

    set_first_run(14)  # expired state before activating
    sys.path.insert(0, str(ROOT / "ALASIL ACTIV"))
    import license_gen as lgen0
    good_token, gerr = lgen0.issue_token(lic.machine_id(), "annual")
    check(gerr is None, "seller tool issues an AL2 token")
    ok, msg = lic.activate(good_token)
    check(ok, f"valid signed token activates ({msg})")
    check(lic.is_activated(), "is_activated True after activation")
    check(not lic.activation_required(),
          "activated -> no activation page even after expiry")
    st = lic.activation_status()
    check(st["activated"] and not st["expired"] and not st["trial"],
          "status reflects permanent activation")

    data = json.loads(lic.LICENSE_FILE.read_text(encoding="utf-8"))
    check(data.get("activated") is True and data.get("activated_at"),
          "activation persisted to license.json (with date)")
    check(sorted(p.name for p in lic.APP_DIR.iterdir()) == ["license.json"],
          "activation writes only license.json (nothing else touched)")

    # whitespace tolerant (strip) — رمز صالح بين مسافات
    reset_state(first_run=(date.today() - timedelta(days=3)).isoformat())
    ok, _ = lic.activate("   " + good_token + "  ")
    check(ok, "token match is strip-tolerant")

    # ================================================================= D. migration / robustness
    lic.LICENSE_FILE.write_text(
        json.dumps({"token": "AL2.eyJ2IjoyfQ.abc"}), encoding="utf-8")
    st = lic.activation_status()
    check(st["days_left"] == 14 and not st["activated"],
          "old Ed25519-era file -> repaired to fresh trial")
    lic.LICENSE_FILE.write_text("{not-json!!", encoding="utf-8")
    st = lic.activation_status()
    check(st["days_left"] == 14, "corrupt license file recovers to fresh trial")

    mid = lic.machine_id()
    check(re.fullmatch(r"[0-9A-F]{16}", mid) is not None,
          f"machine_id: valid16-hex format ({mid})")
    check(lic.machine_id() == mid, "machine_id: stable across calls")

    # ================================================================= E. seller tool
    sys.path.insert(0, str(ROOT / "ALASIL ACTIV"))
    import license_gen as lgen

    from PySide6.QtWidgets import QApplication, QMessageBox as QMB

    app = QApplication.instance() or QApplication(sys.argv)
    captured = {"info": [], "warn": [], "crit": []}

    class FakeMB:
        Yes = QMB.Yes
        No = QMB.No

        @staticmethod
        def information(*a, **k):
            captured["info"].append(a)

        @staticmethod
        def warning(*a, **k):
            captured["warn"].append(a)

        @staticmethod
        def critical(*a, **k):
            captured["crit"].append(a)

        @staticmethod
        def question(*a, **k):
            return QMB.Yes

    tool = lgen.LicenseGenWindow()
    tool.show()
    app.processEvents()
    gsrc = (ROOT / "ALASIL ACTIV" / "license_gen.py").read_text(encoding="utf-8")
    check("BEGIN PRIVATE" not in gsrc and "getpass" not in gsrc,
          "seller tool: no private key material / password in source")
    check(str(ROOT) not in str(lgen.VENDOR_KEY)
          and lgen.VENDOR_KEY.name.endswith(".pem"),
          "seller tool: private key path lives outside the repo")
    # عزل ما قبل التشغيل: generate() يستدعي ensure_vendor_key تلقائياً —
    # نوجّهه إلى مفتاح مؤقت معزول فلا يُنشأ/يُلمس مفتاح البائع فعلياً.
    _orig_vendor_key = lgen.VENDOR_KEY
    try:
        _gui_key_dir = Path(tempfile.mkdtemp(prefix="alasil_guikey_"))
        lgen.VENDOR_KEY = _gui_key_dir / "ed25519_private.pem"
        _gui_key, _ = lgen.ensure_vendor_key()  # معزول — داخل مجلد المؤقت
        lic.PUBLIC_KEYS["ALASIL-TEST-GUI"] = lgen.public_key_b64(_gui_key)
        tool.machine_edit.setText(lic.machine_id())
        tool.generate()
        app.processEvents()
        tok = tool.out_edit.text()
    finally:
        lgen.VENDOR_KEY = _orig_vendor_key  # استعادة المسار الأصلي
    check(tok.startswith("AL2."), "seller tool issues AL2 token in GUI")
    tool.copy_key()
    check(QApplication.clipboard().text() == tok,
          "seller tool: copy button copies the token")
    tool.close()

    # ================================================================= F. activation window
    import main as main_mod

    main_mod.scanner_server.start = lambda: ""  # keep tests off the real port
    main_mod.QMessageBox = FakeMB
    called = []
    aw = main_mod.ActivationWindow(lambda: called.append(True))
    aw.show()
    app.processEvents()

    aw.code.setText("garbage-key")
    aw.go()
    app.processEvents()
    check(not called and aw.err.text(),
          "ActivationWindow: wrong key shows inline error, no proceed")

    aw.code.setText(good_token)
    aw.go()
    app.processEvents()
    check(called, "ActivationWindow: correct token proceeds (on_ok fired)")
    check(captured["info"], "ActivationWindow: success dialog shown")
    # NOTE: keep FakeMB patched through section G — activate_from_settings
    # shows dialogs and a real QMessageBox would block the offscreen run.
    aw.close()

    # ================================================================= G. POS pages + settings label
    import database as db

    db.init_db()
    db_file = db.DB_PATH  # الآن في %APPDATA% (أو مسار الاختبار المعزول)
    check(db_file.exists(), "db: database file present")
    check(str(db_file).startswith(str(_TMP)),
          f"db: stored in isolated APPDATA, not install dir ({db_file})")
    snap1 = db_snapshot(db_file)

    # back to a clean trial state so the settings label shows trial info
    reset_state()

    user = db.apply_role_permissions(
        {"id": 1, "username": "admin", "display_name": "مدير النظام",
         "role": "admin", "permissions": "all"})
    win = main_mod.MainWindow(user)
    win.resize(1280, 800)
    win.show()
    app.processEvents()

    n = win.pages.count()
    nav_ok = True
    for i in range(n):
        try:
            win.goto_page(i)
            app.processEvents()
        except Exception as ex:
            nav_ok = False
            errors.append(f"POS page {i}: {ex}")
            traceback.print_exc()
    check(nav_ok and n >= 10, f"POS: all {n} pages navigate without error")

    try:
        win.goto_page(8)
        app.processEvents()
        win.reload_settings()
        app.processEvents()
        lbl = win.lic_lbl.text()
        check("الفترة التجريبية" in lbl and "3" in lbl,
              f"settings: lic_lbl shows trial countdown ({lbl[:70]}...)")
        check(hasattr(win, "act_code"),
              "settings: activation code field present for admin")
    except Exception as ex:
        errors.append(f"settings lic_lbl: {ex}")
        traceback.print_exc()

    # activation from settings (wrong then right)
    win.act_code.setText("WRONG-KEY")
    win.activate_from_settings()
    app.processEvents()
    check(captured["warn"], "settings: wrong key -> warning dialog")
    check(not lic.is_activated(), "settings: wrong key does not activate")

    win.act_code.setText(good_token)
    win.activate_from_settings()
    app.processEvents()
    check(captured["info"], "settings: correct token -> success dialog")
    check(lic.is_activated(), "settings: correct key activates")
    win.reload_settings()
    app.processEvents()
    check("دائم" in win.lic_lbl.text(),
          f"settings: lic_lbl switches to permanent ({win.lic_lbl.text()[:60]}...)")

    # login intact
    u = db.authenticate_user("admin", "admin")
    check(u is not None and u.get("role") == "admin",
          "login: admin/admin still works")
    check(db.authenticate_user("admin", "wrong") is None,
          "login: wrong password still rejected")

    snap2 = db_snapshot(db_file)
    if snap1 == snap2:
        check(True, "db: alasil.db content unchanged by activation operations")
    else:
        # diagnostics: show exactly which table/row changed (flaky writers)
        for t in sorted(set(snap1) | set(snap2)):
            if snap1.get(t) != snap2.get(t):
                print(f"  db-diff table={t}")
                a = set(map(repr, snap1.get(t) or []))
                b = set(map(repr, snap2.get(t) or []))
                for r in list(a - b)[:3]:
                    print("   -", r[:180])
                for r in list(b - a)[:3]:
                    print("   +", r[:180])
        check(False, "db: alasil.db content unchanged by activation operations")

    # ================================================================= H. activation request (WhatsApp)
    reset_state()  # trial again so the request message shows trial status
    check(hasattr(win, "req_act_btn"),
          "settings: طلب تفعيل button present")

    orig_open = main_mod.open_whatsapp
    urls = []
    main_mod.open_whatsapp = urls.append  # never open a real browser in tests
    dlg = main_mod.ActivationRequestDialog()
    dlg.show()
    app.processEvents()
    check(dlg.machine_edit.text() == lic.machine_id()
          and dlg.machine_edit.isReadOnly(),
          "request dialog: machine id auto-filled and read-only")

    dlg.name_edit.setText("")
    dlg.phone_edit.setText("0770123456")
    dlg.send_request()
    check(bool(dlg.err.text()) and not urls,
          "request: empty name rejected, nothing sent")

    dlg.name_edit.setText("أحمد بن محمد")
    dlg.phone_edit.setText("12")
    dlg.send_request()
    check(bool(dlg.err.text()) and not urls,
          "request: short phone rejected, nothing sent")

    dlg.err.setText("")
    dlg.email_edit.setText("ahmed@example.com")
    dlg.phone_edit.setText("0770123456")
    dlg.send_request()
    check(len(urls) == 1, "request: valid data opens WhatsApp exactly once")
    if urls:
        u = urls[0]
        check(u.startswith("https://wa.me/213772874722?text="),
              "request: wa.me link uses 0772874722 in international form")
        from urllib.parse import unquote
        decoded = unquote(u)
        check("أحمد بن محمد" in decoded and "ahmed@example.com" in decoded
              and lic.machine_id() in decoded,
              "request: message carries name, email and machine id")
        check("فترة تجريبية" in decoded,
              "request: message carries current license status")
    check("أحمد بن محمد" in QApplication.clipboard().text(),
          "request: message also copied to clipboard as fallback")
    main_mod.open_whatsapp = orig_open
    dlg.close()

    main_mod.QMessageBox = QMB
    win.close()

except Exception:
    traceback.print_exc()
    errors.append("unhandled exception (see traceback)")

print("=== LICENSE TEST RESULT ===")
if errors:
    print(f"FAIL ({len(errors)}):")
    for e in errors:
        print(" -", e)
    sys.exit(1)
print("ALL OK")
