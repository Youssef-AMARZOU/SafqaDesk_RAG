; SafqaDesk Windows installer in the six official UN languages [2026-11-30]
; Arabic, Chinese (Simplified), English, French, Russian, Spanish.
; Build: packaging\build_installer.bat (PyInstaller bundle first, then this script).
; [2026-12-06] Packages the window build (packaging\desktop.py -> build\dist_desktop): SafqaDesk
; opens in its own window, with no browser and no console. Installing over the console version
; replaces it (see [InstallDelete]).
;
; Wizard: language -> Welcome -> Folder -> Shortcuts -> Ready -> Install -> Finish (launch).
; The language picked here is written to {app}\lang.txt and becomes the app's
; default interface language (the user can change it in the app header).
; Tender files live in %USERPROFILE%\SafqaDesk_Dossiers and are NOT removed on uninstall.

#define AppName "SafqaDesk"
#define AppVersion "0.1.0"
#define AppExe "SafqaDesk.exe"

[Setup]
AppId={{47322A15-641E-4A1F-B72D-0072B56F9AE1}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ShowLanguageDialog=yes
LanguageDetectionMethod=uilanguage
WizardStyle=modern
SetupIconFile=safqadesk.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
OutputDir=..\build\installer
OutputBaseFilename=SafqaDesk-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes

[Languages]
Name: "arabic";  MessagesFile: "compiler:Languages\Arabic.isl"
Name: "chinese"; MessagesFile: "languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "french";  MessagesFile: "compiler:Languages\French.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[CustomMessages]
arabic.AppLang=ar
chinese.AppLang=zh
english.AppLang=en
french.AppLang=fr
russian.AppLang=ru
spanish.AppLang=es
arabic.AppComment=تحليل ملفات طلب العروض (DCE) وتدقيق BPDE
chinese.AppComment=招标文件（DCE）分析与 BPDE 审核
english.AppComment=Tender file (DCE) analysis and BPDE audit
french.AppComment=Analyse de DCE et audit BPDE
russian.AppComment=Анализ тендерной документации (DCE) и проверка BPDE
spanish.AppComment=Análisis de pliegos (DCE) y auditoría BPDE

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\build\dist_desktop\SafqaDesk\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; Comment: "{cm:AppComment}"
Name: "{autoprograms}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Comment: "{cm:AppComment}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[InstallDelete]
; old console bundle: its libraries are not all in the window build
Type: filesandordirs; Name: "{app}\_internal"

[UninstallDelete]
Type: files; Name: "{app}\lang.txt"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    SaveStringToFile(ExpandConstant('{app}\lang.txt'), ExpandConstant('{cm:AppLang}'), False);
end;
