@echo off
cd /d "%~dp0Portable"
set QT_MEDIA_BACKEND=ffmpeg
start "" "%~dp0Portable\runtime\pythonw.exe" "%~dp0Portable\main.py" %*
