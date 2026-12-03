@echo off
cd /d "%~dp0"
start "" "%~dp0runtime\MontagerQuest.exe" "%~dp0main.py" %*
