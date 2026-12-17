; Inno Setup script. Build with:  iscc /DAppVersion=0.1.0 installer\installer.iss
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
[Setup]
AppId={{6B1F0D4E-5C0A-4F57-9B37-51A1B2A5D0C1}
AppName=Spotify Intelligence Lab
AppVersion={#AppVersion}
AppPublisher=Spotify Intelligence Lab
DefaultDirName={autopf}\Spotify Intelligence Lab
DefaultGroupName=Spotify Intelligence Lab
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist-installer
OutputBaseFilename=SpotifyIntelligenceLab-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=app.ico
UninstallDisplayIcon={app}\SpotifyIntelligenceLab.exe
DisableProgramGroupPage=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: checkedonce

[Files]
Source: "..\dist\SpotifyIntelligenceLab\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Spotify Intelligence Lab"; Filename: "{app}\SpotifyIntelligenceLab.exe"
Name: "{autodesktop}\Spotify Intelligence Lab"; Filename: "{app}\SpotifyIntelligenceLab.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SpotifyIntelligenceLab.exe"; Description: "Start Spotify Intelligence Lab"; Flags: nowait postinstall skipifsilent

; Your listening data lives in %USERPROFILE%\.spotify-intelligence-lab and is never removed by uninstalling.
