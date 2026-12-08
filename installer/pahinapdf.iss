; Inno Setup script for Pahina PDF. Built by installer\build.cmd after PyInstaller has made dist\PahinaPDF.
; Installs for the current user only: no administrator rights, nothing outside the user's own folders and HKCU.

#define AppName "Pahina PDF"
#define AppVersion "1.1.3"
#define AppExe "PahinaPDF.exe"

[Setup]
AppId={{F615A7EA-8407-4306-8341-51630411E87D}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Pahina PDF
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=PahinaPDF-Setup-{#AppVersion}
SetupIconFile=..\resources\app.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
InfoAfterFile=README_FIRST.txt

[Tasks]
Name: "desktopicon"; Description: "Put a Pahina PDF shortcut on the desktop"; Flags: unchecked

[Files]
; the program (PyInstaller one-folder build)
Source: "..\dist\PahinaPDF\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
; AGPL-3.0: the people you give the program to must be able to get its source, so it goes along (no .venv, .claude, build, dist, _working)
Source: "..\*"; DestDir: "{app}\source"; Excludes: ".venv\*,.claude\*,build\*,dist\*,_working\*,.pytest_cache\*,__pycache__,*.pyc,*.pyo,resources\tessdata\*.traineddata,*.tmp"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; "Open with" list for .pdf. This does NOT make Pahina PDF the default program for PDF files.
Root: HKCU; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "PahinaPDF.pdf"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\PahinaPDF.pdf"; ValueType: string; ValueData: "PDF document"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\PahinaPDF.pdf\DefaultIcon"; ValueType: string; ValueData: "{app}\{#AppExe},0"
Root: HKCU; Subkey: "Software\Classes\PahinaPDF.pdf\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
