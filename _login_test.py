#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Login credentials acceptance: admin/admin + admin123/123 on fresh, legacy and changed-password DBs."""
import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import database as db

errors = []


def check(cond, msg):
    if cond:
        print("ok: %s" % msg)
    else:
        errors.append(msg)
        print("FAIL: %s" % msg)


def fresh_db(path):
    for p in (path, path + "-wal", path + "-shm", path + "-journal"):
        if os.path.exists(p):
            os.remove(p)
    db.set_db_path(path)


def main():
    tmp = tempfile.mkdtemp(prefix="alasil_login_")
    fresh_path = os.path.join(tmp, "fresh.db")

    # --- Scenario 1: fresh first run ---
    fresh_db(fresh_path)
    db.init_db()
    u = db.authenticate_user("admin", "admin")
    check(u is not None, "fresh: admin/admin authenticates")
    if u:
        check(u.get("role") == "admin" and u.get("permissions") == "all", "fresh: admin role/perms")
        check(not u.get("must_change_pw"), "fresh: admin has no forced password change")
    e = db.authenticate_user("admin123", "123")
    check(e is not None, "fresh: admin123/123 authenticates")
    if e:
        check(e.get("role") == "cashier", "fresh: admin123 role cashier")
        check(e.get("permissions") == "pos,sales,wholesale,customers",
              "fresh: admin123 perms (%s)" % e.get("permissions"))
        check(not e.get("must_change_pw"), "fresh: admin123 has no forced password change")
    check(db.authenticate_user("admin", "wrong") is None, "fresh: admin wrong password rejected")
    check(db.authenticate_user("admin123", "wrong") is None, "fresh: admin123 wrong password rejected")
    check(db.authenticate_user("nobody", "x") is None, "fresh: unknown user rejected")
    em = db.authenticate_user("employe", "emp123")
    check(em is not None, "fresh: legacy employe/emp123 still authenticates")
    if em:
        check(bool(em.get("must_change_pw")), "fresh: legacy employe still forces change (untouched)")
    names = [r.get("username") for r in db.list_users_full()]
    check("admin123" in names, "fresh: admin123 visible in AdminHub list")

    # --- Scenario 2: DB seeded by OLD code (default pw but must_change_pw=1) ---
    p2 = os.path.join(tmp, "legacy.db")
    fresh_db(p2)
    db.init_db()
    conn = db.get_conn()
    conn.execute("UPDATE users SET must_change_pw=1 WHERE username IN ('admin','admin123')")
    conn.commit()
    conn.close()
    db.init_db()
    u = db.authenticate_user("admin", "admin")
    check(u is not None and not u.get("must_change_pw"), "legacy: admin/admin works, flag cleared")
    e = db.authenticate_user("admin123", "123")
    check(e is not None and not e.get("must_change_pw"), "legacy: admin123/123 works, flag cleared")

    # --- Scenario 3: very old DB with plaintext default password ---
    p3 = os.path.join(tmp, "plain.db")
    fresh_db(p3)
    db.init_db()
    conn = db.get_conn()
    conn.execute("UPDATE users SET password='admin', must_change_pw=1 WHERE username='admin'")
    conn.commit()
    conn.close()
    db.init_db()
    u = db.authenticate_user("admin", "admin")
    check(u is not None, "plaintext: admin/admin works after migration")
    if u:
        check(not u.get("must_change_pw"), "plaintext: flag cleared for default password")

    # --- Scenario 4: owner changed the password — must be preserved ---
    p4 = os.path.join(tmp, "changed.db")
    fresh_db(p4)
    db.init_db()
    u = db.authenticate_user("admin", "admin")
    db.set_user_password(u["id"], "MySecret99", must_change=False)
    db.init_db()
    check(db.authenticate_user("admin", "MySecret99") is not None,
          "changed: custom password preserved across init_db")
    check(db.authenticate_user("admin", "admin") is None,
          "changed: default no longer works once deliberately changed")

    # --- Scenario 5: LoginWindow UI level (would hang if a dialog appeared) ---
    try:
        db.set_db_path(fresh_path)
        from PySide6.QtWidgets import QApplication, QPushButton
        app = QApplication.instance() or QApplication(sys.argv)
        from main import LoginWindow

        got = []
        lw = LoginWindow(lambda user: got.append(user))
        btns = {b.text(): b for b in lw.findChildren(QPushButton)}
        check("دخول كموظف" in btns, "UI: employee quick-fill button exists")
        if "دخول كموظف" in btns:
            btns["دخول كموظف"].click()
            check(lw.user_ed.text() == "admin123",
                  "UI: employee quick-fill prefills admin123 (got %r)" % lw.user_ed.text())
        if "دخول كمدير" in btns:
            btns["دخول كمدير"].click()
            check(lw.user_ed.text() == "admin",
                  "UI: manager quick-fill prefills admin (got %r)" % lw.user_ed.text())

        for uname, pwd in (("admin", "admin"), ("admin123", "123")):
            row = db.authenticate_user(uname, pwd)
            if row and row.get("must_change_pw"):
                errors.append("UI: would block %s — must_change_pw set" % uname)
                continue
            lw.user_ed.setText(uname)
            lw.pass_ed.setText(pwd)
            lw.try_login()
            check(bool(got) and got[-1].get("username") == uname,
                  "UI: try_login %s/%s reaches app" % (uname, pwd))
            got.clear()

        lw.user_ed.setText("admin")
        lw.pass_ed.setText("nope")
        lw.try_login()
        check(not got and "غير صحيحة" in lw.err.text(), "UI: wrong password shows error, no dialog")
        lw.grab().save(str(ROOT / "_shots" / "login.png"))
        lw.close()
    except Exception:
        errors.append("UI test crashed")
        traceback.print_exc()

    # --- Scenario 6: settings admin-only password section ---
    try:
        from PySide6.QtWidgets import QApplication, QGroupBox, QScrollArea, QLineEdit
        from unittest.mock import MagicMock
        app = QApplication.instance() or QApplication(sys.argv)
        import main as main_mod

        # modal boxes would hang offscreen — replace with a recorder
        main_mod.QMessageBox = MagicMock()
        main_mod.QMessageBox.Yes = 16384
        main_mod.QMessageBox.No = 524288

        admin_row = db.authenticate_user("admin", "admin")
        check(admin_row is not None, "pw section: precondition admin/admin")
        win = main_mod.MainWindow(admin_row)
        win.resize(1280, 800)
        win.show()
        app.processEvents()
        win.goto_page(8)
        app.processEvents()

        page8 = win.pages.widget(8)
        pw_groups = [g for g in page8.findChildren(QGroupBox) if "كلمات مرور" in g.title()]
        check(len(pw_groups) == 1, "pw section: admin sees password section (%d)" % len(pw_groups))
        rows = getattr(win, "pw_rows", {})
        check("admin" in rows and "admin123" in rows,
              "pw section: rows for admin & admin123 (%s)" % sorted(rows))

        # employee password change through the UI button
        if "admin123" in rows:
            ed, btn = rows["admin123"]
            ed.setText("NewEmp999")
            main_mod.QMessageBox.reset_mock()
            btn.click()
            app.processEvents()
            u = db.authenticate_user("admin123", "NewEmp999")
            check(u is not None, "pw section: admin123 new password works")
            check(db.authenticate_user("admin123", "123") is None,
                  "pw section: old admin123 password rejected")
            check(ed.text() == "", "pw section: field cleared after change")
            check(main_mod.QMessageBox.information.called, "pw section: success message shown")
            if u:
                check(not u.get("must_change_pw"), "pw section: no forced change flag")

        # short password must be rejected without changing anything
        if "admin" in rows:
            ed, btn = rows["admin"]
            ed.setText("123")
            main_mod.QMessageBox.reset_mock()
            btn.click()
            app.processEvents()
            check(main_mod.QMessageBox.warning.called, "pw section: short password warns")
            check(db.authenticate_user("admin", "admin") is not None,
                  "pw section: admin password unchanged after short attempt")

            # manager password change through the UI button
            ed.setText("NewMgr999")
            main_mod.QMessageBox.reset_mock()
            btn.click()
            app.processEvents()
            check(db.authenticate_user("admin", "NewMgr999") is not None,
                  "pw section: admin new password works")
            check(db.authenticate_user("admin", "admin") is None,
                  "pw section: old admin password rejected")

        # screenshots: scrolled page + section close-up
        try:
            (ROOT / "_shots").mkdir(exist_ok=True)
            if pw_groups:
                scr = page8.findChild(QScrollArea)
                if scr:
                    scr.verticalScrollBar().setValue(scr.verticalScrollBar().maximum())
                    app.processEvents()
                page8.grab().save(str(ROOT / "_shots" / "settings_pw_section.png"))
                pw_groups[0].grab().save(str(ROOT / "_shots" / "settings_pw_group.png"))
        except Exception:
            traceback.print_exc()

        win.close()
        app.processEvents()

        # cashier: section hidden at build time + runtime guard
        emp = db.authenticate_user("admin123", "NewEmp999")
        check(emp is not None, "pw section: cashier login with new password")
        if emp:
            win2 = main_mod.MainWindow(emp)
            win2.resize(1280, 800)
            win2.show()
            app.processEvents()
            page8b = win2.pages.widget(8)
            groups2 = [g for g in page8b.findChildren(QGroupBox) if "كلمات مرور" in g.title()]
            check(not groups2, "pw section: hidden for cashier (%d)" % len(groups2))
            main_mod.QMessageBox.reset_mock()
            probe = QLineEdit()
            probe.setText("Hacked999")
            admin_id = (db.authenticate_user("admin", "NewMgr999") or {}).get("id")
            win2._admin_change_password(admin_id, probe, "x")
            check(main_mod.QMessageBox.warning.called,
                  "pw section: runtime guard warns for cashier")
            check(db.authenticate_user("admin", "Hacked999") is None,
                  "pw section: admin password unchanged after blocked attempt")
            win2.close()
            app.processEvents()
    except Exception:
        errors.append("pw section test crashed")
        traceback.print_exc()

    print("=== LOGIN TEST RESULT ===")
    if errors:
        print("FAIL (%d):" % len(errors))
        for m in errors:
            print(" - %s" % m)
        sys.exit(1)
    print("ALL OK")


if __name__ == "__main__":
    main()
