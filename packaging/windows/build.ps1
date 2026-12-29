<#
.SYNOPSIS
  Build the Windows packages of rfi-heatmap: installer (.exe) and portable (.zip).
.DESCRIPTION
  Works on a plain Windows 10/11 x64 PC. Everything it needs (Python, SDR drivers, NSIS) is
  downloaded into %LOCALAPPDATA%\rfi-heatmap-build and nothing is installed system-wide.
  GitHub Actions runs this same script. Results go to the releases folder.
.EXAMPLE
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\packaging\windows\build.ps1"
#>
param(
    [string]$ToolsDir = (Join-Path $env:LOCALAPPDATA 'rfi-heatmap-build'),
    [switch]$SkipTests
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments)
    # Through the pipeline, so the output lands in the log too. Windows PowerShell 5.1 would treat
    # redirected stderr as a fatal error under 'Stop'; the exit code decides instead.
    $ErrorActionPreference = 'Continue'
    & $Exe @Arguments 2>&1 | ForEach-Object { "$_" } | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with exit code $LASTEXITCODE" }
}

$Root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
Set-Location -LiteralPath $Root
$Match = Select-String -LiteralPath (Join-Path $Root 'rfi_heatmap\__init__.py') -Pattern '__version__ = "(.+)"'
$Version = $Match.Matches[0].Groups[1].Value
$Releases = Join-Path $Root 'releases'
New-Item -ItemType Directory -Force -Path $Releases | Out-Null
Start-Transcript -LiteralPath (Join-Path $Releases 'build.log') -Force | Out-Null
trap { Write-Host "BUILD FAILED: $_" -ForegroundColor Red; Write-Host $_.ScriptStackTrace; Stop-Transcript | Out-Null; exit 1 }
Write-Host "== rfi-heatmap $Version" -ForegroundColor Yellow

# --- build tools ---------------------------------------------------------
$MambaVersion = '2.9.0-0'
$MambaSha256 = 'A6D804394B2418991C4E29562853EAACE2F2CE9D9DA661A98E74E02E8DBB44B0'
$Mamba = Join-Path $ToolsDir "micromamba-$MambaVersion.exe"
if (-not (Test-Path -LiteralPath $Mamba)) {
    Write-Host '== Downloading micromamba' -ForegroundColor Yellow
    New-Item -ItemType Directory -Force -Path $ToolsDir | Out-Null
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -OutFile "$Mamba.part" -Uri "https://github.com/mamba-org/micromamba-releases/releases/download/$MambaVersion/micromamba-win-64.exe"
    $Got = (Get-FileHash -LiteralPath "$Mamba.part" -Algorithm SHA256).Hash
    if ($Got -ne $MambaSha256) { throw "micromamba download is damaged (SHA256 $Got)" }
    Move-Item -LiteralPath "$Mamba.part" -Destination $Mamba -Force
}

$EnvFile = Join-Path $Root 'packaging\environment.yml'
$BuildEnv = Join-Path $ToolsDir 'env'
$Stamp = Join-Path $ToolsDir 'env.sha256'
$Hash = (Get-FileHash -LiteralPath $EnvFile -Algorithm SHA256).Hash
$Have = ''
if (Test-Path -LiteralPath $Stamp) { $Have = (Get-Content -LiteralPath $Stamp -Raw).Trim() }
if ($Have -ne $Hash) {
    Write-Host '== Creating the build environment (first run: a few hundred MB)' -ForegroundColor Yellow
    if (Test-Path -LiteralPath $BuildEnv) { Remove-Item -LiteralPath $BuildEnv -Recurse -Force }
    Invoke-Native $Mamba @('create', '--yes', '--root-prefix', (Join-Path $ToolsDir 'root'), '--prefix', $BuildEnv, '--file', $EnvFile, '--channel', 'conda-forge', 'nsis')
    Set-Content -LiteralPath $Stamp -Value $Hash
}
$Python = Join-Path $BuildEnv 'python.exe'
$MakeNsis = Join-Path $BuildEnv 'NSIS\makensis.exe'
$OldPath = $env:PATH

try {
    $env:PATH = "$BuildEnv;$BuildEnv\Library\bin;$BuildEnv\Scripts;$OldPath"

    if (-not $SkipTests) {
        Write-Host '== Detector tests' -ForegroundColor Yellow
        Invoke-Native $Python @('-m', 'tests.test_dsp')
    }

    Write-Host '== Bundling the app' -ForegroundColor Yellow
    Invoke-Native $Python @('-m', 'PyInstaller', '--noconfirm', '--distpath', 'dist', '--workpath', 'build\pyinstaller', 'packaging\rfi-heatmap.spec')
    $Dist = Join-Path $Root 'dist\rfi-heatmap'

    # --- packages --------------------------------------------------------
    $Zip = Join-Path $Releases "rfi-heatmap-$Version-windows-x64-portable.zip"
    $Setup = Join-Path $Releases "rfi-heatmap-$Version-windows-x64-setup.exe"
    foreach ($Old in @($Zip, $Setup)) { if (Test-Path -LiteralPath $Old) { Remove-Item -LiteralPath $Old -Force } }

    Write-Host '== Portable zip' -ForegroundColor Yellow
    Compress-Archive -LiteralPath $Dist -DestinationPath $Zip

    Write-Host '== Installer' -ForegroundColor Yellow
    Invoke-Native $MakeNsis @('/V2', "/DVERSION=$Version", "/DSOURCE=$Dist", "/DOUTFILE=$Setup", (Join-Path $Root 'packaging\windows\installer.nsi'))
}
finally { $env:PATH = $OldPath }

if (-not $SkipTests) {
    # Outside the build environment's PATH, so a missing DLL can't hide.
    Write-Host '== Testing the portable zip' -ForegroundColor Yellow
    $TestDir = Join-Path $Root 'build\zip-test'
    if (Test-Path -LiteralPath $TestDir) { Remove-Item -LiteralPath $TestDir -Recurse -Force }
    Expand-Archive -LiteralPath $Zip -DestinationPath $TestDir
    Invoke-Native $Python @('packaging\smoke_test.py', '--drivers', (Join-Path $TestDir 'rfi-heatmap\rfi-heatmap.exe'))
}

Write-Host '== Done' -ForegroundColor Green
Get-Item -LiteralPath $Setup, $Zip | Select-Object Name, @{ Name = 'MB'; Expression = { [math]::Round($_.Length / 1MB, 1) } } | Format-Table -AutoSize
Stop-Transcript | Out-Null
