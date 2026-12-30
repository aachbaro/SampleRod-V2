@echo off
setlocal
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
  echo Environnement SampleRod absent. Lancez une fois le lanceur normal.
  pause
  exit /b 1
)
"venv\Scripts\python.exe" "tools\ui_lab\lab.py" %*
if errorlevel 1 pause
