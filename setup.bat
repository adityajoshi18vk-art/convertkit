@echo off
setlocal
set "ROOT=%~dp0"
cd /d "%ROOT%"

echo ==> Checking Python...
python --version
if errorlevel 1 (
    echo Error: Python 3.11+ is required and must be on PATH.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo ==> Creating virtual environment in .venv...
    python -m venv .venv
    if errorlevel 1 (
        echo Error: Failed to create .venv.
        pause
        exit /b 1
    )
)

echo ==> Upgrading pip and installing dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
    echo Error: Failed to install dependencies.
    pause
    exit /b 1
)

echo ==> Running unit tests...
".venv\Scripts\pytest.exe" -q
if errorlevel 1 (
    echo Warning: Some tests failed.
    pause
    exit /b 1
)

echo.
echo Setup complete! Double-click "Run ConvertKit.bat" to launch the app.
pause
