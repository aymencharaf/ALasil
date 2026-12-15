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
| `ALASIL_License_Gen.spec` | ملف بناء أداة كود التفعيل (في الجذر) |

## 3) الاختبارات — `tests/`

| الملف | النطاق |
|---|---|
| `_license_test.py` | 63 فحصاً: الفترة التجريبية، الكود، شاشة التفعيل، الإعدادات، طلب التفعيل (واتساب)، DB |
| `_db_test.py` | 51 فحصاً وظيفياً: مبيعات/مخزون/عملاء/مشتريات/صندوق + نسخ واستعادة (على قاعدة مؤقتة) |
| `_login_test.py` | تسجيل الدخول والصلاحيات |
| `_ui_smoke.py` | كل صفحات POS |

التشغيل:
```
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_license_test.py
```

## 4) أدوات التطوير — `tools/`

| الملف | الوصف |
|---|---|
| `_build_qt_stubs.py` | إعادة بناء stubs Qt المفقودة بعد إعادة ضبط البيئة |

## 5) المستندات

`README.md` · `PACKAGING.md` · هذا الملف (`FILE_MAP.md`)

## 6) ملفات مُولَّدة محلياً — مُستثناة من git (لا تُرفع)

`.venv/` · `_stubs/` · `_shots/` · `dist/` · `build/` · `__pycache__/` ·
`*.pem` · `*.pass` · `license.json` · `*.db` · `activation_log.txt` · `receipts/` · `cards/`
