@ECHO OFF
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0service_mode\uninstall_service_mode.ps1" -AppDir "%~dp0."
exit /b %ERRORLEVEL%
