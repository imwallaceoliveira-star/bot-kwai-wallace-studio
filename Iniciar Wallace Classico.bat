@echo off
cd /d "%~dp0"
python -X utf8 wallace_app.py
if errorlevel 1 pause
