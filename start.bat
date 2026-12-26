@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   ComfyUI 配置台
echo   浏览器打开: http://127.0.0.1:8189
echo   请先确保 ComfyUI 运行在 127.0.0.1:8188
echo ============================================
rem 优先使用本机已安装的真实 Python，避免命中 WindowsApps 的商店占位程序
set "PY="
if exist "C:\soft\ComfyUI-aki-v3\python\python.exe" set "PY=C:\soft\ComfyUI-aki-v3\python\python.exe"
if not defined PY if exist "%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe" set "PY=%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not defined PY set "PY=python"

"%PY%" server.py
echo.
echo 服务已退出（退出码 %ERRORLEVEL%）
pause
