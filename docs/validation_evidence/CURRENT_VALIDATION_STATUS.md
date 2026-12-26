# ALASIL POS — الوضع الحالي للتحقق (Current Validation Status)

**التاريخ:** 2026-11-28 · **الفرع:** `arena/873a2a5b-alasil` · **HEAD:** `c540201f2a9ba3d5dd021838b813f8c20d9dd6d1` (نقطة الأساس، لا commits لاحقة)
**حالة مساحة العمل:** **162 ملفاً غير ملتزم** (26 مُعدَّل مُتتبَّع + 136 جديد غير مُتتبَّع)
**هذا التقرير هو المرجع للحالة الحالية.** التقرير التاريخي `FINAL_REPORT.md` يوثّق جولة سابقة فقط.

---

## 1) الوضع الحالي المختصر

| البند | الحالة الحالية |
|---|---|
| HEAD | `c540201f2a9ba3d5dd021838b813f8c20d9dd6d1` (نقطة الأساس) |
| commits لاحقة فوق HEAD | **0** (لا commit/push/merge في الحالة الحالية) |
| نتيجة الاختبار الحالية | **27 PASS / 24 BLOCKED / 0 FAIL** (من 51 اختباراً) |
| سبب الـ24 BLOCKED | بيئي: `libGL.so.1` مفقود → اختبارات Qt/PySide6 لا تُشغَّل (**لم تُحتسب PASS**) |
| إصلاحات D1–D4 | **موجودة في مساحة العمل ومُوثَّقة أدناه (تم التحقق منها مستقلاً)** |
| بناء PyInstaller / Inno Setup فعلي | **لم يُنفَّذ** (بيئة Linux، لا Inno/Windows) |
| اختبارات Windows الفعلية | **لم تُنفَّذ** |
| جاهزية الإصدار التجاري | **لا تُدَّعى** — هذه نتيجة تحقق بيئي، ليست شهادة إصدار |

## 2) نتيجة الاختبار الحالية (التصنيف)

تم تشغيل كل الاختبارات الممكنة في البيئة الحالية (`QT_QPA_PLATFORM=offscreen`، `PYTHONPATH=deps`):

- **27 PASS / 0 FAIL / 24 BLOCKED** (من أصل 51 اختباراً).
- **PASS** تشمل: كل الترحيلات 0000–0010 + المحرك، `_db_test`, `_audit_test`, `_financial_txn_test`,
  `_stock_consistency_test`, `_warehouse_ops/concurrency/warehouses`, `_payment_terminal/storage/manual`,
  `_payment_d3_core`, `_specs_d4_merge`, `_network_security/release_gate`, `_failure_scenarios`, `_inno_iss`,
  `_migrations_engine`.
- **24 BLOCKED:** كلها سببها **بيئي** (`libGL.so.1: cannot open shared object file` → `QApplication`) —
  اختبارات Qt/PySide6. **لم تُحتسب PASS**، وليست فشلاً في الكود. تم التحقق من سبب كل واحدة.
- `git diff --check` → **نظيف (rc=0)**.
- AST على 80 ملف .py مرشح → **0 أخطاء نحوية**.

## 3) إصلاحات D1–D4 — نتائج التحقق المستقل

تم التحقق من كل عيب **بمسابر مستقلة** (خارج اختبارات الإصلاح، في `/tmp/alasil_review_probes/`):

| العيب | الموضع | الاختبار المستقل | النتيجة الفعلية | عدم التكرار |
|---|---|---|---|---|
| **D1** `send_transfer` | `warehouses.py` (`BEGIN IMMEDIATE` + تحديث شرطي بفحص `rowcount`) | خيطان + `Barrier` على نفس التحويل | نجاح واحد، رفض واحد | stock خُصم مرة واحدة؛ حركات=2؛ حالة `sent`=1 |
| **D2** `approve_inventory` | `warehouses.py` (`BEGIN IMMEDIATE` + تحديث شرطي) | خيطان + `Barrier` على جلسة الجرد | نجاح واحد، رفض واحد | الفرق طُبّق مرة واحدة؛ حركة=1؛ حالة=1 |
| **D2+** `receive_po` | `warehouses.py` (الخطة داخل `BEGIN IMMEDIATE` + تحديث شرطي) | خيطان + `Barrier` على أمر الشراء | نجاح واحد، رفض واحد | الاستلام طُبّق مرة واحدة؛ سند=1 |
| **D3** استرداد/ربط الدفع | `payment_terminal/storage.py` + `main.py` + `wholesale_page.py` | اعتماد→غير مرتبط→إعادة تشغيل→ربط | كل السيناريوهات PASS | لا إعادة إرسال تلقائي (charge 0==0)؛ لا فواتير وهمية؛ ربط مكرر آمن |
| **D4** تجميع تراث DB + مسار صور | `database.py` + `spec_office.py` | DB قديم، غياب كتالوج، frozen أول تشغيل، إعادة تشغيل | كل السيناريوهات PASS | IDs فريدة عبر 5 سيناريوهات؛ ROOT لم يُكتب؛ `relative_to(SPECDIR)` يعمل |

**النتيجة المستقلة:** **VERIFIED — ALL FOUR DEFECTS CLOSED** (تم التحقق من الجوهر؛ اختبارات التكامل Qt محجوبة بيئياً كما في البند2).

## 4) قيود التحقق الحالية (مُعلَنة)

- **`libGL.so.1`** مفقود في البيئة الحالية (شبكة apt مقيّدة — لا يُسمح إلا بـ github/pypi/npm)،
  لذا **24 اختباراً Qt/PySide6 محجوب** ولم تُنفَّذ. هذا **ليس** فشلاً في الكود.
- **بناء PyInstaller الفعلي:** **لم يُنفَّذ** (لم يُبنَ `.exe` في هذه البيئة).
- **ترجمة/تجربة Inno Setup:** **لم تُنفَّذ** (لا Inno في البيئة).
- **اختبارات Windows الفعلية:** **لم تُنفَّذ** (البيئة Linux فقط).
- **لا تُدَّعى جاهزية الإصدار التجاري** بناءً على نجاح اختبارات Linux هذه.

## 5) المرجعية

- التقرير التاريخي: `FINAL_REPORT.md` (جولة سابقة، نتائجها التاريخية فقط).
- أدلة التحقق التاريخية: `docs/validation_evidence/` (سليمة، لا بيانات حساسة، `evidence_sha256` محفوظ).
- هذه المقالة: `docs/validation_evidence/CURRENT_VALIDATION_STATUS.md` (الحالة الحالية).
