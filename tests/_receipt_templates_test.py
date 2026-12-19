"""اختبار نماذج الفاتورة الاحترافية الخمسة.

يفحص: أسماء/معرفات جديدة محفوظة · محتوى كل نموذج (رأس/بيانات/جدول/
إجماليات/مدفوع-باقي/حالة/QR/شكراً) · معرف مجهول يعود ل teel ·
معاينة PNG · شارة الحالة الملوّنة.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_rcpt_")))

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
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QFont
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))

    import receipt
    from receipt import TEMPLATES, receipt_html, sample_sale, render_preview_png

    # =====1 قائمة النماذج =====
    print("[1] قائمة النماذج")
    ids = [t["id"] for t in TEMPLATES]
    check("5 نماذج بنفس المعرفات المحفوظة",
          ids == ["teal", "navy", "contractor", "orange", "gold"], str(ids))
    old_names = {"فواتير Teal", "شركة كحلي", "مقاولات", "برتقالي + QR", "خدمات ذهبية"}
    check("أسماء جديدة مختلفة عن القديمة",
          all(t["name"] not in old_names for t in TEMPLATES),
          str([t["name"] for t in TEMPLATES]))
    check("وصف لكل نموذج", all(t.get("desc") for t in TEMPLATES))

    # =====2 محتوى كل نموذج =====
    print("[2] محتوى النماذج")
    sale, items = sample_sale()
    sale2 = dict(sale, invoice_no="INV-PAID-002", paid=3500.0, change_due=305.0,
                 status="returned", payment_method="credit")
    for t in TEMPLATES:
        html = receipt_html(sale, items, "كاشير الاختبار", "ar", t["id"])
        checks = [
            ("store", "ALASIL POS" in html),
            ("invoice no", "INV-MODEL-001" in html),
            ("meta رقم", "رقم الفاتورة" in html),
            ("جدول", ("الوصف" in html or "الصنف" in html) and "الكمية" in html),
            ("إجمالي بارز", "الإجمالي المستحق" in html and "3,195.00" in html),
            ("مدفوع/خصم/ضريبة", "المدفوع" in html and "الخصم" in html and "الضريبة" in html),
            ("حالة مكتمل", "مكتمل" in html),
            ("شكراً", "شكراً" in html),
            ("طريقة الدفع", "نقداً" in html),
        ]
        bad = [n for n, ok in checks if not ok]
        check(f"نموذج {t['id']} مكتمل", not bad, str(bad))

    # =====3 حالة مرتجع + باقي + آجل =====
    print("[3] حالة مرتجع + مدفوع/باقي")
    for t in TEMPLATES:
        html = receipt_html(sale2, items, "كاشير", "ar", t["id"])
        check(f"{t['id']}: شارة مرتجع حمراء", "مرتجع" in html and "#dc2626" in html)
        check(f"{t['id']}: الباقي معروض", "الباقي" in html and "305.00" in html)
        check(f"{t['id']}: آجل", "آجل" in html)

    # =====4 معرف مجهول → teal (بلا تكرار لانهائي) =====
    print("[4] معرف مجهول")
    html = receipt_html(sale, items, "c", "ar", "unknown-tpl")
    check(" Falls back to teal", "INVOICE" in html and "0f766e" in html)

    # =====5 QR ورابط الفاتورة =====
    print("[5] QR / الرابط")
    html = receipt_html(sale, items, "c", "ar", "teal")
    check("رابط الفاتورة في التذييل", "/i/INV-MODEL-001" in html)

    # =====6 معاينة PNG لكل نموذج =====
    print("[6] معاينات PNG")
    out_dir = Path(os.environ["APPDATA"]) / "ALASIL" / "receipts"
    for t in TEMPLATES:
        p = render_preview_png(sale, items, "كاشير", "ar", t["id"],
                               path=out_dir / f"prev_{t['id']}.png")
        check(f"معاينة {t['id']}", p.is_file() and p.stat().st_size > 5000,
              str(p))

    print(f"\nRESULT: PASS={PASS} FAIL={FAIL}")
    print("ALL OK" if FAIL == 0 else "HAS FAILURES")
    return FAIL


if __name__ == "__main__":
    sys.exit(main())
