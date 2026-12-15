# =====================================================================
#  NEX VISION - INSTALADOR PARA WINDOWS
#  Se ejecuta UNA vez en la PC del local (doble clic en Instalar_Nex.bat).
#
#  Deja todo listo:
#   - Entorno de Python (.venv) con las librerias de requirements.txt
#   - Configuracion inicial (config/cameras.json y .env)
#   - Icono "Nex Vision" en el escritorio y en el menu Inicio
#   - Arranque automatico del conteo al iniciar sesion en Windows
#
#  Opciones:
#   -SinArranqueAutomatico   No iniciar el conteo al encender la PC
#   -NoSuspender             Evitar que la PC se suspenda (si se suspende, deja de contar)
#   -ReconstruirPanel        Volver a compilar el panel (requiere Node.js)
#   -Desinstalar             Quitar los accesos directos y el arranque automatico
# =====================================================================
param(
    [switch]$SinArranqueAutomatico,
    [switch]$NoSuspender,
    [switch]$ReconstruirPanel,
    [switch]$Desinstalar
)

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Venv = Join-Path $Root ".venv"
$Py = Join-Path $Venv "Scripts\python.exe"
$Pyw = Join-Path $Venv "Scripts\pythonw.exe"
$Icon = Join-Path $Root "app\nex_vision.ico"
$Desktop = [Environment]::GetFolderPath("Desktop")
$Startup = [Environment]::GetFolderPath("Startup")
$StartMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "Nex Vision"
$LnkDesktop = Join-Path $Desktop "Nex Vision.lnk"
$LnkStartup = Join-Path $Startup "Nex Vision (conteo automatico).lnk"

function Titulo([string]$t) { Write-Host ""; Write-Host "== $t ==" -ForegroundColor Cyan }
function Ok([string]$t) { Write-Host "   [OK] $t" -ForegroundColor Green }
function Aviso([string]$t) { Write-Host "   [AVISO] $t" -ForegroundColor Yellow }
function Falla([string]$t) { Write-Host "   [ERROR] $t" -ForegroundColor Red }

function Crear-Acceso([string]$Ruta, [string]$Script, [string]$Descripcion) {
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut($Ruta)
    $lnk.TargetPath = $Pyw
    $lnk.Arguments = '"' + (Join-Path $Root $Script) + '"'
    $lnk.WorkingDirectory = $Root
    $lnk.IconLocation = "$Icon,0"
    $lnk.Description = $Descripcion
    $lnk.Save()
}

function Es-Administrador {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal($id)).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

# ---------------------------------------------------------------------
if ($Desinstalar) {
    Titulo "Quitando Nex Vision de esta PC"
    if (Test-Path $Py) { & $Py (Join-Path $Root "app\servidor.py") --stop | Out-Null }
    foreach ($item in @($LnkDesktop, $LnkStartup, $StartMenu)) {
        if (Test-Path $item) { Remove-Item $item -Recurse -Force; Ok "Eliminado: $item" }
    }
    Write-Host ""
    Write-Host "Los datos (carpeta output), la configuracion y el programa NO se borraron."
    exit 0
}

Write-Host "=============================================================" -ForegroundColor Cyan
Write-Host "   NEX VISION - INSTALACION" -ForegroundColor Cyan
Write-Host "   Carpeta: $Root"
Write-Host "=============================================================" -ForegroundColor Cyan

# ---------------------------------------------------------------------
Titulo "1/7 Python"
$PyBase = $null
foreach ($cand in @(@("py", "-3.11"), @("py", "-3.12"), @("py", "-3.10"), @("python"))) {
    $exe = $cand[0]
    $extra = @()
    if ($cand.Count -gt 1) { $extra = $cand[1..($cand.Count - 1)] }
    try {
        $v = & $exe @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and "$v" -match '^3\.(10|11|12)$') {
            $PyBase = $cand
            Ok "Python $v encontrado"
            break
        }
    } catch { }
}
if (-not $PyBase -and -not (Test-Path $Py)) {
    Falla "No se encontro Python 3.10, 3.11 o 3.12."
    Write-Host "   Instala Python 3.11 desde https://www.python.org/downloads/windows/"
    Write-Host "   (marca 'Add python.exe to PATH') y vuelve a ejecutar el instalador."
    exit 1
}

# ---------------------------------------------------------------------
Titulo "2/7 Entorno de Python del programa (.venv)"
if (Test-Path $Py) {
    Ok "Ya existe"
} else {
    $exe = $PyBase[0]
    $extra = @()
    if ($PyBase.Count -gt 1) { $extra = $PyBase[1..($PyBase.Count - 1)] }
    & $exe @extra -m venv $Venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $Py)) { Falla "No se pudo crear el entorno .venv"; exit 1 }
    Ok "Entorno creado"
}

# ---------------------------------------------------------------------
Titulo "3/7 Librerias (la primera vez puede tardar 10-20 minutos)"
& $Py -m pip install --upgrade pip --disable-pip-version-check -q
& $Py -m pip install -r (Join-Path $Root "requirements.txt") --disable-pip-version-check
if ($LASTEXITCODE -ne 0) {
    Falla "No se pudieron instalar las librerias. Revisa la conexion a internet y vuelve a intentarlo."
    exit 1
}
Ok "Librerias instaladas"

