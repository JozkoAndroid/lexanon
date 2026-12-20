; Lexanon installer (Inno Setup 6). Built by .github/workflows/build-windows.yml:
;   ISCC.exe /DAppVersion=1.0.0 packaging\lexanon.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{5B7E2C41-9D3A-4F6B-8E21-7A4C0D9F3B65}
AppName=Lexanon
AppVersion={#AppVersion}
AppVerName=Lexanon {#AppVersion}
AppPublisher=Lexanon
DefaultDirName={autopf}\Lexanon
DefaultGroupName=Lexanon
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=Lexanon-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; admin rights: needed to add the firewall rule that keeps Lexanon offline
PrivilegesRequired=admin
WizardStyle=modern
UninstallDisplayIcon={app}\Lexanon.exe
UninstallDisplayName=Lexanon
; Lexanon.exe holds this mutex while it runs: setup and uninstall ask to close it first
AppMutex=LexanonRunning,Global\LexanonRunning
CloseApplications=yes

[Languages]
Name: "sk"; MessagesFile: "compiler:Languages\Slovak.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\Lexanon\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; an update replaces the whole program folder (no stale files from an older version)
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\Lexanon"; Filename: "{app}\Lexanon.exe"
Name: "{autodesktop}\Lexanon"; Filename: "{app}\Lexanon.exe"; Tasks: desktopicon

[Run]
; Windows Firewall: Lexanon.exe may not send or receive anything over the network
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Lexanon (bez internetu)"""; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Lexanon (bez internetu)"" dir=out action=block program=""{app}\Lexanon.exe"" enable=yes"; Flags: runhidden; StatusMsg: "Nastavujem bránu firewall: Lexanon nebude mať prístup na internet..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Lexanon (bez internetu)"" dir=in action=block program=""{app}\Lexanon.exe"" enable=yes"; Flags: runhidden
Filename: "{app}\Lexanon.exe"; Description: "{cm:LaunchProgram,Lexanon}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; anything Lexanon created in its program folder goes too (the folder must not be left behind)
Type: filesandordirs; Name: "{app}"

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Lexanon (bez internetu)"""; Flags: runhidden; RunOnceId: "LexanonFirewall"

[Code]
const
  WV2 = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function WebView2Present(): Boolean;
var
  v: String;
begin
  Result :=
    (RegQueryStringValue(HKLM32, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WV2, 'pv', v) and (v <> '') and (v <> '0.0.0.0')) or
    (RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\' + WV2, 'pv', v) and (v <> '') and (v <> '0.0.0.0'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (not WebView2Present()) and (not WizardSilent()) then
    MsgBox('Lexanon potrebuje súčasť Microsoft Edge WebView2 Runtime, ktorá v tomto počítači zrejme chýba.' + #13#10#13#10 +
           'Stiahnite ju zadarmo zo stránky Microsoftu (vyhľadajte „WebView2 Runtime“), nainštalujte ju a potom spustite Lexanon.',
           mbInformation, MB_OK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  d: String;
begin
  // settings, log and the encrypted restore keys live in %APPDATA%\Lexanon; the saved anonymized files stay
  if CurUninstallStep = usPostUninstall then
  begin
    d := ExpandConstant('{userappdata}\Lexanon');
    if DirExists(d) and (SuppressibleMsgBox(
         'Odstrániť aj nastavenia Lexanonu a uložené kľúče na obnovu mien?' + #13#10#13#10 +
         'Bez kľúčov už nebude možné vrátiť pôvodné mená do textov, ktoré Lexanon anonymizoval. ' +
         'Anonymizované súbory, ktoré ste uložili, zostanú.',
         mbConfirmation, MB_YESNO, IDYES) = IDYES) then
      DelTree(d, True, True, True);
  end;
end;
