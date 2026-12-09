# تغليف ALASIL (POS + مولّد التراخيص)

## التشغيل من المصدر
```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt   # (لينكس: .venv/bin/pip)
.venv/bin/python main.py                        # الواجهة
.venv/bin/python "ALASIL ACTIV/license_gen.py"  # مولّد التراخيص (للبائع فقط)
```

## بناء الملف التنفيذيين (ويندوز)
```
pip install pyinstaller
pyinstaller --noconfirm "ALASIL POS.spec"          # → dist\ALASIL POS\ALASIL POS.exe (مجلد)
pyinstaller --noconfirm "ALASIL_License_Gen.spec"  # → dist\ALASIL_License_Gen.exe (ملف واحد)
```
- على ويندوز يأخذ PyInstaller `python311.dll` تلقائياً من الـ venv — لا يحتاج أي إعداد إضافي.
- المفاتيح والبيانات تُنسخ من المواضع الموضّحة في `*.spec` (styles.qss، assets، business_types.json).

### ملاحظات بناء لينكس (بيئة الاختبار هذه)
- libpython يُبنى من مصدر CPython 3.11.2 مع `--enable-shared` + وحدات builtin الـ61 عبر
  `Modules/Setup.local` (بما فيها `zlib` المرتبط بـ libz.fPIC و`pyexpat`/`_elementtree`)،
  ويُنسخ إلى `_stubs/` — ثم:
```
LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/pyinstaller --noconfirm "ALASIL POS.spec"
LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/pyinstaller --noconfirm "ALASIL_License_Gen.spec"
```
- `_stubs/` يحوي أيضاً stubs Qt/offscreen للاختبار بلا شاشة (مُهمل في git):
```
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs timeout 6 "dist/ALASIL POS/ALASIL POS"
```

## أمن التراخيص
- الصيغة: `AL2.<payload b64url>.<signature b64url>` — توقيع Ed25519، payload يحوي
  `{v, customer, machine, issued, days}` و`days=0` = Lifetime.
- **المفتاح الخاص**: `ALASIL ACTIV/license_private.pem` (+ `license_private.pem.pass`)
  — أذونات 600، مُستثناة في `.gitignore` (`*.pem` / `*.pass`).
  **لا يدخل أبداً حزمة الزبون** ولا GitHub.
- **المفتاح العام**: `license_public.txt` و`license.py` (`_PUBLIC_KEYS_B64`) — التحقق فيه
  يقبل المفتاح الحالي + المفتاح القديم (المُوثّق في `license.py`) ليبقى التراخيص السابقة سارية.
- حزمة الزبون (`ALASIL POS`) تحتوي المفتاح العام فقط. تحقّق قبل التسليم:
```
grep -r "PRIVATE KEY" dist/   # يجب ألا يجد شيئاً (عدا مراجع عامة كاذبة في مكتبات Qt)
```
- المولّد يوقّع ثم **يتحقق من التوقيع فوراً** قبل عرضه للمستخدم، ويقرأ المفتاح من
  `license_private.pem` بجواره (أو `ALASIL ACTIV/`) ويطلب كلمة المرور.

## أداة توليد المفاتيح (ALASIL_KeyGen)
- المصدر: `ALASIL ACTIV/keygen.py` — **مستقلة تماماً** (لا تستورد `license.py`
  ولا تقرأ أي ملفات المشروع؛ تعمل من أي مجلد مثل USB).
- تولّد `license_private.pem` (مشفّر) + `license_private.pem.pass` بجانبها،
  تعرض المفتاح العام جاهزاً للنسخ إلى `license.py` و`license_public.txt`،
  وتنسخ الملف القديم إلى `.bak_<timestamp>` تلقائياً قبل أي استبدال.
- البناء (ويندوز): `pyinstaller --noconfirm ALASIL_KeyGen.spec`
  → `dist\ALASIL_KeyGen.exe`.
- **لا تُرفق مع حزمة الزبون أبداً** — تُسلَّم يدوياً للبائع فقط.
- الاختبار: `.venv/bin/python tests/_keygen_test.py` (يتحقق من التشفير، رفض
  الاستبدال الصامت، النسخ الاحتياطي، وتدفّق الواجهة).

## قاعدة البيانات
- الوضع: SQLite WAL + busy_timeout.
- النسخ الاحتياطي من ERP يستخدم `sqlite3.backup` ثم `PRAGMA integrity_check`.
- لا تنسخ الملف يدوياً أثناء التشغيل إن أمكن؛ استخدم شاشة النسخ الاحتياطي.

## الاختبارات
```
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_license_test.py   # 81 فحص
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_login_test.py
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_ui_smoke.py
```
- فشل توليد الترخيص سابقاً كان لغياب `license_private.pem` (وليس خللاً في الكود).

## شاشات
الواجهة تتكيف مع حجم النافذة (تخطيط مرن). حجم الخط الافتراضي ≥ 15 من الإعدادات.
