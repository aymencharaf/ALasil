; ============================================================
; ALASIL POS — Inno Setup (المرحلةI)
; ------------------------------------------------------------
; · الترقية على نفس AppId = تثبيت فوق بلا حذف أي بيانات
; · قاعدة العميل وملفات الإعدادات تحت {userappdata}\ALASIL
;   **لا يُمسَّ أبداً** عند التثبيت أو الترقية أو الإزالة
;   (الإزالة تحذف البرنامج فقط — بيانات العميل تبقى افتراضياً)
; · الإزالة الكاملة للبيانات تتطلب صرحاً واضحاً من المستخدم
;   (خيار غير مفعّل افتراضياً) — لا حذف ضمني أبداً
; · لا SQL هنا: التطبيق نفسه يهيّئ/يرقّي قاعدته عند التشغيل
;   (run_migrations في التطبيق — لا0011 · لا ترحيل من المُثبِّت)
; · البناء: أنشئ أولاً بمخرجات PyInstaller (dist/ALASIL POS/)
;   ثم COMPILE this script في Inno Setup 6+
; ============================================================

#define MyAppName "ALASIL POS"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "ALASIL"
#define MyAppExeName "ALASIL POS.exe"
#define MyBuildDir "dist\ALASIL POS"
; معرّف ثابت للترقية поверх — تغييره يُنشئ تثبيتاً منفصلاً (يتجنبه)
#define MyAppId "{{8F3C2A19-6D4E-4B7A-9C11-A1A511000001"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
OutputBaseFilename=ALASIL_POS_Setup_{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
; بيانات العميل في APPDATA لكل مستخدم — تثبيت per-user كافٍ
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64
WizardStyle=modern
; أيقونة التطبيق من المخرجات إن وُجدت (بناء مرن بلا فشل إن غابت)
#if FileExists("dist\ALASIL POS\icon.ico")
SetupIconFile={#MyBuildDir}\icon.ico
#endif
DisableProgramGroupPage=yes

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Tasks]
Name: "desktopicon"; Description: "إنشاء أيقونة على سطح المكتب"; \
    GroupDescription: "اختصارات:"
Name: "quicklaunchicon"; Description: "إضافة إلى شريط الوصول السريع"; \
    GroupDescription: "اختصارات:"; Flags: unchecked

[Files]
; مخرجات PyInstaller كاملة (ملفات + مجلدات)
Source: "{#MyBuildDir}\*"; DestDir: "{app}"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\إزالة {#MyAppName}"; \
    Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; \
    Tasks: desktopicon
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\{#MyAppName}"; \
    Filename: "{app}\{#MyAppExeName}"; Tasks: quicklaunchicon

[Run]
Filename: "{app}\{#MyAppExeName}"; \
    Description: "تشغيل {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; لا شيء يُشغَّل هنا لمس البيانات — الإزالة تلغي التثبيت فقط

[Code]
// ------------------------------------------------------------
// حماية بيانات العميل (شرط I: لا حذف قواعد عند إزالة/ترقية)
// ------------------------------------------------------------
function DataDir(): String;
begin
  // نفس موقع database.APPDATA/ALASIL الذي يستخدمه التطبيق
  Result := ExpandConstant('{userappdata}\ALASIL');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    // ضمان وجود مجلد البيانات (التهيئة الفعلية عند أول تشغيل للتطبيق)
    if not DirExists(DataDir()) then
      ForceDirectories(DataDir());
    // **لا** نُشغِّل أي SQL أو migration هنا — لا نلمس أي ملف بيانات
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DeleteData: Boolean;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    // بيانات العميل تبقى **دائماً** إلا إذا صرّح المستخدم بالحذف
    DeleteData := MsgBox(
      'هل تريد حذف بيانات البرنامج أيضاً؟' + #13#10 +
      '(القواعد · الإعدادات · النسخ الاحتياطية في: ' + DataDir() + ')' + #13#10 +
      'إلغاء = إبقاء البيانات (الافتراضي الآمن).' + #13#10 +
      'Voulez-vous aussi supprimer les données ? (Non par défaut)',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
    if DeleteData then
    begin
      // حذف صريح ومُصرَّح به فقط — مجلد ALASIL بالكامل
      DelTree(DataDir(), True, True, True);
    end;
    // في كل الأحوال: مجلد التثبيت {app} يُنظَّف تلقائياً بواسطة Inno
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Existing: String;
begin
  // ترقية فوق تثبيت قائم: لا شروط — **لا فحص ولا حذف لقاعدة بيانات**
  Result := '';
  Existing := DataDir();
  if DirExists(Existing) then
    Log('ALASIL: existing customer data preserved at ' + Existing);
end;
