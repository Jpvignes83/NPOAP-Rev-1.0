@echo off
setlocal EnableExtensions
chcp 65001 >nul
REM ============================================================
REM Lancement NPOAP Qt (phase 7) - environnement conda astroenv
REM - Alias explicite de LANCER_NPOAP_ASTROENV.bat (defaut Qt depuis phase 7)
REM - Chemin absolu vers python.exe (meme schema que StarExtractor)
REM - Process Qt seul ; HOPS = Tk externe (tkinter conserve dans astroenv)
REM ============================================================

title NPOAP Qt - Lancement (astroenv)

cd /d "%~dp0"

set "PYTHONNOUSERSITE=1"
set "PIP_USER="
if /i "%NPOAP_ALLOW_USERSITE%"=="1" (
    set "PYTHONNOUSERSITE="
)

set "PY_ASTRO="
if exist "C:\ProgramData\Miniconda3\envs\astroenv\python.exe" set "PY_ASTRO=C:\ProgramData\Miniconda3\envs\astroenv\python.exe"
if not defined PY_ASTRO if exist "%USERPROFILE%\Miniconda3\envs\astroenv\python.exe" set "PY_ASTRO=%USERPROFILE%\Miniconda3\envs\astroenv\python.exe"
if not defined PY_ASTRO if exist "%USERPROFILE%\miniconda3\envs\astroenv\python.exe" set "PY_ASTRO=%USERPROFILE%\miniconda3\envs\astroenv\python.exe"
if not defined PY_ASTRO if exist "%LOCALAPPDATA%\miniconda3\envs\astroenv\python.exe" set "PY_ASTRO=%LOCALAPPDATA%\miniconda3\envs\astroenv\python.exe"
if not defined PY_ASTRO if exist "%LOCALAPPDATA%\Miniconda3\envs\astroenv\python.exe" set "PY_ASTRO=%LOCALAPPDATA%\Miniconda3\envs\astroenv\python.exe"
if not defined PY_ASTRO if exist "%LOCALAPPDATA%\anaconda3\envs\astroenv\python.exe" set "PY_ASTRO=%LOCALAPPDATA%\anaconda3\envs\astroenv\python.exe"
if not defined PY_ASTRO if exist "%LOCALAPPDATA%\Anaconda3\envs\astroenv\python.exe" set "PY_ASTRO=%LOCALAPPDATA%\Anaconda3\envs\astroenv\python.exe"
if not defined PY_ASTRO if exist "%ProgramData%\Anaconda3\envs\astroenv\python.exe" set "PY_ASTRO=%ProgramData%\Anaconda3\envs\astroenv\python.exe"
if not defined PY_ASTRO if exist "%USERPROFILE%\Anaconda3\envs\astroenv\python.exe" set "PY_ASTRO=%USERPROFILE%\Anaconda3\envs\astroenv\python.exe"
if not defined PY_ASTRO if exist "%USERPROFILE%\anaconda3\envs\astroenv\python.exe" set "PY_ASTRO=%USERPROFILE%\anaconda3\envs\astroenv\python.exe"

if not defined PY_ASTRO (
    echo ERREUR: astroenv\python.exe introuvable.
    echo Attendu en priorite : C:\ProgramData\Miniconda3\envs\astroenv\python.exe
    echo Creez l'env avec : conda create -n astroenv python=3.11 -y
    pause
    exit /b 1
)

if not exist "main_qt.py" (
    echo Erreur: main_qt.py non trouve dans %CD%
    pause
    exit /b 1
)

if not exist "logs" mkdir logs

echo Interpreteur : %PY_ASTRO%
"%PY_ASTRO%" main_qt.py
set "EXITCODE=%ERRORLEVEL%"

if "%EXITCODE%"=="0" exit /b 0
echo.
echo ERREUR lors du lancement de NPOAP Qt ^(code %EXITCODE%^).
pause
exit /b %EXITCODE%
