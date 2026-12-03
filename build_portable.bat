@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "ROOT=%cd%"
set "SRC_RUNTIME=C:\Users\djkif\Desktop\quest_builder\build\windows\QuestBuilder\runtime"
set "PORTABLE=%ROOT%\Portable"
set "PY=%PORTABLE%\runtime\python.exe"

if not exist "%SRC_RUNTIME%\python.exe" (
  echo Missing QuestBuilder runtime: %SRC_RUNTIME%
  exit /b 1
)

echo Preparing Portable...
if exist "%PORTABLE%" rmdir /s /q "%PORTABLE%"
mkdir "%PORTABLE%" >nul

echo Copying runtime...
xcopy /e /i /q /y "%SRC_RUNTIME%" "%PORTABLE%\runtime\" >nul
if errorlevel 1 (
  echo Failed to copy runtime
  exit /b 1
)

echo Ensuring imageio-ffmpeg (keep runtime PySide6 as-is)...
"%PY%" -m pip install "imageio-ffmpeg>=0.5" --no-warn-script-location
if errorlevel 1 (
  echo Failed to install imageio-ffmpeg
  exit /b 1
)
"%PY%" -c "from PySide6.QtWidgets import QApplication; print('PySide6 OK')"
if errorlevel 1 (
  echo PySide6 import failed in Portable runtime
  exit /b 1
)

echo Copying Montager Quest sources...
xcopy /e /i /q /y "%ROOT%\montager" "%PORTABLE%\montager\" >nul
xcopy /e /i /q /y "%ROOT%\assets" "%PORTABLE%\assets\" >nul
copy /y "%ROOT%\main.py" "%PORTABLE%\main.py" >nul
if exist "%ROOT%\main.pyw" copy /y "%ROOT%\main.pyw" "%PORTABLE%\main.pyw" >nul
copy /y "%ROOT%\portable_launcher.bat" "%PORTABLE%\MontagerQuest.bat" >nul
copy /y "%ROOT%\portable_launcher_console.bat" "%PORTABLE%\MontagerQuest-console.bat" >nul
copy /y "%ROOT%\portable_launcher.bat" "%PORTABLE%\QuestMontager.bat" >nul

echo Cleaning caches...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath '%PORTABLE%' -Recurse -Force -Filter '__pycache__' -Directory -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force; Get-ChildItem -LiteralPath '%PORTABLE%' -Recurse -Force -Filter '._*' -File -ErrorAction SilentlyContinue | Remove-Item -Force"

echo.
echo Done: %PORTABLE%
echo Run:  %PORTABLE%\MontagerQuest.bat
endlocal
