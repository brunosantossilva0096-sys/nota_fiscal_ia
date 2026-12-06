@echo off
setlocal
set "BROWSER_EXE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%BROWSER_EXE%" set "BROWSER_EXE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if not exist "%BROWSER_EXE%" set "BROWSER_EXE=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%BROWSER_EXE%" set "BROWSER_EXE=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
if not exist "%BROWSER_EXE%" (
  echo Edge ou Chrome nao encontrado. Consulte o manual sobre a sessao local.
  pause
  exit /b 1
)
start "" "%BROWSER_EXE%" --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 --disable-background-timer-throttling --disable-backgrounding-occluded-windows --disable-renderer-backgrounding --user-data-dir="%LOCALAPPDATA%\AssistenteNFSe\Navegador" "https://www.nfse.gov.br/EmissorNacional"
