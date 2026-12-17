# =====================================================================
#  NEX VISION - ARMAR EL INSTALADOR PARA LA PC DEL LOCAL
#  Se ejecuta en la PC de desarrollo. Deja un solo archivo
#  NexVision_Setup_<version>.exe que instala todo SIN el codigo fuente,
#  sin Python y sin internet en la PC del local.
#
#  Que hace:
#   1. Revisa que esten el modelo, el panel compilado y las herramientas.
#   2. Compila src\ con Nuitka a un solo archivo src.*.pyd (codigo de maquina:
#      en el paquete no va ningun .py de src\).
#   3. Arma un Python propio (copia del Python 3.11 de esta PC, sin librerias
#      extra ni pip) con las librerias de requirements.txt. Se reutiliza mientras
#      requirements.txt no cambie.
#   4. Junta todo en una carpeta limpia: Python, src.pyd, app\, panel
#      compilado, configuracion de ejemplo, zonas y modelo. NO van: output\
#      (registros, fotos), config\cameras.json, .env de desarrollo, videos,
#      tests, herramientas de medicion ni entrenamiento.
#   5. Prueba esa carpeta (importa el servidor compilado y responde /api/status).
#   6. Compila el instalador con Inno Setup (empaquetar\nexvision.iss).
#
#  Uso (desde la carpeta del proyecto):
#   powershell -ExecutionPolicy Bypass -File empaquetar\construir.ps1 -Version 1.0.0
#
#  Requisitos en esta PC (una vez): Python 3.11, Inno Setup 6. Nuitka y su
#  compilador (MinGW64) se instalan solos en la carpeta de trabajo.
# =====================================================================
param(
    [string]$Version = "1.0.0",
    [string]$Trabajo = "D:\NexVision_construccion",
    [string]$Salida = "D:\VISIONCOMPUTADORA ATLAS",
    [string]$Modelo = "models\custom\jarras_nex_v6.pt",
    [switch]$SinInstalador
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Titulo([string]$t) { Write-Host ""; Write-Host "== $t ==" -ForegroundColor Cyan }
function Ok([string]$t) { Write-Host "   [OK] $t" -ForegroundColor Green }
function Falla([string]$t) { Write-Host "   [ERROR] $t" -ForegroundColor Red; exit 1 }

if ($Trabajo -match ' ') { Falla "La carpeta de trabajo no puede tener espacios (el compilador falla): $Trabajo" }

# ---------------------------------------------------------------------
Titulo "1/6 Revisiones"
$PyBaseDir = (Get-Content (Join-Path $Root ".venv\pyvenv.cfg") | Where-Object { $_ -match '^home\s*=' }) -replace '^home\s*=\s*', ''
$PyBase = Join-Path $PyBaseDir "python.exe"
if (-not (Test-Path $PyBase)) { Falla "No se encontro el Python base de .venv ($PyBase)" }
$PyVer = & $PyBase -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($PyVer -ne "3.11") { Falla "Se espera Python 3.11 (encontrado $PyVer)" }
Ok "Python base: $PyBaseDir"
if (-not (Test-Path (Join-Path $Root $Modelo))) { Falla "Falta el modelo $Modelo" }
Ok "Modelo: $Modelo"
if (-not (Test-Path (Join-Path $Root "dashboard\dist\index.html"))) { Falla "Falta el panel compilado (npm run build en dashboard)" }
Ok "Panel compilado"
$Iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc -and -not $SinInstalador) { Falla "Falta Inno Setup 6 (winget install JRSoftware.InnoSetup)" }
New-Item -ItemType Directory -Force -Path $Trabajo, $Salida | Out-Null
$Cambios = git status --porcelain -- src app dashboard config scripts requirements.txt
if ($Cambios) { Write-Host "   [AVISO] Hay cambios sin commit en el codigo que se empaqueta:" -ForegroundColor Yellow; $Cambios | ForEach-Object { Write-Host "           $_" } }
$Commit = (git rev-parse --short HEAD)
Ok "Version $Version (commit $Commit)"

