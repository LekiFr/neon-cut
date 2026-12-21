# © 2026 LekiFr – NEON CUT. Všechna práva vyhrazena. Viz LICENSE.
# Sestaví "NEON CUT Setup <verze>.exe" do složky export\instalator:
#   kód aplikace z posledního commitu (ne rozpracované změny), spouštěč z pracovní složky + vlastní Python 3.12 s knihovnami + NEON CUT.exe.
# Použití (z kořene projektu):  powershell -ExecutionPolicy Bypass -File launcher\instalator.ps1 -Iscc "C:\...\ISCC.exe" [-Verze 4.0]
param(
    [Parameter(Mandatory = $true)][string]$Iscc,
    [string]$Verze = "4.0",
    [switch]$Modely,                 # plný instalátor i s AI modely (~7 GB, díly po 1,9 GB)
    [string]$Assety = "",            # + tvůj asset pack (jen pro soukromé předání, nikdy do veřejných Releases)
    [string]$Prac = "$env:TEMP\neoncut_instalator"
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").Path
$build = Join-Path $Prac "NEON CUT"
$py = "3.12.10"
$zip = Join-Path $Prac "python-$py-embed-amd64.zip"

New-Item -ItemType Directory -Force $Prac | Out-Null
if (Test-Path $build) { Remove-Item -Recurse -Force $build }
New-Item -ItemType Directory -Force "$build\python" | Out-Null

Write-Host "1/5 kód z posledního commitu"
Push-Location $root
git archive --format=zip -o "$Prac\kod.zip" HEAD neoncut creative LICENSE THIRD_PARTY.txt README.md requirements.txt run.bat PRAVIDLA_STRIHU.txt SEZNAM_MEMU.txt
Pop-Location
Expand-Archive "$Prac\kod.zip" $build
# spouštěč a instalátor z pracovní složky (mají vlastní vývoj, kód aplikace jen z commitu)
Copy-Item -Recurse "$root\launcher" "$build\launcher"

Write-Host "2/5 samostatný Python $py"
if (-not (Test-Path $zip)) { Invoke-WebRequest "https://www.python.org/ftp/python/$py/python-$py-embed-amd64.zip" -OutFile $zip }
Expand-Archive $zip "$build\python"
# ".." = složka aplikace (balíček neoncut), site-packages = knihovny
Set-Content "$build\python\python312._pth" "python312.zip`r`n.`r`n..`r`nLib\site-packages`r`nimport site" -Encoding ascii

Write-Host "3/5 knihovny (stáhne je pip, ~1 GB)"
& python -m pip install -q --target "$build\python\Lib\site-packages" -r "$root\requirements.txt"
if ($LASTEXITCODE) { throw "pip selhal" }

Write-Host "4/5 spouštěč NEON CUT.exe"
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" -nologo -codepage:65001 -target:winexe `
    "-win32icon:$build\launcher\neoncut.ico" "-out:$build\NEON CUT.exe" -r:System.Windows.Forms.dll "$build\launcher\NeonCut.cs"
if ($LASTEXITCODE) { throw "kompilace spouštěče selhala" }

Write-Host "5/5 kontrola a instalátor"
Push-Location $build
& "$build\python\python.exe" -c "import neoncut.server, neoncut.pipeline, creative.producer, numpy, faster_whisper, cv2, rembg, webview, rapidocr_onnxruntime; print('import OK')"
if ($LASTEXITCODE) { Pop-Location; throw "NEON CUT se s přibaleným Pythonem nenačte" }
Pop-Location
$out = Join-Path $root "export\instalator"
$extra = @()
if ($Modely) {
    $turbo = Get-ChildItem "$env:USERPROFILE\.cache\huggingface\hub\models--mobiuslabsgmbh--faster-whisper-large-v3-turbo\snapshots" -Directory | Select-Object -First 1
    if (-not $turbo) { throw "chybí model přepisu large-v3-turbo (stáhne se při prvním přepisu v NEON CUTu)" }
    $extra += "/DModely=1", "/DData=$root\data", "/DTurbo=$($turbo.FullName)"
}
if ($Assety) { $extra += "/DAssety=$Assety" }
& $Iscc /Q "/DBuild=$build" "/DVerze=$Verze" "/O$out" @extra "$root\launcher\instalator.iss"
if ($LASTEXITCODE) { throw "Inno Setup selhal" }
Get-ChildItem $out | Select-Object Name, @{n = "MB"; e = { [math]::Round($_.Length / 1MB) } }
