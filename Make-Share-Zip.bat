@echo off
setlocal EnableExtensions
chcp 65001 >nul
title TWISTCLIP PRO - Make Share Zip
pushd "%~dp0"

if not exist "%~dp0scripts\make-share-zip.ps1" (
  echo.
  echo Could not find scripts\make-share-zip.ps1 next to this file.
  echo Keep the whole TwistClip folder together, then try again.
  echo.
  pause
  popd
  exit /b 1
)

where powershell.exe >nul 2>nul
if errorlevel 1 (
  echo.
  echo Windows PowerShell was not found on this PC.
  echo.
  pause
  popd
  exit /b 1
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\make-share-zip.ps1" %*
set "RC=%ERRORLEVEL%"
popd
echo.
echo    Press any key to close this window.
pause >nul
exit /b %RC%
