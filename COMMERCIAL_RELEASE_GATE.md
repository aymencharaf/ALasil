# ALASIL POS — التقرير النهائي لبوابة الأمن والإصدار التجاري

**التاريخ: 2026-11-28 · القرار: NO-GO / BLOCKED — غير جاهز للإصدار التجاري بالأدلة المتاحة.**

أُنجزت إصلاحات المصدر والاختبارات الموضحة أدناه. **لم يُبنَ ملف Windows، ولم
يُجرَ اختبار تثبيت/ترقية Windows أو مسح Android فعلي أو تكامل مصرفي فعلي.**
وجود موانع يمنع إعلان الجاهزية حتى لو نجحت اختبارات المصدر. هذا هو تقرير
هذه الجولة المعتمد؛ التقارير القديمة محفوظة كتاريخ، وليست إثباتاً لنتائج اليوم.

## 1. الحالة الفعلية قبل التنفيذ والقيود

- الفرع الحالي: `arena/873a2a5b-alasil`؛ HEAD الفعلي قبل وبعد العمل:
  `c540201f2a9ba3d5dd021838b813f8c20d9dd6d1`.
- الشجرة كانت تحتوي عملاً سابقاً معدلاً وغير متتبع؛ حُفظ كله ولم تُحذف ملفات
  موجودة عند بداية الجولة. لم ننفّذ Commit/Push/Merge/Release، ولم نبدّل الفرع.
- قُرئت الملفات الفعلية والتقارير الأربعة المطلوبة ووثائق `docs/` الثلاث:
  تصميم ERP 2.0، توافق الكسور، ومراجعة PR38. تتضمن بعض هذه الوثائق ادعاءات
  تاريخية تناقض الوضع الحالي، مثل اكتمال الاختبارات أو نظام التفعيل القديم.
- فُحصت ملفات الاختبارات الـ43 قبل تشغيلها: AST، الاستدعاءات، أماكن الكتابة،
  عزل APPDATA وقواعد البيانات. أُضيفت لاحقاً أربعة ملفات اختبارات مراجعة.
- الأساس المقاس: **41/43** عمليات ناجحة؛ الفاشلان مرتبطان بمفتاح البائع المفقود.
- البيئة: Linux، Python 3.11.2؛ PySide6 6.12.1، bcrypt 5.1.0، cryptography 51.0.1.
  لا Windows/PowerShell/Inno/ADB/Wine متاحة. استُخدمت stubs محلية لمكتبات Qt
  الأصلية المفقودة لتشغيل offscreen فقط؛ لا تصلح لبناء العميل أو اعتماد الرسوم.
- الاختبارات تستخدم قواعد وAPPDATA مؤقتة. ترحيلات الاختبار على fixtures فقط؛
  **لا قاعدة عميل ولا مخطط إنتاج ولا migrations جديدة ولا تغيير products.stock**.
  `migrations.py` و`warehouses.py` و`barcode_label.py` وشيفرة Android Kotlin
  مطابقة لبصمات بداية الجولة.

## 2. سجل المشاكل → الملف والدالة → الدليل

