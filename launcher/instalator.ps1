# © 2026 LekiFr – NEON CUT. Všechna práva vyhrazena. Viz LICENSE.
# Sestaví "NEON CUT Setup <verze>.exe" do složky export\instalator:
#   kód aplikace z posledního commitu (ne rozpracované změny), spouštěč z pracovní složky + vlastní Python 3.12 s knihovnami + NEON CUT.exe.
# Použití (z kořene projektu):  powershell -ExecutionPolicy Bypass -File launcher\instalator.ps1 -Iscc "C:\...\ISCC.exe" [-Verze 4.0]
param(
    [Parameter(Mandatory = $true)][string]$Iscc,
    [string]$Verze = "4.0",
    [switch]$Modely,                 # plný instalátor i s AI modely (~7 GB, díly po 1,9 GB)
    [string]$Assety = "",            # + tvůj asset pack (jen pro soukromé předání, nikdy do veřejných Releases)
    [switch]$V5,                     # NEON CUT 5 (balíček neon5) místo verze 4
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
git archive --format=zip -o "$Prac\kod.zip" HEAD LICENSE THIRD_PARTY.txt requirements.txt PRAVIDLA_STRIHU.txt $(if ($V5) { "neon5" } else { "neoncut", "creative", "README.md", "run.bat", "SEZNAM_MEMU.txt" })
Pop-Location
Expand-Archive "$Prac\kod.zip" $build
# spouštěč a instalátor z pracovní složky (mají vlastní vývoj, kód aplikace jen z commitu)
Copy-Item -Recurse "$root\launcher" "$build\launcher"

Write-Host "2/5 samostatný Python $py"
if (-not (Test-Path $zip)) { Invoke-WebRequest "https://www.python.org/ftp/python/$py/python-$py-embed-amd64.zip" -OutFile $zip }
Expand-Archive $zip "$build\python"
# ".." = složka aplikace (balíček neoncut), site-packages = knihovny
Set-Content "$build\python\python312._pth" "python312.zip`r`n.`r`n..`r`nLib\site-packages`r`nimport site" -Encoding ascii

# zmenšený Python nemá tkinter: bez něj se na cizím počítači neotevře žádné okno pro výběr souboru ani složky (nešel ani Export)
$full = & python -c "import sys; assert sys.version_info[:2] == (3, 12); print(sys.base_prefix)"
if ($LASTEXITCODE) { throw "tkinter se bere z plného Pythonu 3.12, který tu není" }
New-Item -ItemType Directory -Force "$build\python\Lib\site-packages", "$build\python\tcl" | Out-Null
Copy-Item "$full\DLLs\_tkinter.pyd", "$full\DLLs\tcl86t.dll", "$full\DLLs\tk86t.dll", "$full\DLLs\zlib1.dll" "$build\python" -ErrorAction SilentlyContinue
Copy-Item -Recurse "$full\Lib\tkinter" "$build\python\Lib\site-packages\tkinter"
Copy-Item -Recurse "$full\tcl\tcl8.6", "$full\tcl\tk8.6" "$build\python\tcl"

Write-Host "3/5 knihovny (stáhne je pip, ~1 GB)"
& python -m pip install -q --target "$build\python\Lib\site-packages" -r "$root\requirements.txt" pip      # pip: program si jím aktualizuje stahování z YouTube
if ($LASTEXITCODE) { throw "pip selhal" }

# knihovny Visual C++: na čistých Windows nejsou a bez nich se nespustí přepis ani AI
foreach ($d in "msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll") {
    if (-not (Test-Path "$build\python\$d")) { Copy-Item "$env:WINDIR\System32\$d" "$build\python" }
}

Write-Host "4/5 spouštěč NEON CUT.exe"
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" -nologo -codepage:65001 -target:winexe $(if ($V5) { "-define:V5" }) `
    "-win32icon:$build\launcher\neoncut.ico" "-out:$build\NEON CUT.exe" -r:System.Windows.Forms.dll -r:System.Core.dll "$build\launcher\NeonCut.cs"
if ($LASTEXITCODE) { throw "kompilace spouštěče selhala" }

Write-Host "5/5 kontrola a instalátor"
Push-Location $build
& "$build\python\python.exe" -c "import $(if ($V5) { 'neon5.server' } else { 'neoncut.server, neoncut.pipeline, creative.producer' }), numpy, faster_whisper, cv2, rembg, webview, rapidocr_onnxruntime, tkinter; tkinter.Tk().destroy(); print('import OK')"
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
