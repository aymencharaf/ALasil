#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""License system acceptance:
   - generation (30/365/Lifetime + custom) through the real generator UI
   - verification & activation (valid / wrong signature / machine mismatch / expired)
   - license-file tamper protection, machine-id unification
   - DB untouched by license ops, login intact, every POS page navigates
   - security statics: no private key in code/specs, secrets gitignored
"""
import base64
import hashlib
import json
import os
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


def _b64url(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def sign_payload(payload, key):
    payload_bytes = json.dumps(payload, ensure_ascii=False,
                               separators=(",", ":")).encode("utf-8")
    return ("AL2." + _b64url(payload_bytes) + "."
            + _b64url(key.sign(payload_bytes)))


def sha256_file(path):
    p = Path(path)
    if not p.exists():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_generator_key():
    """Load the Ed25519 private key exactly like the generator does."""
    from cryptography.hazmat.primitives import serialization
    pem = ROOT / "ALASIL ACTIV" / "license_private.pem"
    pwf = ROOT / "ALASIL ACTIV" / "license_private.pem.pass"
    if not pem.exists() or not pwf.exists():
        return None, None
    password = pwf.read_text(encoding="utf-8").strip().encode("utf-8")
    key = serialization.load_pem_private_key(pem.read_bytes(), password=password)
    return key, password.decode("utf-8")


def main():
    import license as lic
    import database as db

    # ------------------------------------------------------------------ A. security statics
    pub_txt = (ROOT / "license_public.txt").read_text(encoding="utf-8").strip()
    check(pub_txt == lic._PUBLIC_KEYS_B64[0],
          "security: license_public.txt matches active public key")
    check(len(lic._PUBLIC_KEYS_B64) >= 2,
          "security: active + historical public keys configured")
    check("PRIVATE KEY" not in (ROOT / "license.py").read_text(encoding="utf-8"),
          "security: license.py contains no private key material")

    pos_spec = (ROOT / "ALASIL POS.spec").read_text(encoding="utf-8")
    check("license_private" not in pos_spec and "ALASIL ACTIV" not in pos_spec,
          "security: POS spec does not bundle the private key")
    check('"styles.qss"' in pos_spec and '"assets"' in pos_spec
          and '"business_types.json"' in pos_spec,
          "POS spec ships runtime data (styles.qss, assets, business_types.json)")

    gen_spec = (ROOT / "ALASIL_License_Gen.spec").read_text(encoding="utf-8")
    check("license_gen.py" in gen_spec and "project_root" in gen_spec,
          "generator spec points at ALASIL ACTIV/license_gen.py with project pathex")

    for secret in ("ALASIL ACTIV/license_private.pem",
                   "ALASIL ACTIV/license_private.pem.pass"):
        rc = subprocess.run(["git", "check-ignore", "-q", secret],
                            cwd=str(ROOT)).returncode
        check(rc == 0, f"security: git ignores {secret}")
    tracked = subprocess.run(["git", "ls-files", "--", "ALASIL ACTIV"],
                             cwd=str(ROOT), capture_output=True, text=True).stdout
    check("license_private" not in tracked,
          "security: private key/password not tracked by git")

    # legacy public key must parse (previously issued licenses keep working)
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(lic._PUBLIC_KEYS_B64[1]))
        legacy_ok = True
    except Exception:
        legacy_ok = False
    check(legacy_ok, "security: legacy public key still parses for old licenses")

    key, password = load_generator_key()
    check(key is not None, "keys: private key + password file present")
    if key is None:
        print("=== LICENSE TEST RESULT ===")
        print(f"FAIL ({len(errors)})")
        sys.exit(1)
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    active_pub = base64.b64decode(lic._PUBLIC_KEYS_B64[0])
    my_pub = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    check(active_pub == my_pub, "keys: private key matches ACTIVE public key")

    # machine id: stable, 16 hex, unified with generator
    mid = lic.machine_id()
    check(len(mid) == 16 and all(c in "0123456789ABCDEF" for c in mid),
          f"machine_id: valid 16-hex format ({mid})")
    check(lic.machine_id() == mid, "machine_id: stable across calls")

    # ------------------------------------------------------------------ B. DB baseline
    db.init_db()
    db_file = ROOT / "alasil.db"
    h1 = sha256_file(db_file)
    check(h1 is not None, "db: database file present")

    check(str(lic.LICENSE_FILE).startswith(str(_TMP)),
          "isolation: license.json resolves to temp APPDATA")

    today = date.today()

    # ------------------------------------------------------------------ C. verification rules
    # valid 30-day
    tok30 = sign_payload({"v": 2, "customer": "شركة الاختبار", "machine": mid,
                          "issued": today.isoformat(), "days": 30}, key)
    rec, err = lic.verify_token(tok30)
    check(err is None and rec and rec["days"] == 30
          and rec["expiry"] == (today + timedelta(days=30)).isoformat()
          and rec["name"] == "شركة الاختبار",
          "verify: 30-day token accepted with correct expiry/name")

    # valid 365-day
    tok365 = sign_payload({"v": 2, "customer": "شركة الاختبار", "machine": mid,
                           "issued": today.isoformat(), "days": 365}, key)
    rec, err = lic.verify_token(tok365)
    check(err is None and rec and rec["days"] == 365
          and rec["expiry"] == (today + timedelta(days=365)).isoformat(),
          "verify: 365-day token accepted with correct expiry")

    # lifetime
    tok_life = sign_payload({"v": 2, "customer": "شركة الاختبار", "machine": mid,
                             "issued": today.isoformat(), "days": 0}, key)
    rec, err = lic.verify_token(tok_life)
    check(err is None and rec and rec["days"] == 0
          and rec["expiry"] == "Lifetime" and not rec["expired"],
          "verify: Lifetime token accepted (days=0, expiry=Lifetime)")

    # wrong signature
    parts = tok30.split(".")
    sig = bytearray(base64.urlsafe_b64decode(parts[2] + "=" * (-len(parts[2]) % 4)))
    sig[0] ^= 0xFF
    bad_sig = parts[0] + "." + parts[1] + "." + _b64url(bytes(sig))
    rec, err = lic.verify_token(bad_sig)
    check(rec is None and err, "reject: wrong signature")
    ok, msg = lic.activate(bad_sig)
    check(not ok, f"activate rejects wrong signature ({msg})")

    # tampered payload (customer swapped, signature kept)
    p = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    p["customer"] = "مجرّد"
    tampered = "AL2." + _b64url(json.dumps(p, ensure_ascii=False,
                                           separators=(",", ":")).encode()) + "." + parts[2]
    rec, err = lic.verify_token(tampered)
    check(rec is None and err, "reject: tampered payload (signature mismatch)")

    # machine mismatch (signed for another device)
    tok_other = sign_payload({"v": 2, "customer": "عميل آخر", "machine": "DEADBEEFDEADBEEF",
                              "issued": today.isoformat(), "days": 30}, key)
    rec, err = lic.verify_token(tok_other)
    check(err is None and rec and rec["mismatch"],
          "verify: foreign-machine token flagged mismatch")
    ok, msg = lic.activate(tok_other)
    check(not ok and "جهاز آخر" in msg,
          f"activate rejects machine mismatch ({msg})")

    # expired (issued 400 days ago, 365-day term)
    tok_exp = sign_payload({"v": 2, "customer": "منتهٍ", "machine": mid,
                            "issued": (today - timedelta(days=400)).isoformat(),
                            "days": 365}, key)
    rec, err = lic.verify_token(tok_exp)
    check(err is None and rec and rec["expired"],
          "verify: expired token flagged expired")
    ok, msg = lic.activate(tok_exp)
    check(not ok and "انتهت" in msg, f"activate rejects expired license ({msg})")

    # future issue date
    tok_fut = sign_payload({"v": 2, "customer": "مستقبل", "machine": mid,
                            "issued": (today + timedelta(days=1)).isoformat(),
                            "days": 30}, key)
    ok, msg = lic.activate(tok_fut)
    check(not ok, f"activate rejects future issue date ({msg})")

    # malformed machine inside payload
    tok_badmid = sign_payload({"v": 2, "customer": "X", "machine": "XYZ",
                               "issued": today.isoformat(), "days": 30}, key)
    ok, msg = lic.activate(tok_badmid)
    check(not ok, f"activate rejects malformed machine id ({msg})")

    # garbage / wrong prefix / empty
    for junk in ("hello", "AL2..", "XX.a.b", ""):
        ok, msg = lic.activate(junk)
        check(not ok, f"activate rejects junk token {junk!r}")

    # ------------------------------------------------------------------ D. activation writes
    ok, msg = lic.activate(tok30)
    check(ok, f"activate: 30-day accepted ({msg})")
    check(lic.LICENSE_FILE.exists(), "activate: license.json written")
    mode = stat.S_IMODE(lic.LICENSE_FILE.stat().st_mode)
    check(mode == 0o600, f"activate: license.json chmod 600 (got {oct(mode)})")
    cur = lic.current_license()
    check(cur["valid"] and cur["days"] == 30 and cur["name"] == "شركة الاختبار",
          "current_license: 30-day record valid with name")

    ok, msg = lic.activate(tok365)
    check(ok, "activate: 365-day accepted")
    cur = lic.current_license()
    check(cur["valid"] and cur["days"] == 365
          and cur["expiry"] == (today + timedelta(days=365)).isoformat(),
          "current_license: 365-day record valid with expiry")

    ok, msg = lic.activate(tok_life)
    check(ok, "activate: Lifetime accepted")
    cur = lic.current_license()
    check(cur["valid"] and cur["days"] == 0 and cur["expiry"] == "Lifetime",
          "current_license: Lifetime record valid")
    check(lic.is_activated(), "is_activated: True after activation")

    # tampered license file → detected, not silently accepted
    good = json.loads(lic.LICENSE_FILE.read_text(encoding="utf-8"))
    evil = dict(good)
    evil["token"] = tampered
    lic.LICENSE_FILE.write_text(json.dumps(evil), encoding="utf-8")
    cur = lic.current_license()
    check(cur["tampered"] and not cur["valid"],
          "tamper: modified license.json detected as tampered")
    lic.LICENSE_FILE.write_text(json.dumps(good), encoding="utf-8")
    cur = lic.current_license()
    check(cur["valid"], "tamper: original license.json restored & valid")

    # DB untouched by every license operation above
    h2 = sha256_file(db_file)
    check(h1 == h2, "db: alasil.db hash unchanged by license operations")

    # login intact (on the app DB, read-only auth)
    u = db.authenticate_user("admin", "admin")
    check(u is not None, "login: admin/admin authenticates")
    if u:
        check(u.get("role") == "admin", "login: admin role intact")
    check(db.authenticate_user("admin", "wrong") is None,
          "login: wrong password still rejected")

    # ------------------------------------------------------------------ E. generator UI
    from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox as QMB
    app = QApplication.instance() or QApplication(sys.argv)

    sys.path.insert(0, str(ROOT / "ALASIL ACTIV"))
    import license_gen as lgen

    gen = lgen.LicenseGenerator()
    check(gen.windowTitle().startswith("ALASIL"),
          "generator UI: window created")
    check(gen.customer is not None and gen.machine is not None,
          "generator UI: customer + machine fields present")

    periods = [gen.period.itemData(i) for i in range(gen.period.count())]
    for d in (30, 90, 365, 730, 0):
        check(d in periods, f"generator UI: duration {d} offered")

    # machine-id unification: generator button fills exactly license.machine_id()
    gen.fill_local_machine()
    check(gen.machine.text() == lic.machine_id(),
          "unification: generator 'هذا الجهاز' == license.machine_id()")

    # capture dialogs
    captured = {"info": [], "warn": [], "crit": []}

    class FakeMB:
        @staticmethod
        def information(parent, title, text):
            captured["info"].append((title, text))

        @staticmethod
        def warning(parent, title, text):
            captured["warn"].append((title, text))

        @staticmethod
        def critical(parent, title, text):
            captured["crit"].append((title, text))

    class FakeQID:
        @staticmethod
        def getText(parent, title, label, mode, text=""):
            return (FakeQID.answer, True)

    FakeQID.answer = password
    lgen.QMessageBox = FakeMB
    lgen.QInputDialog = FakeQID

    def gen_with(days_index, customer="شركة الاختبار", machine=None, pw=None):
        captured["info"].clear()
        captured["warn"].clear()
        captured["crit"].clear()
        gen.output.clear()          # a failed run must leave NO token behind
        gen.expiry.setText("—")
        gen.customer.setText(customer)
        gen.machine.setText(machine if machine is not None else lic.machine_id())
        gen.period.setCurrentIndex(days_index)
        app.processEvents()
        if pw is not None:
            FakeQID.answer = pw
        gen.generate()
        app.processEvents()
        return gen.output.text().strip()

    # 30-day via real UI
    out = gen_with(0)
    check(out.startswith("AL2.") and out.count(".") == 2,
          "generator: 30-day token has AL2.<payload>.<sig> format")
    rec, err = lic.verify_token(out)
    check(err is None and rec and rec["days"] == 30,
          "generator: 30-day token verifies through license.verify_token")
    check(gen.expiry.text() == (today + timedelta(days=30)).isoformat(),
          f"generator: expiry date displayed ({gen.expiry.text()})")
    check(any("نجاح" in t for t, _ in captured["info"]),
          "generator: success dialog shown")
    check("شركة الاختبار" in gen.status.text(),
          "generator: status shows customer name")
    check(app.clipboard().text() == out,
          "generator: token copied to clipboard on generate")

    # 365-day via real UI
    out365 = gen_with(2)
    rec, err = lic.verify_token(out365)
    check(err is None and rec and rec["days"] == 365,
          "generator: 365-day token verifies")
    check(gen.expiry.text() == (today + timedelta(days=365)).isoformat(),
          "generator: 365-day expiry displayed")

    # Lifetime via real UI
    out_life = gen_with(4)
    rec, err = lic.verify_token(out_life)
    check(err is None and rec and rec["days"] == 0 and rec["expiry"] == "Lifetime",
          "generator: Lifetime token verifies")
    check("مدى الحياة" in gen.expiry.text(),
          f"generator: Lifetime expiry label ({gen.expiry.text()})")

    # custom duration (45 days)
    gen.period.setCurrentIndex(5)
    gen.custom_days.setValue(45)
    app.processEvents()
    gen.generate()
    app.processEvents()
    out45 = gen.output.text().strip()
    rec, err = lic.verify_token(out45)
    check(err is None and rec and rec["days"] == 45,
          "generator: custom 45-day token verifies")
    check(gen.expiry.text() == (today + timedelta(days=45)).isoformat(),
          "generator: custom expiry displayed")

    # error paths: empty customer / bad machine / wrong password
    out = gen_with(0, customer="")
    check(out == "" and captured["warn"],
          "generator: empty customer blocked with warning")
    out = gen_with(0, machine="not-a-machine")
    check(out == "" and captured["warn"],
          "generator: malformed machine id blocked with warning")
    out = gen_with(0, pw="wrong-password")
    check(out == "" and captured["crit"],
          "generator: wrong key password shows error, no token")

    # clear resets output + expiry
    gen.clear()
    check(gen.output.text() == "" and gen.expiry.text() == "—",
          "generator: clear resets output and expiry")

    # ------------------------------------------------------------------ F. activation window
    import main as main_mod

    main_mod.QMessageBox = FakeMB
    called = []
    aw = main_mod.ActivationWindow(lambda: called.append(True))

    aw.code.setText("garbage-token")
    aw.go()
    app.processEvents()
    check(not called and aw.err.text(),
          "ActivationWindow: invalid token shows inline error, no proceed")

    aw.code.setText(out365)
    aw.go()
    app.processEvents()
    check(called, "ActivationWindow: valid token proceeds (on_ok fired)")
    check(captured["info"], "ActivationWindow: success dialog shown")
    if captured["info"]:
        text = captured["info"][-1][1]
        check("شركة الاختبار" in text, "ActivationWindow: dialog shows customer name")
        check("المدة" in text and "365" in text,
              "ActivationWindow: dialog shows duration")
        check((today + timedelta(days=365)).isoformat() in text,
              "ActivationWindow: dialog shows expiry date")
    main_mod.QMessageBox = QMB

    # ------------------------------------------------------------------ G. POS pages + settings label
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

    # settings license label shows name + duration + expiry (365-day active now)
    try:
        win.goto_page(8)
        app.processEvents()
        win.reload_settings()
        app.processEvents()
        lbl = win.lic_lbl.text()
        check("المدة" in lbl and "365" in lbl,
              f"settings: lic_lbl shows duration ({lbl[:80]}...)")
        check("شركة الاختبار" in lbl,
              "settings: lic_lbl shows customer name")
        check((today + timedelta(days=365)).isoformat() in lbl,
              "settings: lic_lbl shows expiry date")
    except Exception as ex:
        errors.append(f"settings lic_lbl: {ex}")
        traceback.print_exc()

    win.close()

    print("=== LICENSE TEST RESULT ===")
    if errors:
        print(f"FAIL ({len(errors)}):")
        for e in errors:
            print(" -", e)
        sys.exit(1)
    print("ALL OK")


if __name__ == "__main__":
    main()