# ---------------------------------------------------------------------
Titulo "4/7 Panel (dashboard)"
$Dist = Join-Path $Root "dashboard\dist\index.html"
if ($ReconstruirPanel -or -not (Test-Path $Dist)) {
    if (Get-Command npm -ErrorAction SilentlyContinue) {
        Push-Location (Join-Path $Root "dashboard")
        npm ci
        npm run build
        Pop-Location
    } elseif (-not (Test-Path $Dist)) {
        Falla "Falta el panel compilado (dashboard\dist) y Node.js no esta instalado."
        exit 1
    } else {
        Aviso "Node.js no esta instalado: se usa el panel ya compilado."
    }
}
if (Test-Path $Dist) { Ok "Panel listo" } else { Falla "No se pudo compilar el panel"; exit 1 }

# ---------------------------------------------------------------------
Titulo "5/7 Configuracion"
$CamCfg = Join-Path $Root "config\cameras.json"
if (-not (Test-Path $CamCfg)) {
    Copy-Item (Join-Path $Root "config\cameras.example.json") $CamCfg
    Ok "config\cameras.json creado desde la plantilla"
} else {
    Ok "config\cameras.json ya existe (se conserva)"
}

$Modelo = & $Py -c "import sys; sys.path.insert(0, '.'); from src.config.cameras import get_default_model; print(get_default_model())"
if (Test-Path (Join-Path $Root $Modelo)) {
    Ok "Modelo: $Modelo"
} else {
    Aviso "Falta el modelo $Modelo"
    Write-Host "   Copia el archivo .pt a la carpeta models\custom\ (ver docs\GUIA_INSTALACION.md)."
}

$EnvFile = Join-Path $Root ".env"
if (-not (Test-Path $EnvFile)) { Copy-Item (Join-Path $Root ".env.example") $EnvFile }
$Remoto = Read-Host "   Permitir ver el panel desde el celular u otras PCs del local? (s/N)"
if ($Remoto -match '^[sS]') {
    $Clave = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 10 | ForEach-Object { [char]$_ })
    $lineas = Get-Content $EnvFile | ForEach-Object { if ($_ -match '^NEX_PASSWORD=') { "NEX_PASSWORD=$Clave" } else { $_ } }
    $lineas | Set-Content $EnvFile -Encoding ASCII
    Ok "Acceso remoto habilitado. Usuario: nex   Contrasena: $Clave   (anotala)"
    if (Es-Administrador) {
        New-NetFirewallRule -DisplayName "Nex Vision" -Direction Inbound -Protocol TCP -LocalPort 8000 `
            -Action Allow -Profile Private -ErrorAction SilentlyContinue | Out-Null
        Ok "Regla del firewall creada (puerto 8000, red privada)"
    } else {
        Aviso "Para abrir el puerto 8000 en el firewall, ejecuta el instalador como administrador."
    }
} else {
    Ok "El panel solo se podra abrir desde esta PC"
}

# ---------------------------------------------------------------------
Titulo "6/7 Accesos directos"
Crear-Acceso $LnkDesktop "app\abrir_nex.pyw" "Abrir el panel de Nex Vision"
Ok "Escritorio: Nex Vision"
New-Item -ItemType Directory -Force -Path $StartMenu | Out-Null
Crear-Acceso (Join-Path $StartMenu "Nex Vision.lnk") "app\abrir_nex.pyw" "Abrir el panel de Nex Vision"
Crear-Acceso (Join-Path $StartMenu "Detener Nex Vision.lnk") "app\detener_nex.pyw" "Detener Nex Vision (mantenimiento)"
Ok "Menu Inicio: Nex Vision y Detener Nex Vision"
if ($SinArranqueAutomatico) {
    if (Test-Path $LnkStartup) { Remove-Item $LnkStartup -Force }
    Aviso "Sin arranque automatico: el conteo empieza cuando alguien abra Nex Vision"
} else {
    Crear-Acceso $LnkStartup "app\servidor.py" "Inicia el conteo de Nex Vision al encender la PC"
    Ok "Arranque automatico: el conteo empieza solo al iniciar sesion en Windows"
}

if ($NoSuspender) {
    powercfg /change standby-timeout-ac 0
    powercfg /change hibernate-timeout-ac 0
    Ok "La PC ya no se suspendera mientras este conectada a la corriente"
} else {
    Aviso "Si la PC se suspende, deja de contar. Usa -NoSuspender o ajusta 'Energia' en Windows."
}

# ---------------------------------------------------------------------
Titulo "7/7 Verificacion"
& $Py (Join-Path $Root "scripts\verificar_sistema.py")

Write-Host ""
Write-Host "=============================================================" -ForegroundColor Cyan
Write-Host "   Instalacion terminada." -ForegroundColor Cyan
Write-Host "   Abre Nex Vision con el icono del escritorio."
Write-Host "=============================================================" -ForegroundColor Cyan
$Abrir = Read-Host "Abrir Nex Vision ahora? (S/n)"
if ($Abrir -notmatch '^[nN]') {
    Start-Process -FilePath $Pyw -ArgumentList ('"' + (Join-Path $Root "app\abrir_nex.pyw") + '"') -WorkingDirectory $Root
}
