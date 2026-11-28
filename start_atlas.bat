@echo off
REM NextGen ATLAS AI - Windows Launcher
REM Automatically sets up virtual environment, installs dependencies, initializes database, and starts the server

setlocal enabledelayedexpansion

set "PROJECT_DIR=%~dp0"
set "VENV_DIR=%PROJECT_DIR%.venv"
set "PYTHON_CMD=python"
set "PIP_CMD=pip"

echo ╔══════════════════════════════════════════════════════════════╗
echo ║          NextGen ATLAS AI - Mission Control Launcher          ║
echo ╚══════════════════════════════════════════════════════════════╝
echo.

REM Check Python version
echo Checking Python version...
%PYTHON_CMD% --version >nul 2>&1
if errorlevel 1 (
    echo Error: Python not found. Please install Python 3.11 or higher.
    echo Download from: https://www.python.org/downloads/
    pause
    exit /b 1
)

for /f "tokens=2 delims=. " %%a in ('%PYTHON_CMD% --version 2^>^&1') do set PYTHON_VER=%%a
for /f "tokens=3 delims=. " %%a in ('%PYTHON_CMD% --version 2^>^&1') do set PYTHON_MINOR=%%a

echo Found Python version %PYTHON_VER%.%PYTHON_MINOR%

REM Check Python version >= 3.11
if %PYTHON_VER% LSS 3 (
    echo Error: Python 3.11+ required.
    pause
    exit /b 1
)
if %PYTHON_VER% EQU 3 if %PYTHON_MINOR% LSS 11 (
    echo Error: Python 3.11+ required. Found %PYTHON_VER%.%PYTHON_MINOR%
    pause
    exit /b 1
)

REM Create virtual environment if it doesn't exist
if not exist "%VENV_DIR%" (
    echo Creating virtual environment...
    %PYTHON_CMD% -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo Error: Failed to create virtual environment
        pause
        exit /b 1
    )
    echo Virtual environment created at %VENV_DIR%
) else (
    echo Virtual environment already exists
)

REM Activate virtual environment
call "%VENV_DIR%\Scripts\activate.bat"

REM Upgrade pip
echo Upgrading pip...
%PIP_CMD% install --upgrade pip >nul 2>&1

REM Install dependencies
echo Installing dependencies from requirements.txt...
if exist "%PROJECT_DIR%requirements.txt" (
    %PIP_CMD% install -r "%PROJECT_DIR%requirements.txt"
    if errorlevel 1 (
        echo Error: Failed to install dependencies
        pause
        exit /b 1
    )
    echo Dependencies installed
) else (
    echo Error: requirements.txt not found
    pause
    exit /b 1
)

REM Create data directory
if not exist "%PROJECT_DIR%data" mkdir "%PROJECT_DIR%data"

REM Initialize database
echo Initializing database...
cd /d "%PROJECT_DIR%"
%PYTHON_CMD% -c "from database import init_db; init_db(); print('Database initialized at ./data/atlas.db')"
if errorlevel 1 (
    echo Error: Failed to initialize database
    pause
    exit /b 1
)
echo Database ready

REM Check for .env file
if not exist "%PROJECT_DIR%.env" (
    echo No .env file found. Creating from template...
    if exist "%PROJECT_DIR%.env.example" (
        copy "%PROJECT_DIR%.env.example" "%PROJECT_DIR%.env" >nul
        echo Created .env from template. Please edit it to add your API keys.
    ) else (
        echo No .env.example found. Creating empty .env
        type nul > "%PROJECT_DIR%.env"
    )
)

REM Load environment variables from .env
if exist "%PROJECT_DIR%.env" (
    for /f "usebackq delims=" %%A in ("%PROJECT_DIR%.env") do (
        set "%%A"
    )
)

REM Check for API keys
if not defined GEMINI_API_KEY (
    echo WARNING: GEMINI_API_KEY not set in .env file
    echo The app will run in Offline Safe Test Mode with sample data.
    echo Edit .env to add GEMINI_API_KEY and TAVILY_API_KEY for live research.
    echo.
)

if not defined TAVILY_API_KEY (
    echo WARNING: TAVILY_API_KEY not set in .env file
    echo The app will run in Offline Safe Test Mode with sample data.
    echo Edit .env to add GEMINI_API_KEY and TAVILY_API_KEY for live research.
    echo.
)

REM Start the server
echo ╔══════════════════════════════════════════════════════════════╗
echo ║  Starting NextGen ATLAS AI on http://localhost:8000          ║
echo ║  Press Ctrl+C to stop                                        ║
echo ╚══════════════════════════════════════════════════════════════╝
echo.

REM Open browser after a short delay
timeout /t 2 /nobreak >nul
start http://localhost:8000

REM Run the FastAPI app
cd /d "%PROJECT_DIR%"
%PYTHON_CMD% -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload

pause