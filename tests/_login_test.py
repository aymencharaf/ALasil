#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Login credentials acceptance: fresh/legacy/changed + PRODUCTION (frozen) §9 path.

الإنتاج (sys.frozen): بلا حسابات تجريبية · كلمة افتراضية = تغيير إجباري
أول تشغيل · bcrypt · مسار المصدر (الاختبارات) بلا تغيير.
"""
import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # repo root (this file lives in tests/)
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
    # Independent DB fixtures are trusted test setup, not the previous GUI's
    # signed-out session. Actual post-close denial is covered by release tests.
    db.set_current_user(None)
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

    # --- Scenario 7: business types (specialty databases) ---
    try:
        from PySide6.QtWidgets import QApplication, QGroupBox, QComboBox, QPushButton, QScrollArea
        from unittest.mock import MagicMock
        app = QApplication.instance() or QApplication(sys.argv)
        import main as main_mod

        p7 = os.path.join(tmp, "biz.db")
        fresh_db(p7)
        db.init_db()

        types = db.load_business_types()
        check(len(types) >= 7, "bt: file loads with >=7 types (got %d)" % len(types))
        ids = [t["id"] for t in types]
        check(len(ids) == len(set(ids)), "bt: unique ids")
        names = [t["name_ar"] for t in types]
        for req in ("مواد غذائية", "خرداوات عامة", "ملابس واحذية", "عطور واكسيسوار",
                    "قطع غيار السيارات والشاحنات", "لوازم الخياطة"):
            check(req in names, "bt: contains «%s»" % req)
        check(all(t["categories"] for t in types), "bt: every type has categories")
        check(all(t["units"] for t in types), "bt: every type has units")

        admin = db.authenticate_user("admin", "admin")
        check(admin is not None, "bt: admin authenticates on fresh db")

        # apply on demo db -> demo cleared + categories replaced
        stats = db.apply_business_type("sewing", admin["id"])
        check(stats["demo_cleared"], "bt: demo data cleared on apply")
        check(not db.is_demo_mode(), "bt: demo mode off after apply")
        cats = db.fetch_categories()
        cat_names = [c["name_ar"] for c in cats]
        check(cats and cats[0]["id"] == 1 and cat_names[0] == "الكل",
              "bt: all-category first at id=1 (%s)" % (cat_names[:2],))
        sewing = next(t for t in types if t["id"] == "sewing")
        for c in sewing["categories"]:
            check(c["name_ar"] in cat_names, "bt: category «%s» installed" % c["name_ar"])
        check(db.get_setting("active_specialty") == "sewing",
              "bt: active_specialty recorded")
        check(len(db.fetch_products(None, "")) == 0, "bt: demo products cleared")
        unit_names = [u["name_ar"] for u in db.list_units()]
        check("ياردة" in unit_names, "bt: specialty unit merged")

        # non-admin rejected
        emp = db.authenticate_user("admin123", "123")
        check(emp is not None, "bt: employee authenticates on fresh db")
        try:
            db.apply_business_type("food", emp["id"])
            check(False, "bt: non-admin rejected")
        except PermissionError:
            check(True, "bt: non-admin rejected")

        # unknown id rejected
        try:
            db.apply_business_type("nope", admin["id"])
            check(False, "bt: unknown id rejected")
        except ValueError:
            check(True, "bt: unknown id rejected")

        # product re-home on second (non-demo) apply
        fabric = next(c for c in db.fetch_categories() if c["name_ar"] == "أقمشة")
        db.upsert_product({
            "sku": "T1", "barcode": "", "name_ar": "منتج تجريبي", "name_fr": "Test",
            "category_id": fabric["id"], "price": 100, "cost": 50, "stock": 3,
            "unit": "قطعة", "emoji": "",
        })
        stats2 = db.apply_business_type("food", admin["id"])
        check(not stats2["demo_cleared"], "bt: second apply not demo path")
        check(stats2["backup"] and os.path.exists(stats2["backup"]),
              "bt: backup file exists (%s)" % stats2["backup"])
        prods = db.fetch_products(None, "")
        check(len(prods) == 1, "bt: product survives specialty switch")
        food_first = next(c for c in db.fetch_categories() if c["name_ar"] == "مواد غذائية")
        check(prods and prods[0]["category_id"] == food_first["id"],
              "bt: product re-homed to first specialty category")
        check(db.get_setting("active_specialty") == "food",
              "bt: active_specialty updated on re-apply")

        # UI: admin sees the section, applies clothing via the button
        main_mod.QMessageBox = MagicMock()
        main_mod.QMessageBox.Yes = 16384
        main_mod.QMessageBox.No = 524288
        main_mod.QMessageBox.question.return_value = main_mod.QMessageBox.Yes

        admin_row = db.authenticate_user("admin", "admin")
        win = main_mod.MainWindow(admin_row)
        win.resize(1280, 800)
        win.show()
        app.processEvents()
        win.goto_page(8)
        app.processEvents()
        page8 = win.pages.widget(8)
        bt_groups = [g for g in page8.findChildren(QGroupBox) if "تغيير قاعدة البيانات" in g.title()]
        check(len(bt_groups) == 1, "bt UI: admin sees section (%d)" % len(bt_groups))
        load_btn = None
        if bt_groups:
            for b in bt_groups[0].findChildren(QPushButton):
                if "تحميل قاعدة البيانات" in b.text():
                    load_btn = b
                    break
        check(load_btn is not None, "bt UI: load-database button present")
        # فتح النافذة → اختيار clothing → تحميل (النافذة exec حتى تُغلق)
        from PySide6.QtWidgets import QListWidget
        from PySide6.QtCore import QTimer as _QTimer, Qt as _Qt
        opened = {}

        def _operate():
            for d in app.topLevelWidgets():
                if (d.windowTitle() == "تحميل قاعدة البيانات — ملف top data"
                        and d.isVisible()):
                    lw = d.findChild(QListWidget)
                    if lw:
                        opened["rows"] = lw.count()
                        for i in range(lw.count()):
                            if lw.item(i).data(_Qt.UserRole) == "clothing":
                                lw.setCurrentRow(i)
                                break
                    for b in d.findChildren(QPushButton):
                        if "تحميل القاعدة" in b.text():
                            b.click()
                            break
                    return
            opened["err"] = "dialog not found"

        main_mod.QMessageBox.reset_mock()
        main_mod.QMessageBox.question.return_value = main_mod.QMessageBox.Yes
        if load_btn:
            _QTimer.singleShot(300, _operate)
            load_btn.click()
            app.processEvents()
        check(opened.get("rows") == len(types),
              "bt UI: dialog lists all types from top data (%s)"
              % opened.get("rows"))
        check(main_mod.QMessageBox.information.called, "bt UI: success message shown")
        check(db.get_setting("active_specialty") == "clothing",
              "bt UI: clothing applied through the UI")

        try:
            (ROOT / "_shots").mkdir(exist_ok=True)
            if bt_groups:
                scr = page8.findChild(QScrollArea)
                if scr:
                    scr.verticalScrollBar().setValue(0)
                    app.processEvents()
                page8.grab().save(str(ROOT / "_shots" / "settings_business_types.png"))
                bt_groups[0].grab().save(str(ROOT / "_shots" / "settings_bt_group.png"))
        except Exception:
            traceback.print_exc()

        win.close()
        app.processEvents()

        # cashier: section hidden at build time + runtime guard
        emp_row = db.authenticate_user("admin123", "123")
        if emp_row:
            win2 = main_mod.MainWindow(emp_row)
            win2.resize(1280, 800)
            win2.show()
            app.processEvents()
            page8b = win2.pages.widget(8)
            groups2 = [g for g in page8b.findChildren(QGroupBox) if "تغيير قاعدة البيانات" in g.title()]
            check(not groups2, "bt UI: hidden for cashier (%d)" % len(groups2))
            main_mod.QMessageBox.reset_mock()
            win2.open_load_db_dialog()
            check(main_mod.QMessageBox.warning.called,
                  "bt UI: runtime guard warns for cashier")
            check(db.get_setting("active_specialty") == "clothing",
                  "bt UI: specialty unchanged after blocked attempt")
            win2.close()
            app.processEvents()
    except Exception:
        errors.append("bt test crashed")
        traceback.print_exc()

    # --- Scenario 8: PRODUCTION path (frozen build) — §9 ---
    try:
        sys.frozen = True  # محاكاة مسار الإنتاج (PyInstaller)
        p8 = os.path.join(tmp, "frozen.db")
        fresh_db(p8)
        db.init_db()
        u = db.authenticate_user("admin", "admin")
        check(u is not None, "frozen: admin/admin works only for first-run setup")
        if u:
            check(bool(u.get("must_change_pw")),
                  "frozen: first run forces a secure password (must_change_pw=1)")
            stored = None
            conn = db.get_conn()
            stored = conn.execute(
                "SELECT password FROM users WHERE username='admin'").fetchone()[0]
            conn.close()
            check(str(stored).startswith("$2"),
                  "frozen: admin password stored as bcrypt hash")
        names = [r.get("username") for r in db.list_users_full()]
        check("admin123" not in names,
              "frozen: no demo account admin123 (weak default removed)")
        check("employe" not in names,
              "frozen: no demo account employe (weak default removed)")
        check(db.authenticate_user("admin123", "123") is None,
              "frozen: admin123/123 does not authenticate")
        check(db.authenticate_user("employe", "emp123") is None,
              "frozen: employe/emp123 does not authenticate")
        # الإجبار يبقى عبر إعادة init_db (لا يُلغى)
        db.init_db()
        u2 = db.authenticate_user("admin", "admin")
        check(u2 is not None and bool(u2.get("must_change_pw")),
              "frozen: forced-change flag survives re-init")
        # أول تشغيل: تغيير كلمة آمنة يزيل الافتراضي نهائياً
        db.set_user_password(u["id"], "Str0ng!Pass99", must_change=False)
        check(db.authenticate_user("admin", "admin") is None,
              "frozen: default password gone after the forced change")
        u3 = db.authenticate_user("admin", "Str0ng!Pass99")
        check(u3 is not None and not u3.get("must_change_pw"),
              "frozen: new secure password works, flag cleared")
        db.init_db()
        check(db.authenticate_user("admin", "Str0ng!Pass99") is not None,
              "frozen: custom password preserved across init_db")
        # قاعدة قديمة: كلمة افتراضية بلا علم → init_db يفرض التغيير
        conn = db.get_conn()
        conn.execute("UPDATE users SET password=?, must_change_pw=0 WHERE username='admin'",
                     (db.sec.hash_password("admin"),))
        conn.commit()
        conn.close()
        db.init_db()
        u4 = db.authenticate_user("admin", "admin")
        check(u4 is not None and bool(u4.get("must_change_pw")),
              "frozen: legacy default re-flagged for forced change")
        check("admin" in open(__file__, encoding="utf-8").read(),
              "sanity")
        # حماية مسار الإنتاج: نص الإلزام موجود في main.py (نافذة إجبارية)
        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        check("تغيير كلمة السر إلزامي" in main_src
              and "_force_new_password" in main_src,
              "frozen: forced password-change dialog wired at login")
    except Exception:
        traceback.print_exc()
        errors.append("frozen scenario crashed")
    finally:
        sys.frozen = False

    print("=== LOGIN TEST RESULT ===")
    if errors:
        print("FAIL (%d):" % len(errors))
        for m in errors:
            print(" - %s" % m)
        sys.exit(1)
    print("ALL OK")


if __name__ == "__main__":
    main()