| ID | المشكلة والدالة المعنية | الإصلاح/النتيجة | الاختبار |
|---|---|---|---|
| S1 | `scanner_server.start`: fallback ثابت `local` عند فشل المصدر | **FIXED**: استثناء آمن قبل bind، ولا يُفتح منفذ عند فشل/غياب/فساد الرمز | `ScannerGate.test_start_failure_no_listener_no_fallback_no_secret` + `test_invalid_source_credentials_never_bind` |
| S2 | `start`: قراءة الرمز قبل التحقق من الخادم الحي | **FIXED**: قفل دورة الحياة؛ الرمز محفوظ على نسخة الخادم ولا يتغير بإعادة start | `test_stable_start_concurrency_and_stop_cleanup` |
| S3 | طابور غير محدود وفحص حجم غير ذري، وتكرار A/B/A يمر | **FIXED**: Queue بحد200، إدراج nonblocking، dedupe ذري قصير ومحدود الذاكرة | `test_dedupe_and_atomic_queue_cap` + `_network_security_test` |
| S4 | المصادقة الفاشلة لا تُعدّ ضمن rate؛ ضعف التحقق من التحكم/framing | **FIXED**: الحد قبل المصادقة،30 طلباً/10ث لكل IP لجميع GET/POST؛ JSON/طول/محارف تحكم/تكرار token/framing مرفوض | `test_rate_limit_wrong_tokens_reconnect_and_parallel` + `test_request_validation_and_error_redaction` |
| S5 | `Handler.do_GET /i/`: نص الاستثناء يظهر للعميل | **FIXED**:500 عام، بلا تفاصيل سرية؛ no-store/no-referrer/nosniff وCSP للفواتير | `test_request_validation_and_error_redaction` + `test_android_api_and_authenticated_invoice` |
| S6 | `stop`: socket/queue/token باقية، وطلب قيد التنفيذ قد يضيف بعد الإيقاف | **FIXED**: server_close، مسح الحالة، وعلم إيقاف يمنع الإدراج المتأخر | `test_stable_start_concurrency_and_stop_cleanup` + `test_inflight_request_cannot_enqueue_after_stop` |
| S7 | فشل bind أو ADB قد يكشف تفاصيل استثناء | **FIXED**: رسائل عامة؛ بيانات الرمز لا تُنشر عند فشل bind | `test_bind_failure_does_not_publish_credentials` + فحص المصدر |
| A1 | `database._CURRENT_USER`: هوية عامة مشتركة بين الخيوط | **FIXED**: ContextVar، نسخ الهوية، user_context مؤقت | `SessionGate.test_two_simultaneous_identities_do_not_bleed` |
| A2 | غياب الجلسة بعد الإغلاق يمنح صلاحيات أدوات None | **FIXED**: clear_current_user يترك signed-out مرفوضاً؛ closeEvent يصفّره حتى عند فشل الإيقاف | `test_trusted_none_employee_admin_self_and_logout` + `test_ui_scanner_failure_is_reported_and_session_cleared` |
| A3 | `set_setting`: scan_token غير محمي/غير مصنف سراً | **FIXED**: ضمن SENSITIVE_SETTINGS، وتدقيق المفتاح فقط بلا القيمة | `test_trusted_none_employee_admin_self_and_logout` + اختبارات التدقيق القائمة |
| N1 | `net_sync.Handler`: exceptions وmac غير ASCII وargs غير صحيحة | **FIXED**: تنقيح الأخطاء، تحقق الأنواع والأطوال قبل العمليات، والتحقق من args/kwargs قبل قراءة المفاتيح الحساسة | `NetworkGate.test_malformed_auth_and_arguments_are_safe_errors` + `test_allowlist_sensitive_keys_and_error_redaction` |
| N2 | عدد خيوط HTTP ومدة القراءة غير محدودين | **FIXED**: `http_security.BoundedHTTPServer` مشترك،32 worker،503 عند الإشباع،5ث للقراءة، وسجلات عامة | `test_worker_bound_returns_503_and_recovers`؛ حدود الذاكرة أيضاً على جداول rate |
| B1 | `restore_db`: نسخ ملفات SQLite مباشرة مع WAL | **FIXED**: snapshot عبر SQLite Backup API للمصدر والهدف وللنسخة قبل الاستعادة؛ فحص schema توافق قراءة فقط | `test_live_wal_restore_and_before_restore_snapshot` + `_db_test` + `_audit_test` |
| L1 | ملف حالة token غير نصي يسبب exception | **FIXED**: رفض النوع/الحجم غير الصحيح؛ الأيام لا تزيد عن14 عند تاريخ مستقبل | `CommercialGate.test_isolated_signed_plans_binding_expiry_and_corrupt_state` |
| L2 | `ensure_vendor_key`: ملف خاص تالف قد يُستبدل بمفتاح جديد | **FIXED**: لا استبدال؛ إنشاء حصري O_EXCL وبصلاحيات0600 على POSIX؛ فشل واضح في GUI | `test_vendor_corrupt_key_is_never_overwritten_and_creation_is_private` |
| R1 | `receipt_html/thermal_receipt_html`: إدخال نصوص مخزنة في HTML بلا escaping | **FIXED**: escaping للنصوص، ترميز رابط الفاتورة، وحصر مسارات تصدير الفواتير داخل receipts | `test_receipts_escape_stored_text_and_confine_export_paths` |
| R2 | الاختبار الحراري يفشل عشوائياً | **FIXED**: إضافة alt='QR'؛ كان الاختبار يعتمد عرضياً على وجود qr داخل Base64، لا على خلل مثبت بمولد QR | `test_thermal_qr_has_deterministic_accessible_label` + `_scan_cart_thermal_test` الأصلي دون تعديل |
| T1 | `TerminalManager`: نص استثناء النقل يُحفظ في سجل الدفع | **FIXED**: رسائل فشل آمنة دون نص الاستثناء؛ الحالات وقرارات الدفع لم تتغير | `test_tpe_exception_text_not_persisted_and_unknown_never_resent` |
| W1 | `_specs_path/_top_data_dir`: كتابة الكتالوجات تحت مجلد تثبيت frozen | **FIXED على مستوى المصدر**: AppData، بذر أول مرة دون استبدال تخصيصات الترقية؛ إضافة seed الاختصاصات إلى spec | `test_frozen_catalogs_use_appdata_without_overwriting_on_upgrade` |
| W2 | `main`: سياسة High DPI بعد إنشاء QApplication | **FIXED**: نقل النداء قبله؛ زال تحذير startup؛ نص انتهاء التجربة المتبقي أصبح ديناميكياً | `test_startup_dpi_policy_precedes_application_and_trial_copy_is_dynamic` |
| P1 | تعليمات ثابتة قديمة للتفعيل وغياب حارس تغليف العميل | **FIXED كمصدر**: تصحيح الوثائق وspec البائع، استثناء أداة البائع/الاختبارات، فحص TOC ومجلد dist | اختبارات guard وspec؛ الحزمة الفعلية **BLOCKED** |

