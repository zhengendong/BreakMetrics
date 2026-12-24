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

rem --- 3. MediaPipe model (not shipped with repo; auto-download + SHA256 verify) ---
set "MODEL=models\pose_landmarker_heavy.task"
set "MODEL_URL=https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/1/pose_landmarker_heavy.task"
set "MODEL_SHA256=64437af838a65d18e5ba7a0d39b465540069bc8aae8308de3e318aad31fcbc7b"
if not exist "%MODEL%" goto :model_missing
call :verify_model "%MODEL%"
if not errorlevel 1 goto :model_ok
echo.
echo [WARN] Existing model file does not match the expected SHA256.
echo        Expected: %MODEL_SHA256%
echo        Actual:   !ACTUAL_SHA256!
echo        Reference parameters were calibrated on one unified model weight;
echo        a different weight may shift measurements, so this is not ignored.
set "REDL="
set /p "REDL=Re-download the official model now? [y/N] "
if /i "!REDL!"=="y" goto :model_download
echo Stopping. Replace %MODEL% with the official model, or re-run and choose y.
pause
exit /b 1
:model_missing
echo.
echo [INFO] Model not found. Downloading it automatically from the official source...
:model_download
call :download_model
if errorlevel 1 goto :model_fail
:model_ok
echo [OK] Model %MODEL% ^(SHA256 verified^)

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

rem --- 6. Private segmentation template (not shipped with repo) ---
set "TEMPLATE=runtime\templates\v0.2.1\manifest.json"
if exist "%TEMPLATE%" (
  echo [OK] Segmentation template %TEMPLATE%
) else (
  echo.
  echo [WARN] Segmentation template not found: %TEMPLATE%
  echo        Auto phase segmentation will show "not configured"; the
  echo        workbench still starts for manual review.
  echo        To enable it, unzip the private template package so that
  echo        manifest.json sits at: %CD%\%TEMPLATE%
  echo        Do not commit anything under runtime\ to the public repo.
)

rem --- 7. Start server + open browser ---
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

:model_fail
pause
exit /b 1

rem --- subroutine: download model to temp file, verify hash, then move into place ---
:download_model
if not exist "models" mkdir "models"
echo Downloading model ^(about 30 MB^) from:
echo   %MODEL_URL%
curl.exe -fL --retry 2 -o "%MODEL%.download" "%MODEL_URL%"
if errorlevel 1 (
  echo [ERROR] Model download failed.
  echo         Download manually from the link above and save it as:
  echo         %CD%\%MODEL%
  if exist "%MODEL%.download" del /q "%MODEL%.download"
  exit /b 1
)
call :verify_model "%MODEL%.download"
if errorlevel 1 (
  echo [ERROR] Downloaded model failed SHA256 verification. Deleting it.
  echo         Expected: %MODEL_SHA256%
  echo         Actual:   !ACTUAL_SHA256!
  echo         Download manually from:
  echo         %MODEL_URL%
  echo         and save it as: %CD%\%MODEL%
  del /q "%MODEL%.download"
  exit /b 1
)
move /y "%MODEL%.download" "%MODEL%" >nul
if errorlevel 1 (
  echo [ERROR] Could not move downloaded model into place: %MODEL%
  exit /b 1
)
echo [OK] Model downloaded and SHA256 verified.
exit /b 0

rem --- subroutine: %1 = file to check; sets ACTUAL_SHA256; exit 0 if hash matches ---
:verify_model
set "ACTUAL_SHA256="
for /f "skip=1 tokens=*" %%h in ('certutil -hashfile "%~1" SHA256 2^>nul') do (
  if not defined ACTUAL_SHA256 set "ACTUAL_SHA256=%%h"
)
if not defined ACTUAL_SHA256 (
  set "ACTUAL_SHA256=unknown - certutil failed"
  exit /b 1
)
rem Older certutil versions print the hash with spaces between bytes; strip them.
set "ACTUAL_SHA256=%ACTUAL_SHA256: =%"
if /i "%ACTUAL_SHA256%"=="%MODEL_SHA256%" exit /b 0
exit /b 1
