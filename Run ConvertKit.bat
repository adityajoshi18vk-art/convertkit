@echo off
setlocal
set "ROOT=%~dp0"
set "EXE=%ROOT%dist\ConvertKit\ConvertKit.exe"
set "VENV_PYW=%ROOT%.venv\Scripts\pythonw.exe"
set "VENV_PY=%ROOT%.venv\Scripts\python.exe"

if exist "%EXE%" (
    start "" "%EXE%" %*
    exit /b 0
)

if exist "%VENV_PYW%" (
    start "" "%VENV_PYW%" -m convertkit %*
    exit /b 0
)

if exist "%VENV_PY%" (
    start "" "%VENV_PY%" -m convertkit %*
    exit /b 0
)

echo ConvertKit executable and .venv were not found.
echo Run: python -m venv .venv ^&^& .\.venv\Scripts\pip.exe install -r requirements.txt
pause
exit /b 1
