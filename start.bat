@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   ComfyUI Control Panel
echo   Open browser: http://127.0.0.1:8189
echo   Make sure ComfyUI runs on 127.0.0.1:8188
echo ============================================
rem Use a real local Python; avoid the WindowsApps Store stub
set "PY="
if exist "C:\soft\ComfyUI-aki-v3\python\python.exe" set "PY=C:\soft\ComfyUI-aki-v3\python\python.exe"
if not defined PY if exist "%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe" set "PY=%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not defined PY set "PY=python"

"%PY%" server.py
echo.
echo Server exited with code %ERRORLEVEL%
pause
