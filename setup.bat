@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Stem Splitter - Setup

rem  Modes:  (none) = manual setup   /auto = run by Setup.exe   /update = run by the in-app updater
set "MODE=%~1"

echo.
echo  ==============================================
echo     Stem Splitter - installing components
echo  ==============================================
echo.
if /i "%MODE%"=="/update" (
  echo  Installing the new libraries needed by this update...
) else (
  echo  First install downloads about 1-3.5 GB [AI engine; more with an NVIDIA card].
  echo  This can take 10-30 minutes. Please keep this window open.
)
echo.

rem ---- find Python 3.10 - 3.12 ----
set "PY="
if exist ".venv\Scripts\python.exe" goto :have_venv
for %%V in (3.12 3.11 3.10) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
  )
)
for %%D in (Python312 Python311 Python310) do (
  if not defined PY (
    if exist "%LOCALAPPDATA%\Programs\Python\%%D\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\%%D\python.exe""
  )
)
if not defined PY (
  python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,12) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo  [!] Python 3.12 was not found.
  echo.
  echo      1. Install Python 3.12 from the page that is opening now.
  echo         Tick "Add python.exe to PATH" during install.
  echo      2. Then run setup.bat again.
  echo.
  start "" "https://www.python.org/downloads/windows/"
  if not defined CI pause
  exit /b 1
)
echo  Using: %PY%
echo  Creating private Python environment...
%PY% -m venv .venv || goto :fail

:have_venv
set "VPY=%~dp0.venv\Scripts\python.exe"

echo.
echo  [1/3] Updating installer...
"%VPY%" -m pip install --upgrade pip --quiet || goto :fail

rem ---- NVIDIA card? Then the GPU engine, otherwise the much smaller CPU engine ----
set "TORCH_INDEX=https://download.pytorch.org/whl/cpu"
set "TORCH_KIND=CPU"
where nvidia-smi >nul 2>&1 && set "TORCH_INDEX=https://download.pytorch.org/whl/cu121" && set "TORCH_KIND=NVIDIA GPU"
if "%TORCH_KIND%"=="CPU" (
  powershell -NoProfile -Command "if ((Get-CimInstance Win32_VideoController).Name -match 'NVIDIA') { exit 0 } else { exit 1 }" >nul 2>&1 && set "TORCH_INDEX=https://download.pytorch.org/whl/cu121" && set "TORCH_KIND=NVIDIA GPU"
)
rem keep an engine that is already installed
"%VPY%" -c "import torch, sys; sys.exit(0 if torch.version.cuda else 1)" >nul 2>&1 && set "TORCH_INDEX=https://download.pytorch.org/whl/cu121" && set "TORCH_KIND=NVIDIA GPU"

echo.
echo  [2/3] Installing the AI engine for: %TORCH_KIND%
if "%TORCH_KIND%"=="CPU" echo        No NVIDIA graphics card found, so the smaller CPU version is used.
"%VPY%" -m pip install torch==2.5.1 torchaudio==2.5.1 torchvision==0.20.1 --index-url %TORCH_INDEX% || goto :fail

echo.
echo  [3/3] Installing AI models code, YouTube support, video and audio libraries...
"%VPY%" -m pip install -r requirements.txt -c constraints.txt || goto :fail
rem Basic Pitch (notes for tabs) without TensorFlow: its ONNX model runs on onnxruntime
"%VPY%" -m pip install --no-deps basic-pitch==0.4.0 || goto :fail

echo.
"%VPY%" -c "import torch; print('  GPU found: ' + torch.cuda.get_device_name(0) + '  (CUDA ' + str(torch.version.cuda) + ')' if torch.cuda.is_available() else '  [!] No NVIDIA GPU detected - it will still work, just slower. Updating your NVIDIA driver usually fixes this.')"

if /i "%MODE%"=="/update" (
  echo.
  echo  Update complete. Starting Stem Splitter...
  start "" "%~dp0.venv\Scripts\pythonw.exe" app.py
  timeout /t 3 >nul
  exit /b 0
)
if /i "%MODE%"=="/auto" (
  echo.
  echo  Done. You can close this window if it stays open.
  exit /b 0
)

echo.
echo  Creating desktop shortcut...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Stem Splitter.lnk')); $s.TargetPath=(Join-Path (Get-Location) '.venv\Scripts\pythonw.exe'); $s.Arguments='app.py'; $s.WorkingDirectory=(Get-Location).Path; $s.IconLocation=(Join-Path (Get-Location) 'icon.ico'); $s.Save()" >nul 2>&1

echo.
echo  ==============================================
echo     Setup complete!
echo     Open "Stem Splitter" from your desktop,
echo     or double-click "Stem Splitter.bat" here.
echo  ==============================================
echo.
pause
exit /b 0

:fail
echo.
echo  [!] Setup stopped because of an error (see the messages above).
echo      Check your internet connection and run setup.bat again.
echo.
if not defined CI pause
exit /b 1
