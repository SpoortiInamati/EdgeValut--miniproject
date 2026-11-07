@echo off
title EdgeVault - Push to GitHub
cd /d "%~dp0"
set PATH=C:\Users\spoorti\AppData\Local\Programs\Git\cmd;%PATH%

echo ================================================================
echo   EdgeVault -- Pushing Project to GitHub
echo   Repository: https://github.com/SpoortiInamati/EdgeValut--miniproject
echo ================================================================
echo.

git status
echo.
echo Pushing to origin main...
git push -u origin main --force

echo.
if %ERRORLEVEL% EQU 0 (
    echo ================================================================
    echo   SUCCESS: Project successfully pushed to GitHub!
    echo ================================================================
) else (
    echo ================================================================
    echo   If prompted for credentials, use your GitHub username and
    echo   Personal Access Token (classic or fine-grained with repo access).
    echo ================================================================
)
echo.
pause
