; © 2026 LekiFr – NEON CUT. Všechna práva vyhrazena. Viz LICENSE.
; Instalátor NEON CUT (Inno Setup 7). Sestaví ho launcher\instalator.ps1: připraví složku
; (kód z gitu + vlastní Python s knihovnami + NEON CUT.exe) a předá ji sem jako /DBuild=...
; /DModely=1 (+ /DData=složka data, /DTurbo=model přepisu): plný instalátor i s AI modely (~7 GB), rozdělený na díly
; po 1,9 GB (GitHub bere soubor do 2 GB) – všechny díly musí ležet vedle Setup.exe. Bez /DModely: malý, jen program
; (aktualizace; modely z plné instalace zůstávají). Asset pack v instalátoru není nikdy (licence).

#ifndef Build
  #error Spusť launcher\instalator.ps1 (předá cestu k připravené složce)
#endif
#ifndef Verze
  #define Verze "4.0"
#endif

[Setup]
AppId={{6C1B8E2A-4F0D-4E7B-9C35-2B7D1E0A9F41}
AppName=NEON CUT
AppVersion={#Verze}
AppPublisher=LekiFr
AppCopyright=© 2026 LekiFr. Všechna práva vyhrazena.
AppPublisherURL=https://github.com/LekiFr/neon-cut
DefaultDirName={localappdata}\Programs\NEON CUT
DefaultGroupName=NEON CUT
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
LicenseFile={#Build}\LICENSE
#ifdef Modely
#ifdef Assety
OutputBaseFilename=NEON CUT Setup {#Verze} PLNY + asset pack
#else
OutputBaseFilename=NEON CUT Setup {#Verze} PLNY
#endif
DiskSpanning=yes
DiskSliceSize=1990000000
#else
OutputBaseFilename=NEON CUT Setup {#Verze}
#endif
SetupIconFile={#Build}\launcher\neoncut.ico
UninstallDisplayIcon={app}\NEON CUT.exe
Compression=lzma2/ultra64
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern

[Languages]
Name: "cs"; MessagesFile: "compiler:Languages\Czech.isl"

[Tasks]
Name: "plocha"; Description: "Zástupce na ploše"; GroupDescription: "Zástupci:"

[Files]
Source: "{#Build}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
#ifdef Modely
; AI modely a nástroje (licence: THIRD_PARTY.txt) – už zkomprimované, nekomprimovat znovu
Source: "{#Data}\models\gemma-4-E4B-it-Q4_0.gguf"; DestDir: "{app}\data\models"; Flags: nocompression ignoreversion
Source: "{#Data}\models\mmproj-gemma-4-E4B-it-Q8_0.gguf"; DestDir: "{app}\data\models"; Flags: nocompression ignoreversion
Source: "{#Data}\models\face_detection_yunet_2023mar.onnx"; DestDir: "{app}\data\models"; Flags: ignoreversion
Source: "{#Data}\models\whisper-large-v3-turbo-sk-ct2\*"; DestDir: "{app}\data\models\whisper-large-v3-turbo-sk-ct2"; Flags: nocompression ignoreversion recursesubdirs createallsubdirs
Source: "{#Data}\models\rembg\*"; DestDir: "{app}\data\models\rembg"; Flags: nocompression ignoreversion recursesubdirs createallsubdirs
Source: "{#Turbo}\*"; DestDir: "{app}\data\models\faster-whisper-large-v3-turbo"; Flags: nocompression ignoreversion
Source: "{#Data}\bin\ffmpeg.exe"; DestDir: "{app}\data\bin"; Flags: ignoreversion
Source: "{#Data}\bin\llama\*"; DestDir: "{app}\data\bin\llama"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
#ifdef Assety
; tvůj asset pack (cizí hudba, memy, videa – NIKDY ne do veřejných Releases): NEON CUT ho použije, když pole nevyplníš
Source: "{#Assety}\*"; DestDir: "{app}\asset pack"; Flags: nocompression ignoreversion recursesubdirs createallsubdirs
#endif

[Dirs]
Name: "{app}\data"; Flags: uninsneveruninstall
Name: "{app}\data\models"; Flags: uninsneveruninstall
Name: "{app}\data\bin"; Flags: uninsneveruninstall

[InstallDelete]
; nová verze přes starou: starý kód pryč (data zůstávají)
Type: filesandordirs; Name: "{app}\neoncut"
Type: filesandordirs; Name: "{app}\creative"

[Icons]
Name: "{group}\NEON CUT"; Filename: "{app}\NEON CUT.exe"
Name: "{group}\Složka s daty NEON CUT"; Filename: "{app}\data"
Name: "{userdesktop}\NEON CUT"; Filename: "{app}\NEON CUT.exe"; Tasks: plocha

[Run]
Filename: "{app}\NEON CUT.exe"; Description: "Spustit NEON CUT"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\neoncut\__pycache__"
Type: filesandordirs; Name: "{app}\creative\__pycache__"
