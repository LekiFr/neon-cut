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
; knihovny Visual C++, bez kterých se AI na čistých Windows nespustí
Source: "{#Build}\python\msvcp140.dll"; DestDir: "{app}\data\bin\llama"; Flags: ignoreversion
Source: "{#Build}\python\vcruntime140.dll"; DestDir: "{app}\data\bin\llama"; Flags: ignoreversion
Source: "{#Build}\python\vcruntime140_1.dll"; DestDir: "{app}\data\bin\llama"; Flags: ignoreversion
#ifdef Modely
; AI modely a nástroje (licence: THIRD_PARTY.txt) – už zkomprimované, nekomprimovat znovu
Source: "{#Data}\models\gemma-4-E4B-it-Q4_0.gguf"; DestDir: "{app}\data\models"; Flags: nocompression ignoreversion
Source: "{#Data}\models\mmproj-gemma-4-E4B-it-Q8_0.gguf"; DestDir: "{app}\data\models"; Flags: nocompression ignoreversion
Source: "{#Data}\models\face_detection_yunet_2023mar.onnx"; DestDir: "{app}\data\models"; Flags: ignoreversion
Source: "{#Data}\models\yamnet.onnx"; DestDir: "{app}\data\models"; Flags: ignoreversion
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
Type: filesandordirs; Name: "{app}\neon5"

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
Type: filesandordirs; Name: "{app}\neon5"

#ifndef Modely
[Code]
// Malý instalátor: chybějící AI modely si stáhne sám (oficiální zdroje, kontrola SHA-256); co už je, nestahuje.
const N = 16;
var
  DownloadPage: TDownloadWizardPage;
  U, T, D, H: array of String;

procedure Seznam;
begin
  SetArrayLength(U, N); SetArrayLength(T, N); SetArrayLength(D, N); SetArrayLength(H, N);
  U[0] := 'https://huggingface.co/ggml-org/gemma-4-E4B-it-GGUF/resolve/8903cb408c7df39cde2ed15fac397e6d7be92951/gemma-4-E4B-it-Q4_0.gguf'; T[0] := 'gemma.gguf'; D[0] := 'models\gemma-4-E4B-it-Q4_0.gguf'; H[0] := 'a555b900214b477d8880e7832e0b8925e139b0159640036b09fe472b6f2097f2';
  U[1] := 'https://huggingface.co/ggml-org/gemma-4-E4B-it-GGUF/resolve/8903cb408c7df39cde2ed15fac397e6d7be92951/mmproj-gemma-4-E4B-it-Q8_0.gguf'; T[1] := 'mmproj.gguf'; D[1] := 'models\mmproj-gemma-4-E4B-it-Q8_0.gguf'; H[1] := '9257f21a0f5358204b4a612cff83fad2e56412f4f607f0049331ce60c0cf9d34';
  U[2] := 'https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/model.bin'; T[2] := 'turbo_model.bin'; D[2] := 'models\faster-whisper-large-v3-turbo\model.bin'; H[2] := 'e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da';
  U[3] := 'https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/config.json'; T[3] := 'turbo_config.json'; D[3] := 'models\faster-whisper-large-v3-turbo\config.json'; H[3] := 'b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e';
  U[4] := 'https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/preprocessor_config.json'; T[4] := 'turbo_preprocessor_config.json'; D[4] := 'models\faster-whisper-large-v3-turbo\preprocessor_config.json'; H[4] := '7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711';
  U[5] := 'https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/tokenizer.json'; T[5] := 'turbo_tokenizer.json'; D[5] := 'models\faster-whisper-large-v3-turbo\tokenizer.json'; H[5] := '297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd';
  U[6] := 'https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/vocabulary.json'; T[6] := 'turbo_vocabulary.json'; D[6] := 'models\faster-whisper-large-v3-turbo\vocabulary.json'; H[6] := 'c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1';
  U[7] := 'https://github.com/LekiFr/neon-cut/releases/download/modely-1/sk_model.bin'; T[7] := 'sk_model.bin'; D[7] := 'models\whisper-large-v3-turbo-sk-ct2\model.bin'; H[7] := 'a1944faf4a00dc0c1d19b399007c904b875c289e2d9da4456af31a7df7d7f48b';
  U[8] := 'https://github.com/LekiFr/neon-cut/releases/download/modely-1/sk_config.json'; T[8] := 'sk_config.json'; D[8] := 'models\whisper-large-v3-turbo-sk-ct2\config.json'; H[8] := '55ebc10a4fc08a7ec048845e68a0d27fa1e2994adad29112572bf905a1858d62';
  U[9] := 'https://github.com/LekiFr/neon-cut/releases/download/modely-1/sk_preprocessor_config.json'; T[9] := 'sk_preprocessor_config.json'; D[9] := 'models\whisper-large-v3-turbo-sk-ct2\preprocessor_config.json'; H[9] := '654cf18d3e163b948ceaf9766da56ce0b52de265d58673cf61c9376f126bd499';
  U[10] := 'https://github.com/LekiFr/neon-cut/releases/download/modely-1/sk_tokenizer.json'; T[10] := 'sk_tokenizer.json'; D[10] := 'models\whisper-large-v3-turbo-sk-ct2\tokenizer.json'; H[10] := '5c1bf30c9e716e1477bedef846b01be0013daecb89e9e3ef7ab89b23c178df1b';
  U[11] := 'https://github.com/LekiFr/neon-cut/releases/download/modely-1/sk_vocabulary.json'; T[11] := 'sk_vocabulary.json'; D[11] := 'models\whisper-large-v3-turbo-sk-ct2\vocabulary.json'; H[11] := '697ee5a65726e46b4d294d1a243d98e1878f5d81caba17891b1c5ebab7a912a9';
  U[12] := 'https://media.githubusercontent.com/media/opencv/opencv_zoo/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_detection_yunet/face_detection_yunet_2023mar.onnx'; T[12] := 'yunet.onnx'; D[12] := 'models\face_detection_yunet_2023mar.onnx'; H[12] := '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4';
  U[13] := 'https://github.com/ggml-org/llama.cpp/releases/download/b13099/llama-b13099-bin-win-cpu-x64.zip'; T[13] := 'llama.zip'; D[13] := 'bin\llama.zip'; H[13] := 'e660d64f19c5f6a4f777ce311823524a99ac642bd4c34c181c805ddee9dd7c4e';
  U[14] := 'https://huggingface.co/audiomagic/yamnet-onnx/resolve/f25b741c2f0bdc6d7e6db24b5fddda23347dbafd/yamnet.onnx'; T[14] := 'yamnet.onnx'; D[14] := 'models\yamnet.onnx'; H[14] := 'd3835ffbbd4a1bb3e777f0ca217b5007907f5171dd5d17c4236b95b2af8f908e';
  U[15] := 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx'; T[15] := 'postava.onnx'; D[15] := 'models\rembg\models\u2net_human_seg\u2net_human_seg.onnx'; H[15] := '01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c';
