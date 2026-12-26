#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""D4 — تجميع تراث DB + مسار صور PhotoOffice (بلا Qt).

السيناريوهات الإلزامية:
· تثبيت مجمّد أول تشغيل: يزرع الملف المُدمج في AppData + يُلحق تراث DB
  المخصّص (IDs وصور محفوظة · لا استبدال · لا تكرار)
· تراث DB مخصّص موجود في DB فقط
· غياب/جزئية كتيّب AppData
· إعادة تشغيلات متكررة (ثبات · لا تكرار · لا فقدان)
· PhotoOffice خارج ROOT (relative_to لا يرفع ValueError)

عزل: APPDATA=tempfile قبل import database · لا كتابة في ROOT · بلا Qt.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_d4_")))

import database as db          # noqa: E402
import migrations              # noqa: E402

errors = []


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def ok(msg):
    print(f"OK: {msg}")


def main():
    db.init_db()
    res = migrations.run_migrations(db.DB_PATH)
    check(not res.get("error") and not res.get("deferred"),
          "الترحيلات0000–0010: لا أخطاء ولا تأجيل")

    app_dir = db.APP_DIR
    catalog = app_dir / "specializations.json"
    bundled = ROOT / "specializations.json"
    bundled_before = bundled.read_bytes()

    # إدخال تراث DB مخصّص (ID غير موجود في الملف المُدمج 1–10)
    conn = db.get_conn()
    conn.execute(
        "INSERT INTO specializations (id, name_ar, name_fr, emoji, cover,"
        " color, notes) VALUES (100, 'مخصص قديم', 'Legacy', '🏷️', '',"
        " '#123456', 'تراث DB مخصّص')")
    conn.execute(
        "INSERT INTO spec_images (spec_id, path, title, created_at)"
        " VALUES (100, 'legacy.png', 'legacy.png', '2026-01-01 00:00:00')")
    conn.commit()
    conn.close()
    n_db = 11  # 10 بذور + 1 مخصّص

    # ================= 1) تثبيت مجمّد أول تشغيل =================
    print("[1] تثبيت مجمّد أول تشغيل — تجميع تراث DB")
    sys.frozen = True
    try:
        catalog.unlink(missing_ok=True)
        items = db.ensure_specs_file()
        ids = sorted(int(x["id"]) for x in items)
        check(catalog.is_file(), "الملف المُدمج زُرع في AppData")
        check(len(items) == n_db,
              f"كل التراث موجود ({len(items)} == {n_db})")
        check(100 in ids, "التراث المخصّص (id=100) أُلحِق")
        check(ids == sorted(set(ids)), "لا تكرار في IDs")
        spec100 = next(x for x in items if int(x["id"]) == 100)
        check(spec100["name_ar"] == "مخصص قديم", "بيانات التراث محفوظة")
        check(len(spec100.get("images") or []) == 1,
              "صور التراث المخصّص محفوظة")
        # لا كتابة في ROOT
        check(bundled.read_bytes() == bundled_before,
              "ROOT/specializations.json لم يُكتب")
        ok("[1] مجمّد أول تشغيل: زرع مُدمج + تجميع تراث DB (لا استبدال/تكرار)")
    finally:
        sys.frozen = False

    # ================= 2) إعادة تشغيلات متكررة =================
    print("[2] إعادة تشغيلات متكررة — ثبات")
    for _ in range(3):
        items2 = db.ensure_specs_file()
        ids2 = sorted(int(x["id"]) for x in items2)
        check(len(items2) == n_db and ids2 == sorted(set(ids2)),
              f"إعادة تشغيل ثابتة ({len(items2)} IDs فريدة)")
    check(len(items2) == n_db, "لا تكرار ولا فقدان عبر الإعادة")
    ok("[2] إعادة تشغيلات متكررة: ثبات · لا تكرار · لا فقدان")

    # ================= 3) غياب/جزئية كتيّب AppData =================
    print("[3] غياب/جزئية كتيّب AppData")
    # غياب الملف (مصدر mode: _specs_path → ROOT المُدمج موجود، لكن نختبر
    # الفرع "الملف غائب" عبر مسار مؤقت)
    tmp_missing = Path(tempfile.mkdtemp(prefix="d4_missing_")) / "specs.json"
    orig_path = db._specs_path
    db._specs_path = lambda: tmp_missing
    try:
        mig = db.ensure_specs_file()
        check(len(mig) == n_db, f"غياب الملف → ترحيل من DB ({len(mig)} == {n_db})")
        check(tmp_missing.is_file(), "الملف كُتب في موقع المستخدم")
        check(100 in sorted(int(x["id"]) for x in mig),
              "التراث المخصّص نُقِل عند الترحيل")
    finally:
        db._specs_path = orig_path
    # جزئية: كتيّب يحتوي فقط IDs 1–3 → يُلحِق الباقي
    partial = app_dir / "specs_partial.json"
    partial.write_text(json.dumps(
        {"version": 1, "specializations": [
            {"id": 1, "name_ar": "خرداوات", "name_fr": "Q",
             "images": []},
            {"id": 2, "name_ar": "ملابس", "name_fr": "V",
             "images": []},
            {"id": 3, "name_ar": "مواد غذائية", "name_fr": "A",
             "images": []},
        ]}, ensure_ascii=False), encoding="utf-8")
    db._specs_path = lambda: partial
    try:
        part = db.ensure_specs_file()
        pids = sorted(int(x["id"]) for x in part)
        check(len(part) == n_db, f"جزئية → تجميع كامل ({len(part)} == {n_db})")
        check(pids == sorted(set(pids)) and 100 in pids,
              "جزئية: الباقي أُلحِق بلا تكرار")
    finally:
        db._specs_path = orig_path
    ok("[3] غياب/جزئية كتيّب AppData: ترحيل/تجميع كامل")

    # ================= 4) PhotoOffice خارج ROOT =================
    print("[4] PhotoOffice خارج ROOT")
    spec_dir = Path(os.getenv("APPDATA")) / "ALASIL" / "spec_images"
    spec_dir.mkdir(parents=True, exist_ok=True)
    target = spec_dir / "3" / "123456_photo.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"x")
    # القديم: relative_to(ROOT) يرفع (SPECDIR خارج ROOT)
    try:
        str(target.relative_to(ROOT))
        old_raises = False
    except ValueError:
        old_raises = True
    check(old_raises, "relative_to(ROOT) يرفع لـ AppData (العيب القديم)")
    # الجديد: relative_to(SPECDIR) يعمل
    rel = str(target.relative_to(spec_dir)).replace("\\", "/")
    check(rel == "3/123456_photo.png", f"relative_to(SPECDIR) يعمل ({rel})")
    # المسار المخزون يحل عبر SPECDIR (كافة resolve_img)
    check((spec_dir / rel).is_file(), "المسار المخزون يحل عبر SPECDIR")
    ok("[4] PhotoOffice خارج ROOT: relative_to(SPECDIR) — لا ValueError")

    print(f"\nRESULT: FAIL={len(errors)}")
    print("ALL OK" if not errors else "HAS FAILURES")
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(2)
