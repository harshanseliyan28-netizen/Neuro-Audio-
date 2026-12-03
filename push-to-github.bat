@echo off
setlocal
title Neuro Audio - Push to GitHub

cd /d "%~dp0"

echo ============================================
echo   Neuro Audio - GitHub Push Helper
echo ============================================
echo.

where git >nul 2>nul
if errorlevel 1 (
    if exist "C:\Program Files\Git\cmd\git.exe" (
        set "PATH=C:\Program Files\Git\cmd;%PATH%"
    ) else (
        echo [INFO] Git not found. Installing Git via winget...
        winget install -e --id Git.Git --accept-source-agreements --accept-package-agreements
        if exist "C:\Program Files\Git\cmd\git.exe" (
            set "PATH=C:\Program Files\Git\cmd;%PATH%"
        )
    )
)

where git >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Git is not available on PATH yet.
    echo Close this window, open a new terminal, and re-run push-to-github.bat.
    pause
    exit /b 1
)

if not exist ".git" (
    echo [1/4] Initializing git repository...
    git init
    git branch -M main
)

:: Ensure git user identity is configured locally if not set globally
git config user.name >nul 2>nul
if errorlevel 1 git config user.name "Neuro Audio"
git config user.email >nul 2>nul
if errorlevel 1 git config user.email "neuro-audio@users.noreply.github.com"

echo [2/4] Staging files...
git add .

echo [3/4] Committing changes...
git commit -m "Neuro Audio: full-stack app and Render deployment" || echo [INFO] Nothing new to commit.

git remote get-url origin >nul 2>nul
if errorlevel 1 (
    git remote add origin https://github.com/harshanseliyan28-netizen/Neuro-Audio-.git
) else (
    git remote set-url origin https://github.com/harshanseliyan28-netizen/Neuro-Audio-.git
)

:: Scope GitHub credentials to this repo & account so it doesn't reuse a different cached GitHub account
git config credential.useHttpPath true
git config credential.https://github.com.username harshanseliyan28-netizen

echo [4/4] Pushing to GitHub as harshanseliyan28-netizen...
git push -u origin main
if errorlevel 1 (
    echo.
    echo [INFO] Clearing cached credential for this repository and retrying...
    cmd /c "echo url=https://github.com/harshanseliyan28-netizen/Neuro-Audio-.git | git credential reject"
    git push -u origin main
)
if errorlevel 1 (
    echo.
    echo [ERROR] Push failed. Make sure you sign in as harshanseliyan28-netizen (or use a Personal Access Token).
    echo         If the remote already has commits, run:
    echo         git pull --rebase origin main
    echo         git push -u origin main
    pause
    exit /b 1
)

echo.
echo [SUCCESS] Pushed to https://github.com/harshanseliyan28-netizen/Neuro-Audio-
echo Next: Connect this repo in Render (New + -> Blueprint) to deploy.
echo.
pause
