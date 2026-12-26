# خريطة ملفات ALASIL — أي ملف يخص أي برنامج

> *تحديث بتاريخ 2026-11-28: يعكس الملفات الفعلية في المستودع بعد المرحلةD
> (تكامل أجهزة الدفع) ومرحلة المخازن (ERP 2.0).*

## 1) ALASIL POS — برنامج الزبون (نقاط البيع)

| الملف | الوصف |
|---|---|
| `main.py` | نقطة الدخول + الواجهة الرئيسية + شاشة التفعيل + نموذج طلب التفعيل (واتساب) + تكامل TPE (`do_pay`/`_tpe_collect`/`_tpe_recovery_check`) |
| `license.py` | التحقق من AL2/Ed25519 بالمفتاح العام + تجربة 14 يوماً + ربط الجهاز والانتهاء؛ الحالة في AppData |
| `database.py` | SQLite (WAL) + النسخ الاحتياطي والفحص + الترحيلات + الاختصاصات كملف (`ensure_specs_file`) |
| `migrations.py` | محرك الترحيلات 0000–0010 (checksum · BEGIN IMMEDIATE · نسخة قبل الالتزام) |
| `warehouses.py` | طبقة المخازن: مخازن · تحويلات · جرد · أوامر شراء — المرآة المركزية `products.stock` |
| `payment_terminal/` | نظام تكامل أجهزة الدفع الإلكتروني (TPE) الموحّد — النواة + النقل + السجل + المحاكي + اليدوي + storage |
| `erp_pages.py` | صفحات ERP والتقارير |
| `wholesale_page.py` | بيع الجملة (بما فيه تكامل TPE) |
| `dashboard_page.py` | شاشة الdashboard والرسوم البيانية |
| `charts.py` | خلفيات الرسوم البيانية (`BarChartWidget`/`DonutChartWidget`) |
| `theme.py` · `ui_kit.py` | سمات الواجهة ومكونات واجهة موحّدة |
| `calculator.py` · `customer_card.py` · `receipt.py` · `qrlib.py` · `i18n.py` · `net_sync.py` · `security.py` · `spec_office.py` · `scanner_server.py` · `http_security.py` · `barcode_label.py` · `wa_reminder.py` · `audit.py` | وحدات مساعدة (الماسح الضوئي · الأمان/RPC · التذكيرات · التدقيق · الملصقات) |
| `styles.qss` · `assets/` · `business_types.json` · `specializations.json` · `top data/` | بيانات الواجهة والصور والاختصاصات والبيانات العلوية |
| `ALASIL POS.spec` | ملف بناء `ALASIL POS.exe` (PyInstaller) |
| `android_scanner/` | تطبيق الهاتف الماسح (Kotlin) |
| `requirements.txt` | اعتمادات Python |

### `payment_terminal/` (تكامل أجهزة الدفع — المرحلةD)

| الملف | الوصف |
|---|---|
| `base.py` | الأنواع والحالات والأخطاء (PaymentRequest/Result/Status · Capabilities) |
| `manager.py` | `TerminalManager`: منطق العملية الواحدة + منع التكرار + حماية `sent` + ربط الفاتورة |
| `storage.py` | `PaymentStore`: جدول `payment_transactions` (0011 المقترح) + write-ahead + استعلامات التسوية + `list_recovery`/`list_approved_unlinked` |
| `checkout.py` | طبقة التشغيل: المتجر المعزول `tpe_payments.db` + بوابات الإنتاج |
| `registry.py` · `simulator.py` · `manual.py` · `transports.py` · `config.py` | سجل المحولات + المحاكي + اليدوي + النقل (TCP/Serial/USB/Loopback) + إعدادات `pterm.*` |

## 2) أدوات البائع — `ALASIL ACTIV/` (لا تُوزَّع للعميل أبداً)

| الملف | الوصف |
|---|---|
| `license_gen.py` | **أداة البائع فقط** (GUI) — توقيع AL2 بمفتاح Ed25519 خاص خارج المستودع؛ لا تُضمّن في العميل |
| `ALASIL_License_Gen.spec` | ملف بناء أداة كود التفعيل (في الجذر) |

## 3) الاختبارات — `tests/`

