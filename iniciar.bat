@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" "%~dp0assistente.py"
  exit /b 0
)
if exist ".venv\Scripts\python.exe" (
  start "" ".venv\Scripts\python.exe" "%~dp0assistente.py"
  exit /b 0
)
echo Ambiente nao encontrado. Execute instalar.bat primeiro.
pause
exit /b 1
