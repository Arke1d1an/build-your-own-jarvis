@echo off
rem Installs from this USB stick into Windows (WSL2). Asks for administrator rights once.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -NoExit -File ""%~dp0install-windows.ps1""'"