# ---------------------------------------------------------------------
Titulo "2/6 Compilar src\ con Nuitka"
$VenvNuitka = Join-Path $Trabajo "venv_nuitka"
$PyNuitka = Join-Path $VenvNuitka "Scripts\python.exe"
if (-not (Test-Path $PyNuitka)) {
    & $PyBase -m venv $VenvNuitka
    & $PyNuitka -m pip install --disable-pip-version-check -q nuitka ordered-set zstandard
    if ($LASTEXITCODE -ne 0) { Falla "No se pudo instalar Nuitka" }
}
# La cache de Nuitka (compilador MinGW64) va a la carpeta de trabajo: en la carpeta virtualizada de
# algunas apps de Windows el compilador no ve sus propios archivos de cabecera.
$env:NUITKA_CACHE_DIR = Join-Path $Trabajo "nuitka_cache"
$NuitkaOut = Join-Path $Trabajo "nuitka"
if (Test-Path $NuitkaOut) { Remove-Item $NuitkaOut -Recurse -Force }
$ErrorActionPreference = "Continue"
& $PyNuitka -m nuitka --module src --include-package=src "--output-dir=$NuitkaOut" --remove-output `
    --assume-yes-for-downloads --mingw64 --quiet
$ErrorActionPreference = "Stop"
$Pyd = Get-ChildItem $NuitkaOut -Filter "src*.pyd" | Select-Object -First 1
if (-not $Pyd) { Falla "Nuitka no genero src*.pyd" }
Ok "Codigo compilado: $($Pyd.Name) ($([math]::Round($Pyd.Length / 1MB, 1)) MB)"

# ---------------------------------------------------------------------
Titulo "3/6 Python propio con las librerias"
$Runtime = Join-Path $Trabajo "runtime\python"
$Req = Join-Path $Trabajo "requirements_runtime.txt"
$ReqTexto = (Get-Content (Join-Path $Root "requirements.txt") | Where-Object { $_ -notmatch '^\s*pytest' }) -join "`r`n"
$Marca = Join-Path $Trabajo "runtime\requirements.txt"
if ((Test-Path $Marca) -and ((Get-Content $Marca -Raw).Trim() -eq $ReqTexto.Trim()) -and (Test-Path "$Runtime\python.exe")) {
    Ok "Se reutiliza el Python ya armado (requirements.txt sin cambios)"
} else {
    if (Test-Path (Join-Path $Trabajo "runtime")) { Remove-Item (Join-Path $Trabajo "runtime") -Recurse -Force }
    robocopy $PyBaseDir $Runtime /E /NFL /NDL /NJH /NJS /NP `
        /XD "$PyBaseDir\Lib\site-packages" "$PyBaseDir\Lib\test" "$PyBaseDir\Lib\idlelib" "$PyBaseDir\Lib\turtledemo" `
            "$PyBaseDir\Doc" "$PyBaseDir\Tools" "$PyBaseDir\include" "$PyBaseDir\libs" "$PyBaseDir\Scripts" "$PyBaseDir\share" __pycache__ `
        /XF NEWS.txt | Out-Null
    New-Item -ItemType Directory -Force -Path "$Runtime\Lib\site-packages" | Out-Null
    # python311._pth: sys.path queda EXACTAMENTE en estas carpetas. Sin "import site" a proposito:
    # con site, Python agrega las librerias personales del usuario de Windows (AppData\Roaming\Python),
    # que en la PC del local podrian romper el programa (y en esta PC esconden librerias que falten).
    # ".." es la carpeta del programa: asi "import src" encuentra src.pyd.
    "python311.zip`r`nDLLs`r`nLib`r`nLib\site-packages`r`n..`r`n" | Set-Content "$Runtime\python311._pth" -Encoding ASCII -NoNewline
    $ReqTexto | Set-Content $Req -Encoding ASCII
    $ErrorActionPreference = "Continue"
    # Las librerias se instalan desde afuera (pip del entorno de Nuitka, mismo Python 3.11): ensurepip
    # dentro del Python con ._pth se quedaba colgado.
    # Mismas versiones que el .venv donde pasan los tests (si no, pip elige las ultimas de cada dependencia)
    $Restricciones = Join-Path $Trabajo "versiones_venv.txt"
    & (Join-Path $Root ".venv\Scripts\python.exe") -m pip freeze --disable-pip-version-check | Set-Content $Restricciones -Encoding ASCII
    & $PyNuitka -m pip install --disable-pip-version-check --no-warn-script-location --progress-bar off `
        --target "$Runtime\Lib\site-packages" -r $Req -c $Restricciones
    $PipCode = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($PipCode -ne 0) { Falla "No se pudieron instalar las librerias" }
    $ReqTexto | Set-Content $Marca -Encoding ASCII
    Ok "Python armado"
}

# Quitar lo que no hace falta para USAR el modelo: cabeceras C++ y bibliotecas de enlace de torch
# (~9.500 de ~20.000 archivos) y pruebas internas de algunas librerias. Con el antivirus de Windows cada
# archivo hace mas lenta la instalacion en la PC del local. La prueba del paso 5 detecta con el modelo.
$SitePkgs = "$Runtime\Lib\site-packages"
foreach ($d in @("torch\include", "torch\share", "numpy\_core\tests", "numpy\tests", "sympy\testing\tests",
                 "networkx\algorithms\tests", "matplotlib\tests", "polars\testing\tests")) {
    if (Test-Path "$SitePkgs\$d") { Remove-Item "$SitePkgs\$d" -Recurse -Force }
}
Get-ChildItem "$SitePkgs\torch\lib" -Filter "*.lib" -ErrorAction SilentlyContinue | Remove-Item -Force
Ok ("Librerias: {0:N0} archivos" -f (Get-ChildItem $SitePkgs -Recurse -File | Measure-Object).Count)

# ---------------------------------------------------------------------
Titulo "4/6 Carpeta del programa"
$Stage = Join-Path $Trabajo "NexVision"
if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null
robocopy $Runtime "$Stage\python" /E /NFL /NDL /NJH /NJS /NP /XD __pycache__ | Out-Null
Remove-Item "$Stage\python\Scripts" -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item $Pyd.FullName $Stage

New-Item -ItemType Directory -Force -Path "$Stage\app", "$Stage\scripts", "$Stage\config", "$Stage\models\custom", "$Stage\dashboard" | Out-Null
foreach ($f in @("servidor.py", "abrir_nex.pyw", "detener_nex.pyw", "empezar_de_cero.pyw", "acceso_remoto.pyw", "nex_vision.ico", "nex_vision.png")) {
    Copy-Item (Join-Path $Root "app\$f") "$Stage\app\"
}
foreach ($f in @("verificar_sistema.py", "draw_zones.py")) { Copy-Item (Join-Path $Root "scripts\$f") "$Stage\scripts\" }
Copy-Item (Join-Path $Root "requirements.txt") $Stage
Copy-Item (Join-Path $Root "config\cameras.example.json"), (Join-Path $Root "config\class_mapping.json") "$Stage\config\"
Copy-Item (Join-Path $Root "config\trackers") "$Stage\config\trackers" -Recurse
Copy-Item (Join-Path $Root "config\zones") "$Stage\config\zones" -Recurse
Copy-Item (Join-Path $Root $Modelo) "$Stage\models\custom\"
robocopy (Join-Path $Root "dashboard\dist") "$Stage\dashboard\dist" /E /NFL /NDL /NJH /NJS /NP | Out-Null

# .env de la instalacion del local: sin pruebas con video y sin conexiones de Ultralytics a internet
$EnvTexto = @(
    "# Ajustes de Nex Vision en esta PC (los crea el instalador; una actualizacion no los cambia).",
    "# Acceso desde el celular u otras PCs: usuario NEX_USER y contrasena NEX_PASSWORD (vacia = bloqueado).",
    "NEX_USER=nex",
    "NEX_PASSWORD=",
    "# Puerto del panel (cambiar solo si el 8000 esta ocupado por otro programa)",
    "NEX_PORT=8000",
    "# Version del local: sin subir, contar ni reproducir videos grabados",
    "NEX_PRUEBAS_CON_VIDEO=0",
    "YOLO_OFFLINE=1"
) -join "`r`n"
($EnvTexto + "`r`n") | Set-Content "$Stage\.env" -Encoding ASCII -NoNewline

# Accesos de mantenimiento (para quien instala)
$Bat = @{
    "Verificar el sistema.bat" = "@echo off`r`nrem Revisa la instalacion, mide la velocidad de esta PC y prueba las camaras RTSP.`r`ncd /d `"%~dp0`"`r`npython\python.exe scripts\verificar_sistema.py --probar-camaras %*`r`npause`r`n";
    "Dibujar zonas.bat" = "@echo off`r`nrem Redibuja las zonas de una camara sobre su imagen en vivo (usa el enlace RTSP guardado).`r`ncd /d `"%~dp0`"`r`nset /p CAM=Camara (cocina_1, cocina_2 o almacen): `r`npython\python.exe scripts\draw_zones.py --camara %CAM% --frame 0`r`npause`r`n"
}
foreach ($k in $Bat.Keys) { $Bat[$k] | Set-Content (Join-Path $Stage $k) -Encoding ASCII -NoNewline }
"Nex Vision $Version (commit $Commit, $(Get-Date -Format 'yyyy-MM-dd HH:mm'))" | Set-Content "$Stage\VERSION.txt" -Encoding ASCII

# Ningun .py de src\ debe ir en el paquete
if (Get-ChildItem $Stage -Recurse -Filter "*.py" | Where-Object { $_.FullName -match '\\src\\' -and $_.FullName -notmatch '\\python\\' }) { Falla "Se colo codigo fuente de src\ en el paquete" }
if (Test-Path "$Stage\src") { Falla "Se colo la carpeta src\ en el paquete" }
$Tam = (Get-ChildItem $Stage -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Ok ("Carpeta lista: {0} ({1:N0} MB)" -f $Stage, $Tam)

# ---------------------------------------------------------------------
Titulo "5/6 Prueba de la carpeta"
$ErrorActionPreference = "Continue"
$Prueba = & "$Stage\python\python.exe" -c @"
import os, sys
os.chdir(r'$Stage')
sys.path.insert(0, r'$Stage\app')
import inspect, src, src.config.cameras as c, src.events.event_engine as motor
assert not os.path.exists(os.path.join(r'$Stage', 'src')), 'hay una carpeta src con codigo'
assert str(c.PROJECT_ROOT) == r'$Stage', c.PROJECT_ROOT
try:
    inspect.getsource(motor)
    raise SystemExit('el motor de eventos tiene codigo fuente legible')
except OSError:
    pass
from fastapi.testclient import TestClient
os.environ['NEX_DB_URL'] = 'sqlite:///' + r'$Trabajo\prueba_paquete.db'.replace('\\', '/')
from src.api.main import app
r = TestClient(app, client=('127.0.0.1', 5000)).get('/api/status')
assert r.status_code == 200 and r.json()['pruebas_con_video'] is False, r.text
# El modelo carga y detecta (torch completo aunque se quitaron sus cabeceras C++)
import numpy as np
from ultralytics import YOLO
modelo = YOLO(r'$Stage\$Modelo')
res = modelo.predict(np.zeros((360, 640, 3), dtype=np.uint8), imgsz=640, verbose=False)
assert len(res) == 1 and len(modelo.names) > 10, modelo.names
print('OK: codigo compilado, sin fuente legible; /api/status responde; el modelo detecta')
"@
$PruebaCode = $LASTEXITCODE
$ErrorActionPreference = "Stop"
Remove-Item "$Trabajo\prueba_paquete.db*" -ErrorAction SilentlyContinue
if ($PruebaCode -ne 0) { Falla "La carpeta armada no funciona: $Prueba" }
# La prueba no debe dejar nada en el paquete: ni configuracion ni registros (la base nace vacia en el local)
Remove-Item "$Stage\config\cameras.json", "$Stage\output" -Recurse -ErrorAction SilentlyContinue
Get-ChildItem $Stage -Recurse -Directory -Filter "__pycache__" | Where-Object { $_.FullName -notmatch '\\python\\' } | Remove-Item -Recurse -Force
Ok "$Prueba"

# ---------------------------------------------------------------------
if ($SinInstalador) { Write-Host ""; Write-Host "Listo (sin instalador): $Stage"; exit 0 }
Titulo "6/6 Instalador (Inno Setup, puede tardar 10-20 minutos)"
& $Iscc /Q "/DFuente=$Stage" "/DSalida=$Salida" "/DVersion=$Version" (Join-Path $Root "empaquetar\nexvision.iss")
if ($LASTEXITCODE -ne 0) { Falla "Inno Setup no pudo armar el instalador" }
$Exe = Join-Path $Salida "NexVision_Setup_$Version.exe"
Ok ("Instalador: {0} ({1:N0} MB)" -f $Exe, ((Get-Item $Exe).Length / 1MB))
