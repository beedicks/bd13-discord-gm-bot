@echo off
REM BD-13 setup wizard: Discord bot, channels, game system, NPCs, voices, scenes.
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY="%LocalAppData%\Programs\Python\Python312\python.exe""
if not defined PY set "PY=python"
%PY% setup.py
pause
