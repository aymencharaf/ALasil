# خريطة ملفات ALASIL — أي ملف يخص أي برنامج

## 1) ALASIL POS — برنامج الزبون (نقاط البيع)

| الملف | الوصف |
|---|---|
| `main.py` | نقطة الدخول + الواجهة الرئيسية + شاشة التفعيل + نموذج طلب التفعيل (واتساب) |
| `license.py` | الفحص: فترة تجريبية3 أيام من أول تشغيل + كود التفعيل الثابت (بدون Ed25519) + `machine_id()` للعرض |
| `database.py` | SQLite (WAL) + النسخ الاحتياطي والفحص |
| `erp_pages.py` | صفحات ERP والتقارير |
| `wholesale_page.py` | بيع الجملة |
| `calculator.py` · `customer_card.py` · `receipt.py` · `qrlib.py` · `i18n.py` · `net_sync.py` · `security.py` · `spec_office.py` · `scanner_server.py` | وحدات مساعدة |
| `styles.qss` · `assets/` · `business_types.json` | بيانات الواجهة والصور والاختصاصات |
| `ALASIL POS.spec` | ملف بناء `ALASIL POS.exe` (PyInstaller) |
| `android_scanner/` | تطبيق الهاتف الماسح (Kotlin) |
| `requirements.txt` | اعتمادات Python |

## 2) أدوات البائع — `ALASIL ACTIV/` (لا تُوزَّع للعميل أبداً)

| الملف | الوصف |
|---|---|
| `license_gen.py` | **أداة كود التفعيل** (GUI) — تعرض الكود الثابت للنسخ وإرساله للعميل (بدون مفاتيح) |
| `keygen.py` | **ALASIL_KeyGen** — مولّد أزواج المفاتيح (GUI، مستقل) — أداة قديمة لم تعد مطلوبة للتفعيل |
| `license_private.pem` + `.pass` | المفتاح الخاص وكلمة مروره — مُستثناة من git (600) |
| `ALASIL_License_Gen.spec` · `ALASIL_KeyGen.spec` | ملفات بناء الأدوات (في الجذر) |

## 3) الاختبارات — `tests/`

| الملف | النطاق |
|---|---|
| `_license_test.py` | 63 فحصاً: الفترة التجريبية، الكود، شاشة التفعيل، الإعدادات، طلب التفعيل (واتساب)، DB |
| `_login_test.py` | تسجيل الدخول والصلاحيات |
| `_ui_smoke.py` | كل صفحات POS |
| `_keygen_test.py` | 23 فحصاً لـ ALASIL_KeyGen |

التشغيل:
```
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_license_test.py
```

## 4) أدوات التطوير — `tools/`

| الملف | الوصف |
|---|---|
| `_build_qt_stubs.py` | إعادة بناء stubs Qt المفقودة بعد إعادة ضبط البيئة |
| `_gen_keypair.py` | توليد زوج مفاتيح من سطر الأوامر (يرفض الاستبدال بدون FORCE=1) |
| `_shot_keygen.py` | لقطات شاشة offscreen لواجهة KeyGen → `_shots/` |

## 5) المستندات

`README.md` · `PACKAGING.md` · هذا الملف (`FILE_MAP.md`)

## 6) ملفات مُولَّدة محلياً — مُستثناة من git (لا تُرفع)

`.venv/` · `_stubs/` · `_shots/` · `dist/` · `build/` · `__pycache__/` ·
`*.pem` · `*.pass` · `license.json` · `*.db` · `activation_log.txt` · `receipts/` · `cards/`

## 7) نقل المفاتيح (يدوي)

`ALASIL_KEYPAIR_FOR_WINDOWS.zip` — أرشيف المفاتيح القديم للتسليم اليدوي للبائع.
لم يعد مطلوباً للتفعيل (التفعيل الآن بكود ثابت) — لا ترفعه إلى GitHub ولا ترسله لعميلك.
