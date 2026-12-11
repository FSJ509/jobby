; Builds the Windows installer:  iscc /DAppVersion=1.0.0 /DSrc=..\dist\Jobby /DOut=..\dist packaging\jobby.iss
; Installs for the current user only (no admin rights needed). The person's data lives in %LOCALAPPDATA%\Jobby
; and is kept when Jobby is uninstalled or updated.
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef Src
  #define Src "..\dist\Jobby"
#endif
#ifndef Out
  #define Out "..\dist"
#endif

[Setup]
AppId={{6D1C3A52-7E1B-4C8E-9A0B-4A6E2F0B5D11}
AppName=Jobby
AppVersion={#AppVersion}
AppPublisher=Jobby
DefaultDirName={localappdata}\Programs\Jobby
DefaultGroupName=Jobby
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#Out}
OutputBaseFilename=Jobby-Setup-{#AppVersion}
SetupIconFile=jobby.ico
UninstallDisplayIcon={app}\jobby.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[InstallDelete]
; Old code is replaced on update; the person's data is not here, so it is safe.
Type: filesandordirs; Name: "{app}\app"

[Icons]
Name: "{group}\Jobby"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\jobby.ico"
Name: "{userdesktop}\Jobby"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\jobby.ico"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Put a Jobby shortcut on the desktop"; Flags: checkedonce

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher.py"""; WorkingDir: "{app}"; Description: "Open Jobby now"; Flags: postinstall nowait skipifsilent

[UninstallRun]
; Stop a running Jobby before its files are removed (ignored if it is not running).
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -Command ""try {{ Invoke-WebRequest -UseBasicParsing -Method Post -Uri http://127.0.0.1:8765/api/quit -Body '{{}' -TimeoutSec 3 | Out-Null } catch {{}"""; Flags: runhidden; RunOnceId: "StopJobby"
