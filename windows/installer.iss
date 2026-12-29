#ifndef Version
  #define Version "1.1.0-beta"
#endif
[Setup]
AppName=RTSP Studio
AppVersion={#Version}
AppPublisher=Samuel Ferreira (NexTISeg)
AppPublisherURL=https://nextiseg.site
DefaultDirName={autopf}\RTSP Studio
DefaultGroupName=RTSP Studio
OutputDir=..\dist
OutputBaseFilename=RTSP-Studio-Setup-{#Version}
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
SetupIconFile=rtsp-studio.ico
UninstallDisplayIcon={app}\rtsp-studio.ico
LicenseFile=..\LICENSE.txt
InfoBeforeFile=..\TERMOS-DE-USO-BETA.txt
[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; Flags: unchecked
[Files]
Source: "..\build\pkg\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\LICENSE.txt"; DestDir: "{app}"; AfterInstall: SaveDataPath
Source: "..\TERMOS-DE-USO-BETA.txt"; DestDir: "{app}"
Source: "..\THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"
Source: "rtsp-studio.ico"; DestDir: "{app}"
[Icons]
Name: "{group}\RTSP Studio"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\main.py"" open"; IconFilename: "{app}\rtsp-studio.ico"
Name: "{group}\Desinstalar RTSP Studio"; Filename: "{uninstallexe}"
Name: "{autodesktop}\RTSP Studio"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\main.py"" open"; IconFilename: "{app}\rtsp-studio.ico"; Tasks: desktopicon
[Run]
Filename: "{app}\python\python.exe"; Parameters: """{app}\app\main.py"" setup"; Flags: runhidden waituntilterminated; StatusMsg: "Configurando serviço e firewall..."
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\main.py"" open"; Description: "Abrir o RTSP Studio"; Flags: postinstall nowait skipifsilent
[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: """{app}\app\main.py"" remove"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveService"
[UninstallDelete]
Type: filesandordirs; Name: "{app}"
[Code]
var
  DataPage: TInputDirWizardPage;
  DataDir: String;

procedure InitializeWizard;
begin
  DataPage := CreateInputDirPage(wpSelectDir, 'Pasta de dados', 'Onde guardar câmeras, vídeos e configurações?',
    'Escolha a pasta onde o RTSP Studio guardará os dados (câmeras, vídeos, logs e configurações). Será criada dentro dela uma subpasta chamada "RTSP Studio". Os vídeos podem ocupar bastante espaço.', False, '');
  DataPage.Add('');
  DataPage.Values[0] := GetPreviousData('DataParent', ExpandConstant('{commonappdata}'));
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'DataParent', DataPage.Values[0]);
end;

procedure SaveDataPath;
var D: String;
begin
  D := AddBackslash(DataPage.Values[0]) + 'RTSP Studio';
  ForceDirectories(D);
  SaveStringToFile(ExpandConstant('{app}\datapath.txt'), D, False);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var R: Integer;
begin
  if FileExists(ExpandConstant('{app}\python\python.exe')) then
    Exec(ExpandConstant('{app}\python\python.exe'), ExpandConstant('"{app}\app\main.py" stop'), '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var T: AnsiString;
begin
  if CurUninstallStep = usUninstall then
  begin
    DataDir := ExpandConstant('{commonappdata}\RTSP Studio');
    if LoadStringFromFile(ExpandConstant('{app}\datapath.txt'), T) then DataDir := Trim(String(T));
  end;
  if (CurUninstallStep = usPostUninstall) and (not UninstallSilent) then
    if SameText(ExtractFileName(DataDir), 'RTSP Studio') then
      if MsgBox('Deseja apagar também as câmeras, vídeos e configurações do RTSP Studio?' + #13#10 + DataDir, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
end;
