@echo off
setlocal
cd /d "%~dp0"

set "VENV=%~dp0.venv-build"
set "PY=%VENV%\Scripts\python.exe"
set "PIP=%VENV%\Scripts\pip.exe"

if not exist "%PY%" (
  echo Creating build venv...
  py -3 -m venv "%VENV%" || python -m venv "%VENV%"
)

echo Installing dependencies...
"%PY%" -m pip install -U pip
"%PIP%" install -r requirements.txt pyinstaller

echo Building single-file QuestMontager.exe...
"%PY%" -m PyInstaller --noconfirm --clean QuestMontager.spec

echo.
echo Done: dist\QuestMontager.exe
echo Double-click that one file to launch.
exit /b %ERRORLEVEL%