| الملف | النطاق |
|---|---|
| `_license_test.py` · `_al2_license_test.py` · `_license_key_rotation_test.py` | الفترة التجريبية 14 يوماً · الكود الموقَّع AL2 · تدوير المفاتيح |
| `_db_test.py` | وظيفية المبيعات/المخزون/العملاء/المشتريات/الصندوق + نسخ واستعادة |
| `_warehouse_ops_test.py` · `_warehouse_concurrency_test.py` · `_warehouses_test.py` | طبقة المخازن + التزامن (خيطان + Barrier) |
| `_payment_terminal_test.py` · `_payment_storage_test.py` · `_payment_d3_core_test.py` · `_payment_d3_recovery_test.py` · `_payment_sale_integration_test.py` · `_payment_manual_test.py` · `_payment_settings_ui_test.py` | النواة/النقل/السجل + الاسترداد D3 + تكامل البيع |
| `_specs_d4_merge_test.py` · `_specs_file_test.py` | الاختصاصات كملف + تجميع تراث DB D4 |
| `_migration_0000_0001_test.py` … `_migration_0010_test.py` · `_migrations_engine_test.py` | الترحيلات 0000–0010 ومحركها |
| `_audit_test.py` · `_financial_txn_test.py` · `_stock_consistency_test.py` · `_decimal_stock_test.py` · `_invoice_ops_test.py` · `_receipt_templates_test.py` | التدقيق + المعاملات المالية + اتساق المخزون + الفواتير + الإيصالات |
| `_network_security_test.py` · `_network_release_gate_test.py` · `_security_review_extra_test.py` · `_http_security` (في الجذر) | أمان الشبكة/RPC + بوابات الإطلاق |
| `_scanner_release_gate_test.py` · `_scan_add_test.py` · `_scan_cart_thermal_test.py` · `_label_all_test.py` | الماسح الضوئي + الملصقات |
| `_session_release_gate_test.py` · `_lock_test.py` · `_login_test.py` · `_ui_smoke.py` · `_erp_ui_test.py` · `_top_data_test.py` · `_reminder_test.py` · `_wholesale_search_test.py` · `_failure_scenarios_test.py` · `_inno_iss_test.py` · `_commercial_release_gate_test.py` | بوابات الإطلاق + الواجهة + سيناريوهات الفشل |

التشغيل:
```
QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH=$PWD/_stubs .venv/bin/python tests/_license_test.py
```

## 4) أدوات التطوير — `tools/`

| الملف | الوصف |
|---|---|
| `release_guard.py` | حاجز الإطلاق (الفحص قبل الإصدار) |
| `_build_qt_stubs.py` | إعادة بناء stubs Qt المفقودة بعد إعادة ضبط البيئة |
| `_shot_*.py` | أدوات لقطة الواجهة (baseline/loaddb/reminders/reskin/after) |

## 5) المستندات

`README.md` · `PACKAGING.md` · `COMMERCIAL_RELEASE_GATE.md` ·
`SECURITY_REVIEW.md` · `SECURITY_REVIEW_EXTRA.md` · `FINAL_REPORT.md` (تقرير تاريخي —
نتائجه تخص جولة سابقة، راجع `CURRENT_VALIDATION_STATUS.md` للحالة الحالية) ·
`REDESIGN_REPORT.md` (تقرير تاريخي) · هذا الملف (`FILE_MAP.md`).

### وثائق `docs/`

| الملف | الوصف |
|---|---|
| `docs/validation_evidence/CURRENT_VALIDATION_STATUS.md` | **الحالة الحالية** للتحقق (27 PASS/24 BLOCKED/0 FAIL، إصلاحات D1–D4) — المرجع الحالي |
| `docs/validation_evidence/` | أدلة التحقق التاريخية (نتائج، سجّلات، `evidence_sha256`) — لا بيانات حساسة |
| `docs/DECIMAL_STOCK_COMPATIBILITY_REPORT.md` | تقرير تاريخي لتوافق الكميات العشرية (PR #38، لم يُدمَج) |
| `docs/ERP_2.0_DATABASE_DESIGN.md` | تصميم قاعدة بيانات ERP 2.0 |
| `docs/PR38_FINAL_REVIEW.md` | تقرير مراجعة تاريخي لـ PR #38 (لم يُدمَج) |
| `docs/FINAL_COMMERCIAL_RELEASE_REPORT.md` | تقرير الإصدار التجاري التاريخي (قرار NO-GO) |

## 6) ملفات مُولَّدة محلياً — مُستثناة من git (لا تُرفع)

`.venv/` · `_stubs/` · `_shots/` · `dist/` · `build/` · `__pycache__/` ·
`*.pem` · `*.pass` · `license.json` · `*.db` · `activation_log.txt` ·
`receipts/` · `cards/`
