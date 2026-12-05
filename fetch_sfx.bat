@echo off
REM Builds BD-13's sound-effect library (free CC0 sounds from kenney.nl) into campaign\audio\sfx.
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY="%LocalAppData%\Programs\Python\Python312\python.exe""
if not defined PY set "PY=python"
%PY% fetch_sfx.py
if errorlevel 9009 echo Python was not found. Run install_bd13.bat first.
pause
