@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Primeiro execute instalar.bat.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" simular_teste.py %*
pause
