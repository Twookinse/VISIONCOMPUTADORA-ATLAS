@echo off
rem Quita los accesos directos y el arranque automatico de Nex Vision (no borra datos).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" -Desinstalar
pause
