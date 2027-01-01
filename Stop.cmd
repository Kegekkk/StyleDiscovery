@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -B server.py --stop
) else (
  python -B server.py --stop
)
if errorlevel 1 pause
