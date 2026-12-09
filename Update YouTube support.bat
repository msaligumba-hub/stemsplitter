@echo off
cd /d "%~dp0"
title Stem Splitter - Update YouTube support
if not exist ".venv\Scripts\python.exe" (
  echo Please run setup.bat first.
  pause
  exit /b 1
)
echo.
echo  YouTube changes often. This updates the downloader to the latest version.
echo.
".venv\Scripts\python.exe" -m pip install --upgrade "yt-dlp[default]" yt-dlp-ejs deno
echo.
echo  Done. Restart Stem Splitter and try your link again.
echo.
pause
