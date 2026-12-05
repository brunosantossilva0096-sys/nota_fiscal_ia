@echo off
cd /d "%~dp0"
python -m venv .venv
if errorlevel 1 goto erro
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto erro
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 goto erro
echo Instalacao concluida. Execute iniciar.bat.
pause
exit /b 0
:erro
echo A instalacao falhou. Verifique Python, conexao e a mensagem acima.
pause
exit /b 1
