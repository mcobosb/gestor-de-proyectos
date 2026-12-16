#define AppName "Gestor de Proyectos"
#define AppVersion "2.5.0"
#define AppPublisher "Manuel Cobos Budia"
#define AppExecutable "GestorDeProyectos.exe"
#define AppCopyright "Copyright © 2026 Manuel Cobos Budia"

[Setup]
AppId={{9A58E46D-14C2-467B-8E08-02A1479AD457}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL=https://github.com/mcobosb/gestor-de-proyectos
AppSupportURL=https://github.com/mcobosb/gestor-de-proyectos/issues
AppCopyright={#AppCopyright}
SetupIconFile=..\iconos\logo.ico
VersionInfoVersion={#AppVersion}.0
VersionInfoCompany={#AppPublisher}
VersionInfoDescription=Gestión de presupuestos, planificación y certificaciones
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
VersionInfoCopyright={#AppCopyright}
DefaultDirName={localappdata}\Programs\Gestor de Proyectos
DefaultGroupName={#AppName}
UninstallDisplayIcon={app}\{#AppExecutable}
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=GestorDeProyectos-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Types]
Name: "full"; Description: "Instalación completa"
Name: "compact"; Description: "Solo el programa base"
Name: "custom"; Description: "Instalación personalizada"; Flags: iscustom

[Components]
Name: "core"; Description: "Programa base y catálogos de consulta"; Types: full compact custom; Flags: fixed
Name: "redaccion"; Description: "Redacción"; Types: full
Name: "redaccion\quality_assurance"; Description: "Aseguramiento de la calidad"; Types: full; Flags: disablenouninstallwarning
Name: "redaccion\price_justification"; Description: "Justificación de precios"; Types: full; Flags: disablenouninstallwarning
Name: "redaccion\rcd"; Description: "RCDs (cruce LER–BCCA2023 opcional)"; Types: full; Flags: disablenouninstallwarning
Name: "redaccion\safety_health"; Description: "Seguridad y Salud (correspondencias automáticas: usar BCCA)"; Types: full; Flags: disablenouninstallwarning
Name: "redaccion\pptp"; Description: "PPTP (correspondencias automáticas: usar BCCA)"; Types: full; Flags: disablenouninstallwarning
Name: "redaccion\planning"; Description: "Planificación"; Types: full; Flags: disablenouninstallwarning
Name: "seguimiento"; Description: "Seguimiento"; Types: full
Name: "seguimiento\certifications"; Description: "Certificaciones"; Types: full; Flags: disablenouninstallwarning
Name: "seguimiento\invoicing"; Description: "Facturación"; Types: full; Flags: disablenouninstallwarning

Name: "utilidades"; Description: "Utilidades"; Types: full
Name: "utilidades\sda"; Description: "Documentación SDA"; Types: full; Flags: disablenouninstallwarning

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"; Flags: unchecked

[InstallDelete]
; Retira solo la entrada compilada de módulos desmarcados en una actualización.
Type: files; Name: "{app}\tools\redaccion\quality_assurance*.pyd"; Components: not redaccion\quality_assurance
Type: files; Name: "{app}\tools\redaccion\price_justification*.pyd"; Components: not redaccion\price_justification
Type: files; Name: "{app}\tools\redaccion\rcd*.pyd"; Components: not redaccion\rcd
Type: files; Name: "{app}\tools\redaccion\safety_health*.pyd"; Components: not redaccion\safety_health
Type: files; Name: "{app}\tools\redaccion\pptp*.pyd"; Components: not redaccion\pptp
Type: files; Name: "{app}\tools\redaccion\planning*.pyd"; Components: not redaccion\planning
Type: files; Name: "{app}\tools\seguimiento\certifications*.pyd"; Components: not seguimiento\certifications
Type: files; Name: "{app}\tools\seguimiento\invoicing*.pyd"; Components: not seguimiento\invoicing
Type: files; Name: "{app}\tools\utilidades\sda*.pyd"; Components: not utilidades\sda
; Retira las antiguas entradas __init__ para que no oculten los nuevos paquetes.
Type: files; Name: "{app}\tools\bim\__init__*.pyd"
Type: files; Name: "{app}\tools\redaccion\__init__*.pyd"
Type: files; Name: "{app}\tools\seguimiento\__init__*.pyd"
Type: files; Name: "{app}\tools\utilidades\__init__*.pyd"
Type: files; Name: "{app}\tools\_shared\__init__*.pyd"
Type: files; Name: "{app}\tools\redaccion\document_structure\__init__*.pyd"
Type: files; Name: "{app}\tools\redaccion\quality_assurance\__init__*.pyd"
Type: files; Name: "{app}\tools\redaccion\price_justification\__init__*.pyd"
Type: files; Name: "{app}\tools\redaccion\rcd\__init__*.pyd"
Type: files; Name: "{app}\tools\redaccion\safety_health\__init__*.pyd"
Type: files; Name: "{app}\tools\redaccion\pptp\__init__*.pyd"
Type: files; Name: "{app}\tools\redaccion\planning\__init__*.pyd"
Type: files; Name: "{app}\tools\seguimiento\certifications\__init__*.pyd"
Type: files; Name: "{app}\tools\seguimiento\invoicing\__init__*.pyd"
Type: files; Name: "{app}\tools\utilidades\sda\__init__*.pyd"
; Desactiva las entradas antiguas sin borrar bibliotecas ni otros datos.
Type: files; Name: "{app}\tools\document_structure\__init__*.pyd"
Type: files; Name: "{app}\tools\quality_assurance\__init__*.pyd"
Type: files; Name: "{app}\tools\price_justification\__init__*.pyd"
Type: files; Name: "{app}\tools\rcd\__init__*.pyd"
Type: files; Name: "{app}\tools\safety_health\__init__*.pyd"
Type: files; Name: "{app}\tools\pptp\__init__*.pyd"
Type: files; Name: "{app}\tools\planning\__init__*.pyd"
Type: files; Name: "{app}\tools\certifications\__init__*.pyd"
Type: files; Name: "{app}\tools\invoicing\__init__*.pyd"

[Files]
#define AppDist "..\build\nuitka\bc3_gui.dist"
Source: "{#AppDist}\*"; DestDir: "{app}"; Excludes: "\tools\*"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: core
Source: "{#AppDist}\tools\*"; DestDir: "{app}\tools"; Flags: ignoreversion; Components: core
Source: "{#AppDist}\tools\_shared\*"; DestDir: "{app}\tools\_shared"; Flags: ignoreversion recursesubdirs; Components: core
Source: "{#AppDist}\tools\bim\*"; DestDir: "{app}\tools\bim"; Flags: ignoreversion recursesubdirs; Components: core
Source: "{#AppDist}\tools\redaccion\document_structure*.pyd"; DestDir: "{app}\tools\redaccion"; Flags: ignoreversion; Components: core
Source: "{#AppDist}\tools\redaccion\quality_assurance*.pyd"; DestDir: "{app}\tools\redaccion"; Flags: ignoreversion; Components: redaccion\quality_assurance
Source: "{#AppDist}\tools\redaccion\price_justification*.pyd"; DestDir: "{app}\tools\redaccion"; Flags: ignoreversion; Components: redaccion\price_justification
Source: "{#AppDist}\tools\redaccion\rcd*.pyd"; DestDir: "{app}\tools\redaccion"; Flags: ignoreversion; Components: redaccion\rcd
Source: "{#AppDist}\tools\redaccion\safety_health*.pyd"; DestDir: "{app}\tools\redaccion"; Flags: ignoreversion; Components: redaccion\safety_health
Source: "{#AppDist}\tools\redaccion\pptp*.pyd"; DestDir: "{app}\tools\redaccion"; Flags: ignoreversion; Components: redaccion\pptp
Source: "{#AppDist}\tools\redaccion\planning*.pyd"; DestDir: "{app}\tools\redaccion"; Flags: ignoreversion; Components: redaccion\planning
Source: "{#AppDist}\tools\seguimiento\certifications*.pyd"; DestDir: "{app}\tools\seguimiento"; Flags: ignoreversion; Components: seguimiento\certifications
Source: "{#AppDist}\tools\seguimiento\invoicing*.pyd"; DestDir: "{app}\tools\seguimiento"; Flags: ignoreversion; Components: seguimiento\invoicing
Source: "{#AppDist}\tools\utilidades\sda*.pyd"; DestDir: "{app}\tools\utilidades"; Flags: ignoreversion; Components: utilidades\sda
Source: "{#AppDist}\tools\redaccion\document_structure\*"; DestDir: "{app}\tools\redaccion\document_structure"; Flags: ignoreversion recursesubdirs createallsubdirs skipifsourcedoesntexist; Components: core
; Consultas utiliza estos CSV aun cuando no estén instalados PPTP o Seguridad y Salud.
Source: "{#AppDist}\tools\redaccion\pptp\docs\unes.csv"; DestDir: "{app}\tools\redaccion\pptp\docs"; Flags: ignoreversion; Components: core
Source: "{#AppDist}\tools\redaccion\safety_health\datos\ntps.csv"; DestDir: "{app}\tools\redaccion\safety_health\datos"; Flags: ignoreversion; Components: core
Source: "{#AppDist}\tools\redaccion\quality_assurance\*"; DestDir: "{app}\tools\redaccion\quality_assurance"; Excludes: "\BIBLIOTECA.zip"; Flags: ignoreversion recursesubdirs; Components: redaccion\quality_assurance
Source: "{#AppDist}\tools\redaccion\price_justification\*"; DestDir: "{app}\tools\redaccion\price_justification"; Excludes: "\BIBLIOTECA.zip"; Flags: ignoreversion recursesubdirs skipifsourcedoesntexist; Components: redaccion\price_justification
Source: "{#AppDist}\tools\redaccion\rcd\*"; DestDir: "{app}\tools\redaccion\rcd"; Excludes: "\BIBLIOTECA.zip"; Flags: ignoreversion recursesubdirs; Components: redaccion\rcd
Source: "{#AppDist}\tools\redaccion\safety_health\*"; DestDir: "{app}\tools\redaccion\safety_health"; Excludes: "\datos\ntps.csv,\BIBLIOTECA.zip"; Flags: ignoreversion recursesubdirs; Components: redaccion\safety_health
Source: "{#AppDist}\tools\redaccion\pptp\*"; DestDir: "{app}\tools\redaccion\pptp"; Excludes: "\docs\unes.csv,\BIBLIOTECA.zip"; Flags: ignoreversion recursesubdirs; Components: redaccion\pptp
Source: "{#AppDist}\tools\redaccion\quality_assurance\BIBLIOTECA.zip"; DestDir: "{app}\tools\redaccion\quality_assurance"; Flags: onlyifdoesntexist; Components: redaccion\quality_assurance
Source: "{#AppDist}\tools\redaccion\price_justification\BIBLIOTECA.zip"; DestDir: "{app}\tools\redaccion\price_justification"; Flags: onlyifdoesntexist; Components: redaccion\price_justification
Source: "{#AppDist}\tools\redaccion\rcd\BIBLIOTECA.zip"; DestDir: "{app}\tools\redaccion\rcd"; Flags: onlyifdoesntexist; Components: redaccion\rcd
Source: "{#AppDist}\tools\redaccion\safety_health\BIBLIOTECA.zip"; DestDir: "{app}\tools\redaccion\safety_health"; Flags: onlyifdoesntexist; Components: redaccion\safety_health
Source: "{#AppDist}\tools\redaccion\pptp\BIBLIOTECA.zip"; DestDir: "{app}\tools\redaccion\pptp"; Flags: onlyifdoesntexist; Components: redaccion\pptp
Source: "{#AppDist}\tools\redaccion\planning\*"; DestDir: "{app}\tools\redaccion\planning"; Flags: ignoreversion recursesubdirs skipifsourcedoesntexist; Components: redaccion\planning
Source: "{#AppDist}\tools\seguimiento\certifications\*"; DestDir: "{app}\tools\seguimiento\certifications"; Flags: ignoreversion recursesubdirs skipifsourcedoesntexist; Components: seguimiento\certifications
Source: "{#AppDist}\tools\seguimiento\invoicing\*"; DestDir: "{app}\tools\seguimiento\invoicing"; Flags: ignoreversion recursesubdirs skipifsourcedoesntexist; Components: seguimiento\invoicing
Source: "{#AppDist}\tools\utilidades\sda\*"; DestDir: "{app}\tools\utilidades\sda"; Flags: ignoreversion recursesubdirs skipifsourcedoesntexist; Components: utilidades\sda
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\MANUAL_USUARIO.md"; DestDir: "{app}\docs"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExecutable}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExecutable}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExecutable}"; WorkingDir: "{app}"; Description: "Iniciar {#AppName}"; Flags: postinstall nowait skipifsilent

[Code]
procedure PreserveLibrary(const ModuleName: String);
var
  OldPath, NewDir, NewPath: String;
begin
  OldPath := ExpandConstant('{app}\tools\') + ModuleName + '\BIBLIOTECA.zip';
  NewDir := ExpandConstant('{app}\tools\redaccion\') + ModuleName;
  NewPath := NewDir + '\BIBLIOTECA.zip';
  if FileExists(OldPath) and not FileExists(NewPath) then begin
    if not ForceDirectories(NewDir) or not
#if Ver >= EncodeVer(7, 0, 0)
      CopyFile(OldPath, NewPath, True) then
#else
      FileCopy(OldPath, NewPath, True) then
#endif
      RaiseException('No se pudo conservar la biblioteca existente: ' + OldPath);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then begin
    PreserveLibrary('quality_assurance');
    PreserveLibrary('price_justification');
    PreserveLibrary('rcd');
    PreserveLibrary('safety_health');
    PreserveLibrary('pptp');
  end;
end;
