"""C1/C2/C3 — أرصدة عشرية: حوار المنتج · شارة المخزون · مقارنة رقمية.

C1: حوار تعديل المنتج QDoubleSpinBox(3) بدل QSpinBox — بلا int(float(...)):
    فتح بقيمة0.500 دون تغيير → حفظ → إعادة فتح → الرصيد لا يزال0.500 ·
    ومنتج صحيح10 يبقى10 عبر الدورة نفسها.
C2: شارة المخزون تعرض الكسر:0.5 → «0.5 فقط» (لا «0»).
C3: المقارنة رقمية بهامش1e-6 + تحمل نص الأرصدة القديمة (بلا انهيار).
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_dec_")))

import database as db  # noqa: E402


def ok(msg):
    print(f"OK: {msg}")


def open_dialog(win, p, cap, click_save=False):
    """يفتح حوار المنتج مع التقاط حقل المخزون (exec مُستبدل لحظياً)."""
    from PySide6.QtWidgets import QDoubleSpinBox, QPushButton

    def fake_exec(dlg):
        spin = next((s for s in dlg.findChildren(QDoubleSpinBox)
                     if s.objectName() == "stockSpin"), None)
        cap["found"] = spin is not None
        if spin:
            cap["type"] = type(spin).__name__
            cap["decimals"] = spin.decimals()
            cap["value"] = spin.value()
            if click_save:
                btn = next((b for b in dlg.findChildren(QPushButton)
                            if b.text() == win.t("save")), None)
                cap["btn"] = btn is not None
                if btn:
                    btn.click()
        return 1

    info = mock.MagicMock()
    with mock.patch("main.QDialog.exec", fake_exec), \
         mock.patch("main.QMessageBox.information", info), \
         mock.patch("main.QMessageBox.warning"), \
         mock.patch("main.QMessageBox.critical"):
        win.edit_product(p)
    cap["saved"] = info.called


def badge_text(card):
    from PySide6.QtWidgets import QLabel
    texts = [l.text() for l in card.findChildren(QLabel)]
    return next((t for t in texts if "فقط" in t or t in ("متوفر", "Dispo")), None)


def main():
    db.init_db()
    user = db.apply_role_permissions(
        {"id": 1, "username": "admin", "display_name": "مدير النظام",
         "role": "admin", "permissions": "all"}
    )

    # ===== تجهيز منتجين: كسر0.500 وصحي10 =====
    db.upsert_category("عشري", "Decimal")
    cid = db.fetch_categories()[0]["id"]
    db.upsert_product({"sku": "DEC-F", "barcode": "DEC-F-050", "name_ar": "سكر بالكيلو",
                       "name_fr": "sucre", "category_id": cid, "price": 100, "cost": 80,
                       "stock": 0.5, "unit": "كيلو", "emoji": "📦"})
    db.upsert_product({"sku": "DEC-I", "barcode": "DEC-I-010", "name_ar": "علب ماء",
                       "name_fr": "eau", "category_id": cid, "price": 50, "cost": 40,
                       "stock": 10, "unit": "قطعة", "emoji": "📦"})
    p_frac = db.find_by_barcode("DEC-F-050")
    p_int = db.find_by_barcode("DEC-I-010")
    assert p_frac and float(p_frac["stock"]) == 0.5, p_frac
    assert p_int and float(p_int["stock"]) == 10, p_int
    ok("تجهيز منتجين:0.500 كسر +10 صحيح")

    # ===== نافذة رئيسية =====
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QFont
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))
    from main import MainWindow, ProductCard
    win = MainWindow(user)
    win.resize(1280, 720)
    win.show()
    app.processEvents()

    # ===== C1: فتح الحوار بالكسر دون تغيير → حفظ → إعادة فتح =====
    cap1 = {}
    open_dialog(win, p_frac, cap1, click_save=True)
    assert cap1.get("found"), "حقل stockSpin غير موجود في الحوار"
    assert cap1["type"] == "QDoubleSpinBox", f"C1 نوع الحقل: {cap1['type']}"
    assert cap1["decimals"] >= 3, f"C1 منازل عشرية: {cap1['decimals']}"
    assert abs(cap1["value"] - 0.5) < 1e-9, f"C1 القيمة عند الفتح: {cap1['value']}"
    assert cap1.get("btn") and cap1.get("saved"), "زر الحفظ لم ينفَّذ"
    ok(f"C1 فتح: {cap1['type']}({cap1['decimals']}) والقيمة0.500 دون تغيير")

    after_save = float(db.get_product(p_frac["id"])["stock"])
    assert after_save == 0.5, f"C1 الحفظ أتلف الرصيد: {after_save}"
    ok("C1 الحفظ: الرصيد0.500 كما هو (بدون int/تقريب)")

    cap2 = {}
    open_dialog(win, db.find_by_barcode("DEC-F-050"), cap2, click_save=False)
    assert cap2.get("found"), "إعادة الفتح: الحقل غير موجود"
    assert abs(cap2["value"] - 0.5) < 1e-9, f"C1 إعادة الفتح: {cap2['value']}"
    ok("C1 إعادة الفتح: القيمة لا تزال0.500")

    # ===== C1: منتج صحيح10 =====
    cap3 = {}
    open_dialog(win, p_int, cap3, click_save=True)
    assert cap3.get("found") and cap3["type"] == "QDoubleSpinBox" and cap3["decimals"] >= 3
    assert abs(cap3["value"] - 10.0) < 1e-9, f"C1 صحيح عند الفتح: {cap3['value']}"
    assert cap3.get("btn") and cap3.get("saved"), "زر الحفظ (صحيح) لم ينفَّذ"
    assert float(db.get_product(p_int["id"])["stock"]) == 10.0, "C1 الحفظ أتلف الصحيحة"
    cap4 = {}
    open_dialog(win, db.find_by_barcode("DEC-I-010"), cap4, click_save=False)
    assert cap4.get("found") and abs(cap4["value"] - 10.0) < 1e-9, \
        f"C1 صحيح إعادة الفتح: {cap4.get('value')}"
    ok("C1 منتج صحيح10: فتح/حفظ/إعادة فتح —10 بلا تغيير")

    # ===== C2: الشارة تعرض الكسر =====
    card = ProductCard(db.find_by_barcode("DEC-F-050"), "ar", lambda pr: None)
    bt = badge_text(card)
    assert bt == "0.5 فقط", f"C2 الشارة: {bt!r}"
    ok("C2 الشارة:0.5 → «0.5 فقط» (لا «0»)")

    # ===== C3: مقارنة رقمية + هامش1e-6 + نص قديم =====
    card_txt = ProductCard({"name_ar": "قديم", "name_fr": "ancien", "price": 5,
                            "stock": "0.5", "emoji": "📦"}, "ar", lambda pr: None)
    bt_txt = badge_text(card_txt)
    assert bt_txt == "0.5 فقط", f"C3 نص قديم: {bt_txt!r}"
    ok("C3: نص«0.5» يُعامل كسراً رقمياً بلا انهيار مقارنة")

    card_edge = ProductCard({"name_ar": "حد", "name_fr": "limite", "price": 5,
                             "stock": 5.0000004, "emoji": "📦"}, "ar", lambda pr: None)
    bt_edge = badge_text(card_edge)
    assert bt_edge is not None and "فقط" in bt_edge, f"C3 هامش داخل: {bt_edge!r}"
    card_over = ProductCard({"name_ar": "فوق", "name_fr": "dessus", "price": 5,
                             "stock": 5.00001, "emoji": "📦"}, "ar", lambda pr: None)
    bt_over = badge_text(card_over)
    assert bt_over in ("متوفر", "Dispo"), f"C3 هامش خارج: {bt_over!r}"
    ok("C3: هامش1e-6 —5.0000004 منخفض ·5.00001 متوفر · لا مقارنة نصية")

    print("ALL OK")


if __name__ == "__main__":
    main()
