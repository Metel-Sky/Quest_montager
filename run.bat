@echo off
setlocal
cd /d "%~dp0"
set "ROOT=%~dp0"
set "QB_PYW=C:\Users\djkif\Desktop\quest_builder\build\windows\QuestBuilder\runtime\pythonw.exe"
set "QB_PY=C:\Users\djkif\Desktop\quest_builder\build\windows\QuestBuilder\runtime\python.exe"

if exist "%QB_PYW%" (
  start "" "%QB_PYW%" "%ROOT%main.py" %*
  exit /b 0
)
if exist "%QB_PY%" (
  start "" "%QB_PY%" "%ROOT%main.py" %*
  exit /b 0
)
where pyw >nul 2>&1 && (
  start "" pyw -3 "%ROOT%main.py" %*
  exit /b 0
)
where pythonw >nul 2>&1 && (
  start "" pythonw "%ROOT%main.py" %*
  exit /b 0
)
start "" python "%ROOT%main.py" %*
exit /b 0
