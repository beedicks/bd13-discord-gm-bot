@echo off
REM Opens the BD-13 Voice Box. First run installs what it needs.
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY="%LocalAppData%\Programs\Python\Python312\python.exe""
if not defined PY set "PY=python"
%PY% -c "import pedalboard, PIL, sounddevice" >nul 2>nul
if errorlevel 1 (
  echo Installing the Voice Box audio library, one time only...
  %PY% -m pip install pedalboard pillow sounddevice
)
%PY% voicebox.py
if errorlevel 1 pause
