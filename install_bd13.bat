@echo off
REM BD-13 one-time installer: Python, FFmpeg and the Python packages.
cd /d "%~dp0"
echo.
echo === BD-13 installer ===
echo.

REM ---- Python ----
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && python --version >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo Installing Python 3.12 ...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  if exist "%LocalAppData%\Programs\Python\Python312\python.exe" (
    set "PY="%LocalAppData%\Programs\Python\Python312\python.exe""
  ) else (
    where py >nul 2>nul && set "PY=py -3"
  )
)
if not defined PY (
  echo.
  echo Could not find Python after installing. Restart the PC and run this again.
  pause
  exit /b 1
)
echo Using Python: %PY%
%PY% --version

REM ---- FFmpeg ----
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo.
  echo Installing FFmpeg ...
  winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
) else (
  echo FFmpeg already installed.
)

REM ---- Python packages ----
echo.
echo Installing Python packages ...
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Package install failed. Scroll up for the error.
  pause
  exit /b 1
)

echo.
echo === Done! ===
echo.
echo Starting the setup wizard (you can also run setup.bat any time later)...
%PY% setup.py
echo.
echo Next time, double-click start_bd13.bat to run BD-13.
pause
