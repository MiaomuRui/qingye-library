@rem Open the independent Qingye course demo.
@echo off
chcp 65001 >nul
"%~dp0backend\.venv\Scripts\python.exe" -X utf8 "%~dp0backend\launch_demo.py"
if errorlevel 1 pause
