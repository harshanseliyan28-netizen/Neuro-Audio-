@echo off
setlocal enabledelayedexpansion
title Neuro Audio Launcher

cd /d "%~dp0"

echo ============================================
echo   Neuro Audio - Local Launcher
echo ============================================
echo.

:: Check Python
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not on PATH.
    echo Install Python 3.11+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

:: Check Node / npm
where npm >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Node.js / npm is not installed or not on PATH.
    echo Install Node.js 20+ from https://nodejs.org/
    pause
    exit /b 1
)

:: Check / Locate / Install FFmpeg
where ffmpeg >nul 2>nul
if errorlevel 1 (
    for /f "delims=" %%F in ('powershell -NoProfile -Command "Get-ChildItem \"$env:LOCALAPPDATA\Microsoft\WinGet\Packages\" -Filter 'ffmpeg.exe' -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty DirectoryName"') do (
        set "PATH=%%F;%PATH%"
    )
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo [INFO] FFmpeg not found. Installing FFmpeg via winget...
    winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
    for /f "delims=" %%F in ('powershell -NoProfile -Command "Get-ChildItem \"$env:LOCALAPPDATA\Microsoft\WinGet\Packages\" -Filter 'ffmpeg.exe' -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty DirectoryName"') do (
        set "PATH=%%F;%PATH%"
    )
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo [WARNING] FFmpeg is still not on PATH. Audio conversion may fail until FFmpeg is installed.
    echo.
) else (
    echo [OK] FFmpeg detected on PATH.
)

:: Create .env if missing
if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [INFO] Created .env from .env.example
    )
)

:: Setup Python virtual environment & dependencies
if exist "backend\.venv\Scripts\python.exe" (
    "backend\.venv\Scripts\python.exe" -m pip --version >nul 2>nul
    if errorlevel 1 (
        echo [INFO] Removing incomplete Python virtual environment...
        rmdir /s /q "backend\.venv"
    )
)

if not exist "backend\.venv\Scripts\python.exe" (
    echo [1/4] Creating Python virtual environment...
    python -m venv "backend\.venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create Python virtual environment.
        pause
        exit /b 1
    )
    "backend\.venv\Scripts\python.exe" -m ensurepip --upgrade >nul 2>nul
)

if not exist "backend\.venv\.deps_installed" (
    echo [2/4] Installing backend dependencies...
    "backend\.venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>nul
    "backend\.venv\Scripts\python.exe" -m pip install -r "backend\requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install backend dependencies.
        pause
        exit /b 1
    )
    type nul > "backend\.venv\.deps_installed"
) else (
    echo [2/4] Backend dependencies already installed.
)

:: Sync frontend to C:\Users\...\AppData\Local\NeuroAudio\frontend (NTFS)
:: so npm/vite never hit FAT32/removable-drive symlink or tar errors on D:
set "FE_DIR=%LOCALAPPDATA%\NeuroAudio\frontend"
if not exist "%FE_DIR%" mkdir "%FE_DIR%"

echo [3/4] Syncing frontend workspace to %FE_DIR% ...
robocopy "%~dp0frontend" "%FE_DIR%" /E /XD node_modules dist >nul
if errorlevel 8 (
    echo [ERROR] Failed to sync frontend files to %FE_DIR%.
    pause
    exit /b 1
)

if not exist "%FE_DIR%\node_modules\.bin\vite.cmd" (
    echo [3/4] Installing frontend dependencies on NTFS...
    pushd "%FE_DIR%"
    call npm install --no-audit --no-fund
    if errorlevel 1 (
        popd
        echo [ERROR] Failed to install frontend dependencies.
        pause
        exit /b 1
    )
    popd
) else (
    echo [3/4] Frontend dependencies already installed.
)

:: Start Backend and Frontend in separate windows
echo [4/4] Starting Neuro Audio servers...
start "Neuro Audio - Backend" cmd /k "cd /d "%~dp0backend" && call ".venv\Scripts\activate.bat" && uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
start "Neuro Audio - Frontend" cmd /k "cd /d "%FE_DIR%" && npm run dev -- --port 5173"

:: Wait for frontend port 5173 to listen before opening browser
echo Waiting for frontend server on http://localhost:5173 ...
powershell -NoProfile -Command "for ($i=0; $i -lt 40; $i++) { try { $c = New-Object Net.Sockets.TcpClient('127.0.0.1', 5173); $c.Close(); exit 0 } catch { Start-Sleep -Milliseconds 500 } }"
start "" "http://localhost:5173"

echo.
echo Neuro Audio is running at http://localhost:5173
echo Close the Backend and Frontend terminal windows to stop the servers.
echo.
pause
