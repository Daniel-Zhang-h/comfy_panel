@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   ComfyUI 配置台
echo   浏览器打开: http://127.0.0.1:8189
echo   请先确保 ComfyUI 运行在 127.0.0.1:8188
echo ============================================
python server.py
pause
