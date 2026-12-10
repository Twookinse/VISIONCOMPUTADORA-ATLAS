@echo off
rem Instalador de Nex Vision: doble clic para instalar en esta PC.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" %*
pause
