@echo off
title Nex Vision - Modo diagnostico (consola)
cd /d "%~dp0"

rem Para el uso diario se usa el icono "Nex Vision" del escritorio.
rem Este archivo inicia el servidor CON consola visible, para ver errores.

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=C:\PROYECTOSIA\nex-venv\Scripts\python.exe"
if not exist "%PY%" (
  echo No se encontro el entorno de Python. Ejecuta primero instalar\Instalar_Nex.bat
  pause
  exit /b 1
)

"%PY%" app\servidor.py --status >nul 2>&1
if not errorlevel 1 (
  echo Nex Vision ya esta en funcionamiento en segundo plano.
  echo Para usar el modo diagnostico, primero usa "Detener Nex Vision".
  pause
  exit /b 0
)

echo ========================================================
echo   NEX VISION - MODO DIAGNOSTICO
echo ========================================================
echo Abre http://localhost:8000 en el navegador.
echo Para apagar el sistema cierra esta ventana o presiona Ctrl+C
echo ========================================================
"%PY%" -m uvicorn src.api.main:app --host 0.0.0.0 --port 8000
pause
