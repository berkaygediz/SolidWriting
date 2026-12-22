# Native Android builder for SolidWriting (single native pipeline).
param(
    [string]$SdkRoot = "$env:LOCALAPPDATA\Android\Sdk",
    [string]$NdkVersion = "30.0.16248370",
    [string]$CacheDir = "$env:LOCALAPPDATA\SolidWritingAndroidCache",
    [ValidateSet("required", "auto", "disabled")]
    [string]$PdfRuntime = "required",
    [string]$PdfNativeDir = "",
    [string]$Abis = "arm64-v8a,x86_64",
    [switch]$Release,
    [switch]$Install,
    [switch]$Launch,
    [string]$ApkPath = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}
$Adb = Join-Path $SdkRoot "platform-tools\adb.exe"
$NdkDir = Join-Path $SdkRoot "ndk\$NdkVersion"

Write-Host "=== SolidWriting Native Android Build Pipeline ==="
Write-Host "Repo:    $RepoRoot"
Write-Host "SDK:     $SdkRoot (exists=$(Test-Path $SdkRoot))"
Write-Host "NDK:     $NdkDir (exists=$(Test-Path $NdkDir))"
Write-Host "ADB:     $Adb (exists=$(Test-Path $Adb))"

$Builder = Join-Path $PSScriptRoot "windows_native\build_windows_native_apk.py"
$Args = @($Builder, "--sdk", $SdkRoot, "--ndk", $NdkVersion, "--cache-dir", $CacheDir)
$Args += @("--pdf-runtime", $PdfRuntime, "--abis", $Abis)
if ($PdfNativeDir) { $Args += @("--pdf-native-dir", $PdfNativeDir) }
if ($Release) { $Args += "--release" }
if ($ApkPath) { $Args += @("--out", $ApkPath) }
if ($Install) { $Args += "--install" }
if ($Launch)  { $Args += "--launch" }
& $PythonExe @Args
if ($LASTEXITCODE -ne 0) {
    throw "Native Android build failed with exit code $LASTEXITCODE"
}
