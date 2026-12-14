@rem Stop the local Qingye demo processes only.
@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0backend\stop_demo.ps1"
if errorlevel 1 pause