## 3. Scanner — العقد والحدود المثبتة

- بقي bind على `0.0.0.0` لأن LAN وUSB tethering يحتاجانه؛ ADB Reverse يعمل
  مع loopback. لم يُغيّر العقد أو كود تطبيق Android.
- المصدر المعتمد `database.scan_token()`؛ الرموز الجديدة من secrets؛ التحقق
  من الشكل URL-safe ASCII وطول24..128، وليس ادعاء قياس عشوائية أي قيمة يختارها المدير.
- `GET /` و`/scan.html` بلا رمز صحيح يعيدان صفحة إرشاد عامة (200، للتوافق)،
  **لا صفحة تشغيل ولا رمز**. بالرابط `?t=` الصحيح تُسلّم صفحة التشغيل.
- `GET /ping` يبقى `{"ok":true}` بلا مصادقة ودون بيانات حساسة؛ يخضع للحد.
- `POST /scan?token=` وJSON `code` أو البديل القائم `barcode` محفوظان.
- `GET /i/` بلا رمز403؛ مع رمز صحيح تُعرض الفاتورة؛ فشل العرض500 عام.
- سقف الجسم8KB، الباركود64 حرفاً بلا C0/DEL، والطابور200. dedupe لمدة1.2ث
  وليس منعاً دائماً لإعادة نفس المنتج (المسح اللاحق المشروع يبقى ممكناً).
- حد الطلبات موزع على IP لا على اتصال TCP؛ وصلات متوازية/جديدة لا تعيد العداد.
- لا CORS مفتوح. أُضيف no-store/no-referrer، لكن الرمز يبقى ضمن الرابط وفق
  عقد Android؛ قد يُحفظ بتاريخ متصفح الهاتف أو على الوصل المطبوع.
- رمز Scanner **قدرة قراءة عامة للفواتير** وليس تصريحاً خاصاً بفاتورة واحدة.
  تعامل مع روابط QR كبيانات حساسة، واحصر الخدمة بأجهزة المتجر وشبكته الموثوقة.
- adb_reverse اختُبر بأمر subprocess وهمي وبنفس صيغة reverse (8765 افتراضياً).
  **هاتف USB/كاميرا/WebView فعلي: BLOCKED** لعدم وجود ADB أو جهاز.

## 4. الصلاحيات والشبكة — ما ثبت وحدود الثقة

### الصلاحيات
- الحراسة داخل عمليات المستخدمين/كلمات المرور/PIN الشخصي/الاستعادة/تغيير النشاط/
  مسح التجريبي/الإعدادات الحساسة، لا بمجرد إخفاء زر.
- ثبت رفض الموظف، سماح المدير، تعديل الموظف لنفسه فقط، رفض جلسة أُغلقت، وعزل
  هويتين تعملان بالتزامن في خيطين. `current_user()` يعيد نسخة لا مرجعاً قابلاً للتعديل.
