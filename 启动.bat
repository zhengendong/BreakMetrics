@echo off
rem BreakMetrics one-click launcher (Windows)
rem Double-click this file: checks Python/Node/model, installs deps, builds frontend, starts server, opens browser.
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title BreakMetrics

echo ============================================
echo  BreakMetrics - local workbench launcher
echo ============================================
echo.

rem --- 1. Python 3.12 ---
set "PYCMD="
py -3.12 --version >nul 2>nul && set "PYCMD=py -3.12"
if not defined PYCMD (
  python --version >nul 2>nul && set "PYCMD=python"
)
if not defined PYCMD (
  echo [ERROR] Python not found. Install Python 3.12 from:
  echo         https://www.python.org/downloads/release/python-3120/
  echo         Tick "Add python.exe to PATH" during install, then run this file again.
  pause
  exit /b 1
)
for /f "tokens=2" %%v in ('%PYCMD% --version 2^>^&1') do set "PYVER=%%v"
echo [OK] Python %PYVER% ^(%PYCMD%^)
echo %PYVER% | findstr /b "3.12" >nul
if errorlevel 1 (
  echo [WARN] Python 3.12 is recommended; %PYVER% may fail to install mediapipe==1.5.0.
  echo        Download: https://www.python.org/downloads/release/python-3120/
)

rem --- 2. Node.js ---
node --version >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Node.js not found. Install Node.js 22 LTS from:
  echo         https://nodejs.org/
  echo         Then run this file again.
  pause
  exit /b 1
)
for /f %%v in ('node --version') do set "NODEVER=%%v"
echo [OK] Node.js %NODEVER%

rem --- 3. MediaPipe model (not shipped with repo) ---
if not exist "models\pose_landmarker_heavy.task" (
  echo.
  echo [MISSING] models\pose_landmarker_heavy.task not found.
  echo           The model is not shipped with this repo. Official download:
  echo           https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/1/pose_landmarker_heavy.task
  echo           Save it as: %CD%\models\pose_landmarker_heavy.task
  set /p "DL=Download it now automatically? [y/N] "
  if /i "!DL!"=="y" (
    if not exist "models" mkdir "models"
    echo Downloading model...
    curl.exe -L -o "models\pose_landmarker_heavy.task" "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/1/pose_landmarker_heavy.task"
    if errorlevel 1 (
      echo [ERROR] Model download failed. Download manually from the link above.
      pause
      exit /b 1
    )
  ) else (
    echo Please download the model manually, then run this file again.
    pause
    exit /b 1
  )
)
echo [OK] Model models\pose_landmarker_heavy.task

rem --- 4. Python venv + deps ---
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo Creating .venv ...
  %PYCMD% -m venv .venv
  if errorlevel 1 goto :fail
)
echo Installing Python dependencies ^(requirements.txt^) ...
".venv\Scripts\python.exe" -m pip install --upgrade pip -q
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail

rem --- 5. Frontend deps + build ---
if not exist "frontend\node_modules" (
  echo.
  echo Installing frontend dependencies ^(npm ci^) ...
  call npm --prefix frontend ci
  if errorlevel 1 goto :fail
) else (
  echo [OK] frontend\node_modules exists, skipping npm ci
)
echo Building frontend ...
call npm --prefix frontend run build
if errorlevel 1 goto :fail

rem --- 6. Start server + open browser ---
echo.
echo Starting BreakMetrics at http://127.0.0.1:8765/
echo Keep this window open. Press Ctrl+C to stop.
start "" /min cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:8765/"
call npm run dev
if errorlevel 1 goto :fail
pause
exit /b 0

:fail
echo.
echo [ERROR] A step failed. Read the message above, fix it, then run this file again.
pause
exit /b 1
