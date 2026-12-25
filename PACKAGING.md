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
  عامة. حُذفت الملفات القديمة (لم تعد مطلوبة).
- تحقّق قبل التسليم:
```
grep -r "PRIVATE KEY" dist/   # يجب ألا يجد شيئاً (عدا مراجع عامة كاذبة في مكتبات Qt)
```

## قاعدة البيانات
- الوضع: SQLite WAL + busy_timeout.
- النسخ الاحتياطي من ERP يستخدم `sqlite3.backup` ثم `PRAGMA integrity_check`.
- لا تنسخ الملف يدوياً أثناء التشغيل إن أمكن؛ استخدم شاشة النسخ الاحتياطي.

## الاختبارات
```
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_license_test.py   # 63 فحصاً: الفترة التجريبية + الكود + طلب التفعيل
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_db_test.py        # 51 فحصاً وظيفياً
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_login_test.py
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_ui_smoke.py
```
- `_license_test` يغطي: دورة الفترة التجريبية، الكود (صحيح/خاطئ)، شاشة التفعيل، الإعدادات، وسلامة DB.
- مسارات بيانات المستخدم: كلها في `%APPDATA%/ALASIL` (alasil.db، receipts، cards، spec_images، backups، license.json) — القاعدة القديمة بجانب البرنامج تُنقل تلقائياً عند أول تشغيل دون فقدان بيانات.

## شاشات
الواجهة تتكيف مع حجم النافذة (تخطيط مرن). حجم الخط الافتراضي ≥ 15 من الإعدادات.

---

## Inno Setup (المرحلةI) — `ALASIL_POS.iss`

1. ابنِ مخرجات PyInstaller أولاً: `pyinstaller "ALASIL POS.spec"` (تُنتج `dist/ALASIL POS/`).
2. افتح `ALASIL_POS.iss` في Inno Setup 6+ وابدأ Compile → `ALASIL_POS_Setup_1.0.0.exe`.

ضمانات مكتوبة في السكربت (وتحتفظ بها اختبارات `_inno_iss_test`):
- **AppId ثابت** → الترقية تثبيت فوق بلا إنشاء نسخة منفصلة.
- بيانات العميل في `{userappdata}\ALASIL` **لا تُلمس** عند التثبيت/الترقية/الإزالة.
- الإزالة تحذف البرنامج فقط؛ حذف البيانات بتصريح صريح (الافتراضي: إبقاء).
- لا SQL ولا ترحيلات من المُثبِّت — التطبيق نفسه يهيّئ/يرقّي قاعدته عند التشغيل.