- **None الأصلي باقٍ كعقد موثوق للأدوات/bootstrap والاختبارات**. ليس تفويضاً
  يُقبل من HTTP. RPC يحتكم إلى allowlist/BLOCK مستقلة ورفض الدوال الإدارية.
  أي مدخل غير موثوق/ملحق/خيط عمل جديد مستقبلاً يحتاج ربط هوية صريحاً؛ لا
  ادعاء بعزل شيفرة Python خبيثة داخل نفس العملية.
- لا زر logout منفصل؛ مسار إنهاء الجلسة الحالي هو الإغلاق/الخروج من القفل.
  القفل العادي يحفظ الجلسة والسلة كما كان.
- البناء frozen يمنع إنشاء الحسابات التجريبية الضعيفة ويفرض تغيير كلمة المدير
  الافتراضية؛ اختبارات `_login_test` لهذا المسار ناجحة. المصدر يحتفظ بحسابات
  التطوير القائمة؛ لا يُسلّم وضع التطوير على أنه إعداد إنتاج محصن.

### net_sync
- اختُبر عقد HMAC-SHA256 القائم عبر المكتبة القياسية، nonce أحادي الاستخدام،
  TTL60ث، رفض التكرار حتى بالتزامن، allowlist، BLOCK، حظر net_password/scan_token
  عبر get_setting، سقف2MB، ورفض10 محاولات فاشلة/60ث عبر اتصالات جديدة ومتوازية.
- لا بروتوكول تشفير جديد ولا تغيير للأسس الرياضية أو المفاتيح العامة.
- **HTTP+HMAC ليس تشفيراً**. المصادقة القائمة تحسب MAC على nonce؛ لا يُعتمد
  عليها كقناة مشفرة أو ضمان شامل لسلامة محتوى RPC. الاستخدام خارج LAN موثوقة
  ومعزولة يحتاج TLS أو VPN مُدارة؛ لم يُنفذ أو يُختبر TLS في هذه الجولة.
- كلمة الشبكة principal مشترك؛ ليست حساب مستخدم POS أو صلاحيات فردية. حيازة
  الكلمة تسمح بدوال التشغيل المدرجة، لا بالدوال الإدارية المحجوبة.
- تبديل IP قد يتجاوز عداد IP، وأجهزة خلف نفس IP تشترك بالحد؛ هذا ليس حداً
  موزعاً مقاومـاً لهجوم متعدد المصادر. nonce cache محدود، وping علني؛ لا ضمان
  ضد كل أشكال حجب الخدمة. حد worker/timeouts تحسين محدود لا شهادة اختراق.

## 5. Ed25519 والتغليف

| المتطلب | الحالة الفعلية |
|---|---|
| AL2 + توقيع Ed25519 بالمكتبة المعتمدة | **PASS بمفاتيح اختبار مؤقتة**؛ ليس اعتماداً لمفتاح الإنتاج |
| مفاتيح عامة داخل العميل | المفتاحان المسجلان محفوظان بلا حذف/استبدال؛ لا مفتاح اختبار أُضيف للمصدر |
| ربط الجهاز/سنوي/سنوات/مدى الحياة/الانتهاء | **PASS وظيفياً** بالمفاتيح المؤقتة في عمليات اختبار منفصلة |
| ملف تالف/نوع token خاطئ/راية activated معدلة | **PASS** للرفض الوظيفي؛ الراية وحدها لا تمنح تفعيلًا |
| انتهاء الترخيص لا يعدل بيانات العميل | **PASS**: بصمة fixture قاعدة معزولة مطابقة قبل/بعد عمليات الانتهاء |
| التخزين في AppData وتجربة14 يوماً | **PASS مصدر/اختبارات** |
| ملف trial first_run والساعة مقاومان لتلاعب مسؤول الجهاز | **غير متحقق/غير مضمون**؛ الملف المحلي قابل للتعديل أو الحذف، ولا مخزن وقت موثوق |
| إصدار/تحقق بمفتاح البائع الحقيقي المسجل | **FAIL/BLOCKED**: المفتاح الخاص غير متاح هنا؛ لم ننشئ بديلاً له |
| رمز قديم حقيقي بالمفتاح الأصلي | **BLOCKED**: لا fixture موقعة أصلية متاحة |
| فصل أداة البائع والمفتاح عن مصادر بيانات العميل | فحص المصدر/hook/guard ناجح؛ أصل المفتاح خارج المستودع |
| غياب مفتاح خاص وأداة البائع عن Windows dist الفعلي | **BLOCKED**: لا dist Windows مبني حتى يُفحص |

