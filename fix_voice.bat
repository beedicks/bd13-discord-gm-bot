@echo off
REM Switches the voice-encryption library (davey) to version 0.1.4.
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY set "PY=python"
%PY% -m pip install "davey==0.1.4"
echo.
echo Done. Close BD-13 and start it again with start_bd13.bat.
pause
