"""اختبار ميزة تذكيرات الديون عبر WhatsApp — شامل المتطلبات الثمانية.

يفحص: الترحيل، التسجيل، الموعد، الإشعار (بلا تكرار)، فتح wa.me،
الدفع الجزئي، التسديد الكامل، التأجيل، الإيقاف/opt-out، والواجهة.
"""

import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(tempfile.mkdtemp(prefix="rem_test_"))

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok: {name}")
    else:
        FAIL += 1
        print(f"  FAIL: {name}  {detail}")


def main():
    import database as db
    db.init_db()

    # ----------1 الترحيل الآمن ----------
    conn = db.get_conn()
    tables = {
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'debt_reminder%'"
        ).fetchall()
    }
    check("جداول الترحيل موجودة",
          tables >= {"debt_reminders", "debt_reminder_log"}, str(tables))
    # البيانات القديمة سليمة (العملاء لم يُمسّوا)
    n_cust_before = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    check("جدول العملاء موجود", n_cust_before >= 1)

    # ---------- عملاء تجريبيون ----------
    conn.execute(
        "INSERT INTO customers (code,name,phone,debt,created_at) "
        "VALUES ('W1','أحمد بن علي','0550123456',7500,datetime('now'))")
    conn.execute(
        "INSERT INTO customers (code,name,phone,debt,created_at) "
        "VALUES ('W2','سارة مقرن','0661234567',3000,datetime('now'))")
    conn.commit()
    c1 = conn.execute("SELECT id FROM customers WHERE code='W1'").fetchone()[0]
    c2 = conn.execute("SELECT id FROM customers WHERE code='W2'").fetchone()[0]

    # ----------2 تسجيل دين + تذكير (اسم/هاتف/مبلغ تلقائي) ----------
    print("[1] التسجيل والموعد")
    rid = db.add_debt_reminder(c1, 7500, "2026-12-15",
                               remind_date="2026-11-28", note="تجربة")
    check("إنشاء تذكير", bool(rid))
    r0 = db.get_debt_reminder(rid)
    check("جلب الاسم/الهاتف/المبلغ تلقائياً",
          r0["cust_name"] == "أحمد بن علي"
          and r0["cust_phone"] == "0550123456"
          and abs(float(r0["remaining"]) - 7500) < 0.01,
          str(dict(r0))[:120])
    check("سجل الإنشاء",
          any(x["action"] == "created" for x in db.get_reminder_log(rid)))

    # ----------3 الموعد والإشعار بلا تكرار ----------
    print("[2] الموعد والإشعار")
    due = db.due_debt_reminders()
    check("المستحق اليوم يظهر", any(x["id"] == rid for x in due))
    db.mark_reminders_notified([int(x["id"]) for x in due])
    due2 = db.due_debt_reminders()
    check("منع تكرار الإشعار (نفس اليوم)",
          not any(x["id"] == rid for x in due2))
    check("سجل notified واحد فقط",
          sum(1 for x in db.get_reminder_log(rid)
              if x["action"] == "notified") == 1)

    # ----------4 الدفع الجزئي ----------
    print("[3] الدفع الجزئي")
    db.pay_debt(c1, 2500)
    r = db.get_debt_reminder(rid)
    check("المتبقي يتحدث بعد دفعة جزئية (5000)",
          abs(float(r["remaining"]) - 5000) < 0.01, str(r["remaining"]))

    # ----------5 التأجيل ----------
    print("[4] التأجيل")
    db.postpone_debt_reminder(rid, "2027-06-01")
    r = db.get_debt_reminder(rid)
    check("موعد جديد + حالة مؤجل",
          r["remind_date"] == "2027-06-01" and r["status"] == "postponed")
    check("المؤجل خارج قائمة المستحق",
          not any(x["id"] == rid for x in db.due_debt_reminders()))
    check("سجل التأجيل",
          any(x["action"] == "postponed" for x in db.get_reminder_log(rid)))

    # ----------6 التسديد الكامل ----------
    print("[5] التسديد الكامل")
    db.pay_debt(c1, 5000)
    n_settled = db.settle_paid_reminders()
    r = db.get_debt_reminder(rid)
    check("إيقاف تلقائي + حالة paid",
          r["status"] == "paid" and int(r["enabled"]) == 0,
          f"{r['status']}/{r['enabled']}")
    check("لا إعادة إيقاف (بلا تكرار)", db.settle_paid_reminders() == 0)
    check("سجل paid_auto",
          any(x["action"] == "paid_auto" for x in db.get_reminder_log(rid)))

    # ----------7 الإيقاف واحترام رغبة العميل ----------
    print("[6] الإيقاف / opt-out")
    rid2 = db.add_debt_reminder(c2, 3000, "2026-12-01")
    db.stop_debt_reminder(rid2, opt_out=True)
    r2 = db.get_debt_reminder(rid2)
    check("إيقاف + opt_out",
          int(r2["enabled"]) == 0 and int(r2["opt_out"]) == 1)
    rid3 = db.add_debt_reminder(c2, 1000, "2026-12-05")
    r3 = db.get_debt_reminder(rid3)
    check("إنشاء جديد بعد opt_out = موقوف (احترام الرغبة)",
          int(r3["enabled"]) == 0, str(r3["enabled"]))

    # ----------8 الهاتف + رسالة wa.me ----------
    print("[7] الهاتف والرسالة")
    import wa_reminder as wa
    check("0550 → +213", wa.normalize_phone("0550123456") == "213550123456")
    check("+213 مع مسافات", wa.normalize_phone("+213 550 123 456") == "213550123456")
    check("00213", wa.normalize_phone("00213661234567") == "213661234567")
    check("رقم قصير/فارغ غير صالح",
          not wa.valid_phone("12345") and not wa.valid_phone("") and not wa.valid_phone("abc"))
    msg = wa.reminder_message("أحمد", 5000, "2026-12-15", "متجر النور")
    check("الرسالة تحوي الاسم والمبلغ والاستحقاق والمتجر",
          all(x in msg for x in ("أحمد", "5,000.00", "2026-12-15", "متجر النور")))
    link = wa.wa_link("0550123456", msg)
    check("رابط wa.me الرسمي",
          link.startswith("https://wa.me/213550123456?text="), link[:44])

    # ----------9 الواجهة: الصفحة + فتح المحادثة + تأكيد المدير ----------
    print("[8] الواجهة و wa.me")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtGui import QFont, QDesktopServices
    from PySide6.QtCore import QUrl
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))
    user = db.apply_role_permissions(
        {"id": 1, "username": "admin", "display_name": "م",
         "role": "admin", "permissions": "all"})
    from main import MainWindow
    win = MainWindow(user)
    win.resize(1280, 800)
    # كتم الفحص المجدول مؤقتاً (يلتقط الحدث اليدوي لاحقاً)
    win._suppress_rem_check = True
    win.show()
    app.processEvents()

    check("صفحة تذكيرات الديون موجودة في المكدس",
          win.pages.count() >= 11 and win.pages.count() - 1 == 10,
          str(win.pages.count()))
    win.goto_page(10)
    app.processEvents()
    check("جدول التذكيرات موجود", hasattr(win, "rem_table"))
    check("اسم القائمة بالعربية",
          win.nav_label("reminders") == "تذكيرات الديون")
    check("أيقونة القائمة",
          win._nav_icon("reminders") == "\U0001f7e2")

    # عميل حي للإرسال
    conn.execute(
        "INSERT INTO customers (code,name,phone,debt,created_at) "
        "VALUES ('W3','منير شريف','0770112233',4000,datetime('now'))")
    conn.commit()
    c3 = conn.execute("SELECT id FROM customers WHERE code='W3'").fetchone()[0]
    rid4 = db.add_debt_reminder(c3, 4000, "2026-12-10")
    win.reload_reminders()
    app.processEvents()
    check("الصفحة تعرض التذكيرات", win.rem_table.rowCount() >= 1,
          str(win.rem_table.rowCount()))

    opened = {}
    orig_open = QDesktopServices.openUrl
    orig_q = QMessageBox.question
    QDesktopServices.openUrl = staticmethod(
        lambda u: opened.setdefault("url", u.toString()) or True)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    try:
        win.send_reminder_wa(rid4)
    finally:
        QDesktopServices.openUrl = orig_open
        QMessageBox.question = orig_q
    u = opened.get("url", "")
    check("فتح محادثة wa.me بالصيغة الدولية",
          u.startswith("https://wa.me/213770112233?text="), u[:52])
    check("الرسالة داخل الرابط مشفرة وتحوي المبلغ",
          "4%2C000" in u or "4000" in u, u[-60:])
    r4 = db.get_debt_reminder(rid4)
    check("تأكيد المدير (نعم) → الحالة sent",
          r4["status"] == "sent", str(r4["status"]))
    check("سجل الإرسال",
          any(x["action"] == "sent" for x in db.get_reminder_log(rid4)))

    # ----------10 إشعار التشغيل: يظهر مرة واحدة فقط ----------
    print("[9] إشعار التشغيل بلا تكرار")
    conn.execute(
        "INSERT INTO customers (code,name,phone,debt,created_at) "
        "VALUES ('W4','ليلى قادري','0555998877',2000,datetime('now'))")
    conn.commit()
    c4 = conn.execute("SELECT id FROM customers WHERE code='W4'").fetchone()[0]
    rid5 = db.add_debt_reminder(c4, 2000, "2026-11-28",
                                remind_date="2026-11-28")
    win._suppress_rem_check = False
    win._check_debt_reminders()
    app.processEvents()
    toasts = [d for d in app.topLevelWidgets()
              if getattr(d, "windowTitle", lambda: "")() == "تذكيرات الديون المستحقة"]
    check("إشعار غير حاجب ظهر", len(toasts) >= 1 and not toasts[0].isModal(),
          f"count={len(toasts)}")
    for d in toasts:
        d.close()
    win._check_debt_reminders()  # الاستدعاء الثاني في نفس اليوم
    app.processEvents()
    vis = [d for d in app.topLevelWidgets()
           if getattr(d, "windowTitle", lambda: "")() == "تذكيرات الديون المستحقة"
           and d.isVisible()]
    check("لا تكرار الإشعار في نفس اليوم", len(vis) == 0, str(len(vis)))
    log5 = db.get_reminder_log(rid5)
    check("سجل notified مرة واحدة فقط",
          sum(1 for x in log5 if x["action"] == "notified") == 1,
          str([x["action"] for x in log5]))

    # ----------11 الترحيل لا يمسّ البيانات القديمة ----------
    print("[10] سلامة البيانات القديمة")
    n_after = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    check("عدد العملاء لم ينقص", n_after >= n_cust_before)
    w1_debt = conn.execute("SELECT debt FROM customers WHERE code='W1'").fetchone()[0]
    check("رصيد W1 بعد التسديد = 0 (دفعتان7500)", float(w1_debt) == 0.0,
          str(w1_debt))

    print(f"\nRESULT: PASS={PASS} FAIL={FAIL}")
    print("ALL OK" if FAIL == 0 else "HAS FAILURES")
    return FAIL


if __name__ == "__main__":
    try:
        sys.exit(1 if main() else 0)
    except Exception:
        traceback.print_exc()
        sys.exit(2)