`ensure_vendor_key` لا يستبدل ملفاً تالفاً. لا تُرسل المفتاح الخاص في المحادثة؛
إغلاق مانع الإنتاج يحتاج إجراء الفحوص على جهاز البائع المعتمد واستعادة نسخته
الآمنة إن لزم، وتقديم نتائج/fixtures عامة موقعة عبر إجراء تسليم آمن، لا المفتاح.

حارس `tools/release_guard.py` يُستدعى في spec على TOC ثم على مجلد dist، ويرفض
المسارات المعروفة لأداة البائع والاختبارات وبيانات العميل، وPEM خاصاً حتى مع
امتداد مضلل. اختُبر بمادة مفتاح مؤقتة حقيقية خارج المشروع. هو **ليس فاحصاً
شاملاً لكل صيغة أسرار** ولا يفك PYZ بعد ضغطه. تجميع PyInstaller نفسه لم يُجرَ
هنا؛ لا يوجد manifest فعلي أو SHA256 لمثبّت Windows يمكن نسبته لهذا العمل.

## 6. TPE والنسخ والاستعادة

- اختبارات payment/checkout/storage/manual/integration/failure scenarios ناجحة.
  ثبت write-ahead قبل الإرسال، بقاء UNKNOWN غير معتمد، عدم إعادة إرساله حتى
  بعد فتح Manager جديد، والحفاظ على السلة عند عدم التأكيد.
- لا حقول PAN/CVV/PIN بطاقة في PaymentRequest/PaymentResult/مخطط السجل؛ لم
  تُضف أي بيانات بطاقة أو سجلات wire. أُزيل نص استثناءات النقل من سجل الدفع.
- النصوص الحرة/مراجع المشغّل ليست قناة مسموحة لإدخال بيانات بطاقات؛ غياب
  حقول مخصصة لا يساوي اعتماد PCI DSS، ولم يُجرَ تدقيق PCI أو اختبار مصرفي.
- ManualAdapter قرار بشري بمرجع، والمحاكي للاختبار فقط. Ingenico/Verifone/PAX
  ما زالت unavailable وتتطلب وثائق/SDK رسمية؛ لم نفعّلها أو نخترع بروتوكولاً.
- **PASS قاعدة POS المعزولة:** استعادة WAL مع اتصال مفتوح، نسخة قبل الاستعادة
  تشمل آخر بيانات WAL، ورفض مصدر تالف/فارغ/قاعدة SQLite غير متوافقة دون محو
  بيانات الهدف. اختبارات rollback/المخزون/المعاملات القائمة ظلت ناجحة.
- **PARTIAL استعادة تجارية شاملة:** backup_db/restore_db يخصان قاعدة POS فقط؛
  لا snapshot متسقاً شاملاً لـtpe_payments.db والكتالوجات والإعدادات والترخيص.
  يلزم إجراء استعادة منسق وفحص مصالحة TPE قبل الاعتماد. لا ادعاء باختبار
  انقطاع كهرباء حقيقي أو crash لنظام Windows.
- تخزين محلي/نسخ بلا تشفير تطبيق شامل؛ يلزم ضبط Windows ACL وBitLocker
  وسياسة نسخ احتياطي مشفرة. لم نغير مخطط DB أو نضيف migration لتجاوز ذلك.

## 7. الاختبارات الفعلية الأخيرة

**45 PASS / 2 FAIL من 47 ملف اختبار، دون حذف أو skip لأي ملف.**

أُضيفت **31 حالة unittest** في أربعة ملفات جديدة، كلها ناجحة:
- Scanner:10؛ Session/restore/frozen paths:7؛ Network:5؛ Commercial/AL2/receipt/TPE:9.
- الاختباران الفاشلان هما القائمان أصلاً؛ حافظا على نفس بصمتي بداية الجولة.
  `_license_test` يصل إلى فشل إصدار رمز ثم فشل فحوص التفعيل وخطأ تابع للرمز
  None؛ لا يُحسب نجاحاً جزئياً أو يُخفى بمجرد أن السبب البيئي معروف.
