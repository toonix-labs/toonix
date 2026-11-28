; Toonix installer (Inno Setup 6). Fase M11b.
;   packaging\build_installer.bat   (builds dist\Toonix first, then dist\Toonix-Setup.exe)
; Update from inside Toonix (M12b3b, toonix/update.py): /VERYSILENT /SUPPRESSMSGBOXES /NORESTART plus
;   /TOONIXPID=<pid>     wait (max 60 s) for that Toonix process to close before touching any file
;   /TOONIXRELAUNCH=1    reopen Toonix after a successful install (a failed install leaves the old version)
;
; Rules:
; - Only the program folder is installed/removed. User data, models, settings, backups and keys live in
;   %LOCALAPPDATA%\Toonix (toonix/paths.py) and are NEVER removed, unless the user answers "Yes" to an explicit
;   question on uninstall (default "No").
; - Fixed AppId: a newer installer updates the same installation in place and keeps all user data.
; - WebView2 is checked and installed when missing; AI models are downloaded with progress and SHA-256 check,
;   skipping those already present (Toonix.exe --setup-models verifies them afterwards).

#ifndef AppVersion
  #define AppVersion "0.1.3"
#endif
#define AppName "Toonix"
#define WebView2Key "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

[Setup]
AppId={{3A94469A-3C98-4D11-B172-07A0F442B642}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Toonix
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; models (~210 MB) are downloaded on top of the files
ExtraDiskSpaceRequired=230000000
OutputDir=..\dist
OutputBaseFilename=Toonix-Setup
SetupIconFile=..\client\icon.ico
UninstallDisplayIcon={app}\Toonix.exe
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
ptbr.DesktopIcon=Criar atalho na área de trabalho
en.DesktopIcon=Create a desktop shortcut
ptbr.Downloading=Baixando componentes
en.Downloading=Downloading components
ptbr.DownloadingDesc=WebView2 (se faltar) e os modelos de IA do Toonix. Os arquivos já presentes não são baixados de novo.
en.DownloadingDesc=WebView2 (if missing) and the Toonix AI models. Files already present are not downloaded again.
ptbr.DownloadFailed=Não foi possível baixar tudo agora: %1%n%nO Toonix será instalado assim mesmo. Os modelos podem ser baixados depois executando "Toonix.exe --setup-models".
en.DownloadFailed=Some downloads failed: %1%n%nToonix will be installed anyway. The models can be downloaded later with "Toonix.exe --setup-models".
ptbr.InstallingWebView2=Instalando o Microsoft Edge WebView2...
en.InstallingWebView2=Installing Microsoft Edge WebView2...
ptbr.CheckingModels=Conferindo os modelos de IA...
en.CheckingModels=Checking the AI models...
ptbr.RemoveData=Remover também os SEUS DADOS do Toonix?%n%n%1%n%nIsso apaga projetos, modelos de IA, configurações, backups e chaves salvas. Não pode ser desfeito.%n%nEscolha "Não" para mantê-los (recomendado).
en.RemoveData=Also remove YOUR Toonix DATA?%n%n%1%n%nThis deletes projects, AI models, settings, backups and saved keys. It cannot be undone.%n%nChoose "No" to keep them (recommended).
ptbr.OpenToonix=Abrir o Toonix
en.OpenToonix=Open Toonix

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\Toonix\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Toonix.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Toonix.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Toonix.exe"; Description: "{cm:OpenToonix}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Toonix.exe"; Flags: nowait; Check: RelaunchAfterUpdate

[InstallDelete]
; a differential update may have added files the old installer does not know: start from a clean program folder
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\.toonix-update"

[UninstallDelete]
; only the program folder; %LOCALAPPDATA%\Toonix is handled (and kept by default) in CurUninstallStepChanged
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\.toonix-update"

[Code]
const
  WebView2Url = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703';
  DetectorUrl = 'https://huggingface.co/ogkalu/comic-text-and-bubble-detector/resolve/main/detector-v4-s_int8.onnx?download=true';
  DetectorSha = '5fe9e4f576e49d4e7e8b0e029d6d3cdc252abd4694113e1cae120e62c931ea79';
  LamaUrl = 'https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx?download=true';
  LamaSha = '1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6';

var
  DownloadPage: TDownloadWizardPage;
  NeedWebView2: Boolean;

function OpenProcess(Access: DWORD; Inherit: BOOL; ProcessId: DWORD): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: THandle; Milliseconds: DWORD): DWORD;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';

