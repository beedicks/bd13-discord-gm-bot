@echo off
REM Starts BD-13. Double-click this file before each session.
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY="%LocalAppData%\Programs\Python\Python312\python.exe""
if not defined PY set "PY=python"
if not defined BD13_TOKEN (
  set /p BD13_TOKEN=Paste BD-13's bot token and press Enter: 
)
%PY% bot.py
pause
