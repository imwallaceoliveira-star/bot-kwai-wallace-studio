@echo off
cd /d "%~dp0"
python -c "import flask, requests, PIL, customtkinter, yt_dlp, curl_cffi" >nul 2>&1
if errorlevel 1 (
    echo Instale as dependencias: python -m pip install -r requirements-wallace.txt
    pause
    exit /b 1
)
start "" pythonw -X utf8 desktop.py
