# Run ONLY in a clean disposable Windows x64 VM, from the repository root.
# Builds the customer application only. Does not sign/publish/install/merge.
param([string]$Python = ".venv\Scripts\python.exe", [string]$Iscc = "ISCC.exe")
$ErrorActionPreference = "Stop"
if ($env:OS -ne "Windows_NT") { throw "BLOCKED: native Windows is required" }
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
if (-not (Test-Path $Python)) { throw "Create a Windows Python 3.11 x64 venv first" }
if (-not (Get-Command $Iscc -ErrorAction SilentlyContinue)) { throw "BLOCKED: Inno Setup compiler is required" }
function Check-NativeExit([string]$step) {
    if ($LASTEXITCODE -ne 0) { throw "$step failed (exit $LASTEXITCODE)" }
}
New-Item -ItemType Directory -Force "ALASIL_RELEASE\evidence" | Out-Null
& $Python --version
Check-NativeExit "Python version"
& $Python -m pip freeze | Out-File -Encoding utf8 "ALASIL_RELEASE\evidence\dependencies.txt"
Check-NativeExit "Dependency inventory"
# Dependencies + PyInstaller must be installed deliberately in this venv.
# Do not silently download/update a compiler or dependencies during release.
$originalAppData = $env:APPDATA
$originalPlatform = $env:QT_QPA_PLATFORM
$testData = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
New-Item -ItemType Directory $testData | Out-Null
try {
    $env:APPDATA = $testData
    $env:QT_QPA_PLATFORM = "offscreen"
    foreach ($test in (Get-ChildItem "tests\_*.py" | Sort-Object Name)) {
        & $Python -u $test.FullName *> ("ALASIL_RELEASE\evidence\" + $test.BaseName + ".log")
        Check-NativeExit $test.Name # Includes vendor-key suites: no false-green bypass.
    }
} finally {
    $env:APPDATA = $originalAppData
    $env:QT_QPA_PLATFORM = $originalPlatform
    # Test data deliberately retained in temp for failure inspection.
}
& $Python -m PyInstaller --clean --noconfirm "ALASIL POS.spec"
Check-NativeExit "PyInstaller"
& $Python "tools\release_guard.py" "dist\ALASIL POS"
Check-NativeExit "Client-bundle hygiene"
& $Iscc "ALASIL_POS.iss"
Check-NativeExit "Inno Setup"
Get-ChildItem "Output\*.exe" | Get-FileHash -Algorithm SHA256 |
    Format-List | Out-File -Encoding utf8 "ALASIL_RELEASE\evidence\installer-sha256.txt"
Write-Host "BUILD ONLY. NOT commercially approved. Complete the Windows VM / hardware checklist in COMMERCIAL_RELEASE_GATE.md."