- حدث فشل إضافي QR في إعادة شاملة أثناء العمل؛ أُصلح السبب، ثم أُعيدت **كل
  المجموعة**. الجدول التالي من آخر تشغيل بعد إصلاحه، لا انتقاء لأفضل نتائج.
- تعديلا اختبارين قائمين: fresh_db في `_login_test` يعيد سياق fixture الموثوق
  بعد إغلاق GUI، و`_security_review_extra_test` يثبت أولاً رفض إعداد شبكة بعد
  الإغلاق ثم يهيئ صراحة سياق أدوات مستقل. لا إزالة لفحص ولا تخفيف لتوقع أمني.

| الملف | exit code | النتيجة |
|---|---:|---|
| `_al2_license_test.py` | 0 | PASS |
| `_audit_test.py` | 0 | PASS |
| `_commercial_release_gate_test.py` | 0 | PASS |
| `_db_test.py` | 0 | PASS |
| `_decimal_stock_test.py` | 0 | PASS |
| `_erp_ui_test.py` | 0 | PASS |
| `_failure_scenarios_test.py` | 0 | PASS |
| `_financial_txn_test.py` | 0 | PASS |
| `_inno_iss_test.py` | 0 | PASS |
| `_invoice_ops_test.py` | 0 | PASS |
| `_label_all_test.py` | 0 | PASS |
| `_license_key_rotation_test.py` | 1 | FAIL — missing registered vendor key |
| `_license_test.py` | 1 | FAIL — missing registered vendor key |
| `_lock_test.py` | 0 | PASS |
| `_login_test.py` | 0 | PASS |
| `_migration_0000_0001_test.py` | 0 | PASS |
| `_migration_0002_test.py` | 0 | PASS |
| `_migration_0003_test.py` | 0 | PASS |
| `_migration_0004_test.py` | 0 | PASS |
| `_migration_0005_test.py` | 0 | PASS |
| `_migration_0006_test.py` | 0 | PASS |
| `_migration_0007_test.py` | 0 | PASS |
| `_migration_0008_test.py` | 0 | PASS |
| `_migration_0009_test.py` | 0 | PASS |
| `_migration_0010_test.py` | 0 | PASS |
| `_migrations_engine_test.py` | 0 | PASS |
| `_network_release_gate_test.py` | 0 | PASS |
| `_network_security_test.py` | 0 | PASS |
| `_payment_manual_test.py` | 0 | PASS |
| `_payment_sale_integration_test.py` | 0 | PASS |
| `_payment_settings_ui_test.py` | 0 | PASS |
| `_payment_storage_test.py` | 0 | PASS |
| `_payment_terminal_test.py` | 0 | PASS |
| `_receipt_templates_test.py` | 0 | PASS |
| `_reminder_test.py` | 0 | PASS |
| `_scan_add_test.py` | 0 | PASS |
| `_scan_cart_thermal_test.py` | 0 | PASS |
| `_scanner_release_gate_test.py` | 0 | PASS |
| `_security_review_extra_test.py` | 0 | PASS |
| `_session_release_gate_test.py` | 0 | PASS |
| `_specs_file_test.py` | 0 | PASS |
| `_stock_consistency_test.py` | 0 | PASS |
| `_top_data_test.py` | 0 | PASS |
| `_ui_smoke.py` | 0 | PASS |
| `_warehouse_ops_test.py` | 0 | PASS |
| `_warehouses_test.py` | 0 | PASS |
| `_wholesale_search_test.py` | 0 | PASS |

### أوامر ونطاق الأدلة

كل ملف شُغّل بعملية مستقلة مع APPDATA مؤقت وtimeout180ث:
```sh
env LD_LIBRARY_PATH="$PWD/_stubs" QT_QPA_PLATFORM=offscreen \
  QT_QPA_FONTDIR=/usr/share/fonts/truetype/dejavu APPDATA="<temporary-directory>" \
  .venv/bin/python -u tests/<test-file>.py
```
- المصدر الرئيسي بقي حياً20ث حتى مهلة فحص التشغيل؛ exit124 هنا **يعني انتهاء
  مهلة probe فقط**، وليس اختبار وظائف ناجحاً. لا Traceback ولا تحذير ترتيب DPI
  بعد إصلاحه؛ تبقى رسائل offscreen المتوقعة. اختبارات الوظائف لا تعامل124 نجاحاً.
