; © 2026 LekiFr – NEON CUT. Všechna práva vyhrazena. Viz LICENSE.
; Instalátor NEON CUT (Inno Setup 7). Sestaví ho launcher\instalator.ps1: připraví složku
; (kód z gitu + vlastní Python s knihovnami + NEON CUT.exe) a předá ji sem jako /DBuild=...
; AI modely a asset pack v instalátoru nejsou (5+ GB, licence): patří do {app}\data, spouštěč na ně upozorní.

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
OutputBaseFilename=NEON CUT Setup {#Verze}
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