function RelaunchAfterUpdate: Boolean;
begin
  Result := ExpandConstant('{param:TOONIXRELAUNCH|0}') = '1';
end;

function InitializeSetup: Boolean;
var
  Pid: Integer;
  Process: THandle;
begin
  Result := True;
  // started by Toonix's updater: let that Toonix close and release its files first (CloseApplications is the
  // fallback if it is still running after 60 s)
  Pid := StrToIntDef(ExpandConstant('{param:TOONIXPID|0}'), 0);
  if Pid > 0 then
  begin
    Process := OpenProcess($00100000, False, Pid);   // SYNCHRONIZE
    if Process <> 0 then
    begin
      WaitForSingleObject(Process, 60000);
      CloseHandle(Process);
    end;
  end;
end;

function UserDataDir: String;
begin
  Result := ExpandConstant('{localappdata}\Toonix');
end;

function ModelsDir: String;
begin
  Result := UserDataDir + '\models';
end;

function HasValue(Root: Integer; const Key: String): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0');
end;

function WebView2Installed: Boolean;
begin
  Result := HasValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{#WebView2Key}')
    or HasValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{#WebView2Key}')
    or HasValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{#WebView2Key}');
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage(CustomMessage('Downloading'), CustomMessage('DownloadingDesc'), nil);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID <> wpReady then
    Exit;
  NeedWebView2 := not WebView2Installed;
  DownloadPage.Clear;
  if NeedWebView2 then
    DownloadPage.Add(WebView2Url, 'MicrosoftEdgeWebview2Setup.exe', '');
  if not FileExists(ModelsDir + '\comic_bubble_detector.onnx') then
    DownloadPage.Add(DetectorUrl, 'comic_bubble_detector.onnx', DetectorSha);
  if not FileExists(ModelsDir + '\lama_fp32.onnx') then
    DownloadPage.Add(LamaUrl, 'lama_fp32.onnx', LamaSha);
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;          // progress, speed, size; SHA-256 checked; Cancel stops it
    except
      if not DownloadPage.AbortedByUser then
        MsgBox(FmtMessage(CustomMessage('DownloadFailed'), [GetExceptionMessage]), mbInformation, MB_OK)
      else
        Result := False;              // the user cancelled: stay on the Ready page, nothing installed
    end;
  finally
    DownloadPage.Hide;
  end;
end;

procedure PlaceModel(const Name: String);
begin
  // a checked download (SHA-256) goes into the user folder; an existing model is never overwritten here
  if FileExists(ExpandConstant('{tmp}\' + Name)) and not FileExists(ModelsDir + '\' + Name) then
  begin
    ForceDirectories(ModelsDir);
    CopyFile(ExpandConstant('{tmp}\' + Name), ModelsDir + '\' + Name, True);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  if CurStep <> ssPostInstall then
    Exit;
  if NeedWebView2 and FileExists(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe')) then
  begin
    WizardForm.StatusLabel.Caption := CustomMessage('InstallingWebView2');
    Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '', SW_HIDE,
         ewWaitUntilTerminated, Code);
  end;
  PlaceModel('comic_bubble_detector.onnx');
  PlaceModel('lama_fp32.onnx');
  // verifies size + SHA-256 of what is there (re-downloads only damaged/missing files)
  if FileExists(ModelsDir + '\comic_bubble_detector.onnx') and FileExists(ModelsDir + '\lama_fp32.onnx') then
  begin
    WizardForm.StatusLabel.Caption := CustomMessage('CheckingModels');
    Exec(ExpandConstant('{app}\Toonix.exe'), '--setup-models', '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent and DirExists(UserDataDir) then
    if MsgBox(FmtMessage(CustomMessage('RemoveData'), [UserDataDir]), mbConfirmation,
              MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(UserDataDir, True, True, True);
end;
