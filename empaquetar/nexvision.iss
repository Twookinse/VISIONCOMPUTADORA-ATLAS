; =====================================================================
;  NEX VISION - INSTALADOR PARA LA PC DEL LOCAL (Inno Setup 6)
;  No se compila a mano: lo arma empaquetar\construir.ps1, que prepara la
;  carpeta {#Fuente} (Python propio, codigo compilado, panel, modelo) y llama
;  a ISCC con /DFuente, /DSalida y /DVersion.
;
;  - No necesita Python ni internet en la PC del local.
;  - Instala en C:\NexVision (fuera de "Archivos de programa": el sistema
;    escribe su base de datos y sus fotos dentro de su carpeta).
;  - Al actualizar (instalar una version nueva encima) se conservan los
;    registros (output\), los enlaces RTSP (config\cameras.json), las zonas
;    (config\zones\) y el .env.
; =====================================================================

#ifndef Fuente
  #define Fuente "D:\NexVision_construccion\NexVision"
#endif
#ifndef Salida
  #define Salida "D:\VISIONCOMPUTADORA ATLAS"
#endif
#ifndef Version
  #define Version "1.0.0"
#endif
; Nombre de los accesos directos (las pruebas del instalador usan otro para no pisar los de desarrollo)
#ifndef Nombre
  #define Nombre "Nex Vision"
#endif

[Setup]
AppId={{8E0B6C1F-5B6E-4C1E-9F2A-4E1D2C3B4A50}
AppName=Nex Vision
AppVersion={#Version}
AppVerName=Nex Vision {#Version}
AppPublisher=Nex Vision
DefaultDirName=C:\NexVision
DisableProgramGroupPage=yes
PrivilegesRequired=admin
; Solo para probar el instalador sin permisos de administrador: /CURRENTUSER /DIR=...
PrivilegesRequiredOverridesAllowed=commandline
OutputDir={#Salida}
OutputBaseFilename=NexVision_Setup_{#Version}
SetupIconFile={#Fuente}\app\nex_vision.ico
UninstallDisplayIcon={app}\app\nex_vision.ico
UninstallDisplayName=Nex Vision
Compression=lzma2/normal
SolidCompression=yes
LZMANumBlockThreads=4
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
UsedUserAreasWarning=no
CloseApplications=no
DiskSpanning=no

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "escritorio"; Description: "Crear el ícono Nex Vision en el escritorio"
Name: "autoarranque"; Description: "Empezar a contar solo al encender la PC (recomendado)"
Name: "nosuspender"; Description: "Evitar que la PC se suspenda con el cargador conectado (si se suspende, deja de contar)"
Name: "remoto"; Description: "Permitir ver el panel desde el celular (crea una contraseña)"; Flags: unchecked

[Dirs]
Name: "{app}"; Permissions: users-modify
Name: "{app}\output"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{app}\config"; Permissions: users-modify

[InstallDelete]
; Al actualizar: el Python y el codigo se reemplazan enteros (sin mezclar versiones)
Type: filesandordirs; Name: "{app}\python"
Type: files; Name: "{app}\src*.pyd"

[Files]
Source: "{#Fuente}\*"; DestDir: "{app}"; Excludes: "\config\zones\*,\.env"; Flags: recursesubdirs createallsubdirs ignoreversion
; Zonas y ajustes: solo la primera vez (en el local se pueden redibujar las zonas)
Source: "{#Fuente}\config\zones\*"; DestDir: "{app}\config\zones"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#Fuente}\.env"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{autodesktop}\{#Nombre}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\abrir_nex.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\app\nex_vision.ico"; Comment: "Abrir el panel de Nex Vision"; Tasks: escritorio
Name: "{autoprograms}\{#Nombre}\Nex Vision"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\abrir_nex.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\app\nex_vision.ico"; Comment: "Abrir el panel de Nex Vision"
Name: "{autoprograms}\{#Nombre}\Detener Nex Vision"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\detener_nex.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\app\nex_vision.ico"; Comment: "Detener Nex Vision (mantenimiento)"
Name: "{userstartup}\{#Nombre} (conteo automatico)"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\servidor.py"""; WorkingDir: "{app}"; IconFilename: "{app}\app\nex_vision.ico"; Tasks: autoarranque
; Herramientas para quien instala (dentro de la carpeta del programa, no en el menu del personal)
Name: "{app}\Empezar de cero (borrar registros de prueba)"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\empezar_de_cero.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\app\nex_vision.ico"

[Run]
Filename: "{sys}\powercfg.exe"; Parameters: "/change standby-timeout-ac 0"; Flags: runhidden; Tasks: nosuspender
Filename: "{sys}\powercfg.exe"; Parameters: "/change hibernate-timeout-ac 0"; Flags: runhidden; Tasks: nosuspender
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\acceso_remoto.pyw"""; WorkingDir: "{app}"; Tasks: remoto; StatusMsg: "Configurando el acceso desde el celular..."
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\abrir_nex.pyw"""; WorkingDir: "{app}"; Description: "Abrir Nex Vision ahora"; Flags: postinstall nowait skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: """{app}\app\servidor.py"" --stop"; WorkingDir: "{app}"; Flags: runhidden; RunOnceId: "DetenerNex"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app\__pycache__"
Type: filesandordirs; Name: "{app}\scripts\__pycache__"

[Code]
// Si ya hay una version instalada y funcionando, detenerla antes de reemplazar sus archivos
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
  Py: String;
begin
  Result := '';
  Py := ExpandConstant('{app}\python\python.exe');
  if FileExists(Py) then
    Exec(Py, '"' + ExpandConstant('{app}\app\servidor.py') + '" --stop', ExpandConstant('{app}'),
         SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;
