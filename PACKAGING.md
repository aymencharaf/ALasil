# تغليف ALASIL (POS + أدوات البائع)

## التشغيل من المصدر
```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt   # (لينكس: .venv/bin/pip)
.venv/bin/python main.py                        # الواجهة
.venv/bin/python "ALASIL ACTIV/license_gen.py"  # أداة كود التفعيل (للبائع فقط)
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

## التفعيل (بدون Ed25519)
- **الفترة التجريبية:** 3 أيام من أول تشغيل — تُحفظ `first_run` في
  `%APPDATA%/ALASIL/license.json` (أذونات 600، مُستثنى في `.gitignore`).
  البرنامج يعمل كاملاً خلالها بدون أي تفعيل.
- **الكود الثابت:** `AL3-3BV6-NU7P-9P77` — كود واحد لكل النسخ، غير حساس لحالة
  الأحرف، يُدخل من شاشة التفعيل (بعد انتهاء المدة) أو من الإعدادات ← 5) الحساب
  والترخيص (تفعيل مبكر من عند المدير).
- **حالة الملف:** `{first_run, activated, activated_at}` — الملفات التالفة أو القديمة
  (صيغة AL2) تُصلَح تلقائياً إلى فترة تجريبية جديدة.
- **لا مفاتيح ولا توقيع:** `license.py` لا يستورد `cryptography` ولا يحمل مفاتيح
  عامة. الملفات القديمة (`license_private.pem` + `.pass`) محفوظة للتطوير فقط.
- تحقّق قبل التسليم:
```
grep -r "PRIVATE KEY" dist/   # يجب ألا يجد شيئاً (عدا مراجع عامة كاذبة في مكتبات Qt)
```
## أداة توليد المفاتيح (ALASIL_KeyGen)
- المصدر: `ALASIL ACTIV/keygen.py` — **مستقلة تماماً** (لا تستورد `license.py`
  ولا تقرأ أي ملفات المشروع؛ تعمل من أي مجلد مثل USB).
- تولّد `license_private.pem` (مشفّر) + `license_private.pem.pass` بجانبها،
  تعرض المفتاح العام جاهزاً للنسخ (أداة قديمة — التفعيل لا يستخدم المفاتيح الآن)،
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
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_license_test.py   # 63 فحصاً: الفترة التجريبية + الكود + طلب التفعيل
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_login_test.py
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_ui_smoke.py
```
- `_license_test` يغطي: دورة الفترة التجريبية، الكود (صحيح/خاطئ)، شاشة التفعيل، الإعدادات، وسلامة DB.

## شاشات
الواجهة تتكيف مع حجم النافذة (تخطيط مرن). حجم الخط الافتراضي ≥ 15 من الإعدادات.