- فحص AST لكل ملفات Python ناجح، و`git diff --check` نظيف.
- فحص أسرار محلي بأنماط محددة على148 ملف مصدر/موارد: **0 مطابقة عالية الثقة**
  لمادة PEM خاصة أو أنماط مفاتيح خدمة محددة. Gitleaks/TruffleHog غير متاحين.
  ليست هذه شهادة غياب جميع الأسرار؛ كلمات bootstrap وfixtures معروفة وموثقة،
  وملفات dependencies/أدلة الاختبار/.git مستثناة من هذا الفحص النمطي.
- الأدلة المحلية (ignored، لا تُعبّأ): `_shots/security_gate/baseline.json`،
  `test_inventory.json`، `baseline/results.json`، `final/results.json`،
  ملفات logs لكل اختبار، و`final/startup.json`. بعض الاختبارات القديمة تطبع
  رموزها المؤقتة الخاصة بقواعد الاختبار؛ لا تُنشر تلك logs كأصول عميل.

## 8. Windows والتثبيت/الترقية — BLOCKED

لم يُنتج `.exe` أو مُثبّت Windows في Linux. لا cross-build مزعوم، ولا استخدام
لـstubs لاجتياز اختبار Windows. `ALASIL_POS.iss` لم يُغيّر AppId، واختبار
ضماناته النصية **15 فحصاً ناجحاً**؛ هذا لا يثبت تنفيذه في Windows.

أُضيف `tools/windows_release_gate.ps1`: اختبار fail-closed ثم PyInstaller ثم
حارس الحزمة ثم Inno وحساب SHA256. لا تثبيت/نشر/توقيع/رفع أو تجاوز تلقائي
للاختبارات. **السكربت نفسه غير مُنفّذ على Windows.** سيوقفه فشل فحوص مفتاح
البائع؛ لا تنقل المفتاح إلى VM بناء العميل لتخطي ذلك. فصل أدلة البائع عن
pipeline العميل يحتاج إجراء موثقاً ومراجعة، لا تعديل الاختبارات لإخفاء الفشل.

### ما يلزم تنفيذه في VM Windows معزولة قبل قبول الإصدار
1. توفير artifact الإصدار السابق الحقيقي والمرشح الجديد، وتسجيل إصدارات
   Python/PyInstaller/Inno والاعتمادات؛ requirements ذو حدود دنيا ليس lockfile.
2. تشغيل كل الاختبارات على المكتبات الأصلية، وبناء العميل فقط؛ فحص TOC وdist
   بفاحص الأسرار، عدم وجود vendor tool/keys/fixtures/customer data، وحفظ manifest
   وبصمات exe والمُثبّت. لا نسخ للمفتاح الخاص إلى حزمة/آلة عميل.
3. تثبيت نظيف بحساب Windows عادي، اكتمال بيانات AppData، forced password change،
   وصلاحية العربية/الفرنسية/RTL/LTR وDPI100/125/150/200 دون اعتماد stubs.
4. ترقية فوق النسخة السابقة بنفس AppId، على **نسخة بيانات اختبار ممثلة**؛
   مقارنة counts/المخزون/الأرصدة/الإعدادات/الترخيص/الكتالوجات وسجل TPE قبل/بعد.
   لا migrations على قاعدة عميل؛ أي تغيير مخطط لاحق يحتاج موافقة مستقلة.
5. نسخ واستعادة منسقان، حالات WAL/نسخة تالفة/مساحة قرص غير كافية/توقف مفاجئ؛
   التحقق من عدم إعادة إرسال عملية TPE مجهولة بعد الاستعادة أو إعادة التشغيل.
6. إزالة مع خيار إبقاء البيانات الافتراضي ثم إعادة تثبيت واسترجاعها؛ اختبار
   خيار حذف البيانات الصريح فقط على fixture disposable، لا ملفات عميل.
7. Android USB/ADB Reverse وكاميرا/WebView ومسح متكرر واقعي؛ طابعة حرارية فعلية.
8. إن كان نطاق البيع يشمل TPE مصرفياً فعلياً: SDK رسمي واختبارات/اعتماد المزوّد
   والمصرف. لا اعتماد المحاكي/Manual كدليل لذلك.

