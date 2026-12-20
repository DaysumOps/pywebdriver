@ECHO OFF
set "OUT=%LOCALAPPDATA%\Pywebdriver"
if not exist "%OUT%" mkdir "%OUT%"
"%~dp0mkcert.exe" -install
if errorlevel 1 exit /b %ERRORLEVEL%
"%~dp0mkcert.exe" -cert-file "%OUT%\localhost+2.pem" -key-file "%OUT%\localhost+2-key.pem" localhost 127.0.0.1 ::1
exit /b %ERRORLEVEL%