end;

function Hotovo(I: Integer): Boolean;
var Cil: String;
begin
  Cil := ExpandConstant('{app}\data\') + D[I];
  if T[I] = 'llama.zip' then Cil := ExpandConstant('{app}\data\bin\llama\llama-server.exe');
  Result := FileExists(Cil) or FileExists(ExpandConstant('{tmp}\') + T[I]);
end;

function Popis(I: Integer): String;
begin
  if (I <= 1) or (I = 13) then Result := 'AI, která čte děj a dívá se na obraz'
  else if I <= 6 then Result := 'přepis řeči'
  else if I <= 11 then Result := 'přesnější přepis slovenštiny'
  else if I = 12 then Result := 'hledání kamery podle obličeje'
  else if I = 14 then Result := 'poznávání smíchu a křiku'
  else Result := 'vyříznutí postavy na náhledovky';
end;

procedure InitializeWizard;
begin
  Seznam;
  DownloadPage := CreateDownloadPage('Stahuji AI modely', 'Jen při první instalaci (asi 7 GB). Podle rychlosti internetu to může trvat i hodinu.', nil);
end;

// Každý model zvlášť: jeden nedostupný soubor nezastaví ostatní ani celou instalaci.
function NextButtonClick(CurPageID: Integer): Boolean;
var I, Kolik: Integer; Chybi: String; Dost: Boolean;
begin
  Result := True;
  if CurPageID <> wpReady then Exit;
  Kolik := 0;
  for I := 0 to N - 1 do
    if not Hotovo(I) then Kolik := Kolik + 1;
  if Kolik = 0 then Exit;
  DownloadPage.Show;
  try
    repeat
      Chybi := '';
      Dost := False;
      for I := 0 to N - 1 do
        if (not Dost) and (not Hotovo(I)) then begin
          DownloadPage.Clear;
          DownloadPage.Add(U[I], T[I], H[I]);
          try
            DownloadPage.Download;
          except
            Log(T[I] + ': ' + GetExceptionMessage);
            if DownloadPage.AbortedByUser then begin
              Dost := True;
              Result := False;
            end else if Pos(Popis(I), Chybi) = 0 then
              Chybi := Chybi + #13#10 + '• ' + Popis(I);
          end;
        end;
      if (not Dost) and (Chybi <> '') then
        Dost := SuppressibleTaskDialogMsgBox('Něco se nepovedlo stáhnout',
          'Chybí:' + Chybi + #13#10#13#10 + 'Zkontroluj internet a zkus to znovu. NEON CUT se nainstaluje i bez toho, jen bude umět míň. ' +
          'Když instalátor později spustíš znovu, stáhne jen to, co chybí.', mbError, MB_YESNO, ['Zkusit znovu', 'Pokračovat bez toho'], 0, IDNO) = IDNO;
    until Dost or (Chybi = '');
  finally
    DownloadPage.Hide;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var I, Kod: Integer; Z, Cil: String;
begin
  if CurStep <> ssPostInstall then Exit;
  for I := 0 to N - 1 do begin
    Z := ExpandConstant('{tmp}\') + T[I];
    Cil := ExpandConstant('{app}\data\') + D[I];
    if FileExists(Z) then begin
      ForceDirectories(ExtractFileDir(Cil));
      DeleteFile(Cil);
      if not RenameFile(Z, Cil) then FileCopy(Z, Cil, False);
    end;
  end;
  Z := ExpandConstant('{app}\data\bin\llama.zip');
  if FileExists(Z) then begin
    Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -Force -LiteralPath ''' + Z +
         ''' -DestinationPath ''' + ExpandConstant('{app}\data\bin\llama') + '''"', '', SW_HIDE, ewWaitUntilTerminated, Kod);
    DeleteFile(Z);
  end;
end;
#endif
