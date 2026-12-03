@echo off
cd /d "%~dp0Portable"
start "" "%~dp0Portable\runtime\pythonw.exe" "%~dp0Portable\main.py" %*
