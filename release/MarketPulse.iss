#ifndef AppVersion
  #error AppVersion must be supplied by build-windows.ps1.
#endif

[Setup]
AppId=MarketPulse.Desktop
AppName=Market Pulse
AppVersion={#AppVersion}
AppPublisher=Market Pulse
DefaultDirName={localappdata}\Programs\Market Pulse
DefaultGroupName=Market Pulse
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=MarketPulse-{#AppVersion}-Setup
UninstallDisplayIcon={app}\MarketPulse.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "..\dist\MarketPulse\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Market Pulse"; Filename: "{app}\MarketPulse.exe"; WorkingDir: "{app}"
