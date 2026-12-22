@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto missing
if exist ".venv\Scripts\python.exe" goto venv
where py >nul 2>nul
if not errorlevel 1 goto launcher
where python >nul 2>nul
if not errorlevel 1 goto python
goto missing

:venv
".venv\Scripts\python.exe" "sepa_qr.py" %*
goto finished

:launcher
py -3 "sepa_qr.py" %*
goto finished

:python
python "sepa_qr.py" %*
goto finished

:finished
set "SEPA_QR_STATUS=%ERRORLEVEL%"
if "%SEPA_QR_STATUS%"=="0" exit /b 0
echo.
echo Sepa-QR-Desk could not start. See the error above and README.md.
pause
exit /b %SEPA_QR_STATUS%

:missing
echo Python 3 or the application folder was not found. See README.md.
pause
exit /b 1