لكل بند: سجلات وتواريخ وأرقام إصدارات وSHA256 ولقطات مناسبة ونتيجة PASS/FAIL.
عدم توفر البيئة أو العتاد = BLOCKED، لا PASS.

## 9. الملفات التي تغيرت في هذه الجولة فقط

**17 ملفاً قائماً معدلاً +8 ملفات جديدة، بلا حذف.** هذا لا يشمل العمل القديم
الذي كان معدلاً أصلاً؛ فُصلت القائمة بمقارنة بصمات بداية الجولة.

### ملفات قائمة
- `ALASIL ACTIV/license_gen.py`
- `ALASIL POS.spec`
- `ALASIL_License_Gen.spec`
- `FILE_MAP.md`
- `PACKAGING.md`
- `README.md`
- `android_scanner/README.md`
- `database.py`
- `license.py`
- `main.py`
- `net_sync.py`
- `payment_terminal/manager.py`
- `receipt.py`
- `scanner_server.py`
- `security.py`
- `tests/_login_test.py`
- `tests/_security_review_extra_test.py`

### ملفات جديدة
- `COMMERCIAL_RELEASE_GATE.md`
- `http_security.py`
- `tests/_commercial_release_gate_test.py`
- `tests/_network_release_gate_test.py`
- `tests/_scanner_release_gate_test.py`
- `tests/_session_release_gate_test.py`
- `tools/release_guard.py`
- `tools/windows_release_gate.ps1`

- تغييرات database محصورة في سياق الصلاحيات، سر Scanner، سلامة الاستعادة،
  ومسارات الكتالوجات frozen؛ لا DDL جديد أو تغيير منطق حساب البيع والمخزون.
- `payment_terminal/manager.py`: تنقيح رسائل الاستثناء فقط؛ بقية ملفات الدفع
  مطابقة لبصمات البداية، والحالات/إعادة الإرسال/المخطط لم تتغير.
- `receipt.py`: escaping وحصر المسارات ورابط آمن ووصف QR؛ لا تغيير أسعار أو
  حسابات أو هوية ألوان/تصميم الطباعة. العتاد الطباعي الفعلي لم يُختبر.
- README/PACKAGING/FILE_MAP/Android README: تصحيح إرشادات الترخيص والرموز القديمة؛
  تقارير المهام التاريخية الأصلية لم تُستبدل.

## 10. موانع القبول وقرار التسليم

| المانع | الحالة | دليل الإغلاق المطلوب |
|---|---|---|
| تحقق/إصدار بالمفتاح المسجل ورمز قديم أصلي | **BLOCKED** | نتائج فحوص البائع على جهازه المعتمد وfixture موقعة، دون مشاركة المفتاح |
| Windows build + فحص الحزمة الفعلية | **BLOCKED** | exe/installer فعليان + TOC/manifest + فحص الأسرار وبصمات |
| تثبيت/ترقية/إزالة/High DPI/استعادة Windows | **BLOCKED** | تنفيذ قائمة VM أعلاه، لا فحص نصي فقط |
| Android USB/كاميرا/طابعة فعلية | **BLOCKED** | اختبار أجهزة حقيقي موثق |
| استعادة شاملة متسقة لكل بيانات POS وTPE والكتالوجات | **PARTIAL / مانع ادعاء DR شامل** | إجراء نسخ واستعادة منسق ومصالحة واختبار انهيار |
| TLS/VPN وشبكة غير موثوقة | **غير معتمد** | قناة آمنة مُدارة؛ لا تسليم HTTP على شبكات عامة |
| trial state/ساعة الجهاز تحت سيطرة مسؤول محلي | **قيد ترخيص معروف** | قرار موثق بسياسة التهديد؛ لا ادعاء منع تعديل محلي كامل |
| TPE مصرفي حقيقي | **BLOCKED إن كان ضمن نطاق المنتج** | SDK/وثائق واختبارات واعتماد رسمي؛ يبقى معطلاً حالياً |

**القرار النهائي: الإصلاحات البرمجية متاحة للمراجعة، لكن البوابة التجارية لم
تُجتز. لا Commit أو Push أو Merge أو Release نُفّذ في هذه الجولة. لا يجوز
تحويل نجاح اختبارات المصدر إلى إعلان جاهزية تجارية أو أمن مطلق.**
