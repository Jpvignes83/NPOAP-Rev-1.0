@echo off
setlocal EnableDelayedExpansion
REM ===================================================================
REM NPOAP AUTONOME Beta 2.0 -- conda astroenv + pip (coeur + optionnels)
REM Place a la racine de la distribution autonome (runtime).
REM GUI defaut : Qt (main_qt.py / PySide6 + pyqtgraph).
REM tkinter conserve pour HOPS (processus externe).
REM Ne depend PAS de construire_distribution*.bat (outils mainteneur).
REM ASCII pur uniquement (cmd.exe / codepage systeme).
REM ===================================================================
title NPOAP Beta 2.0 -- Installation autonome (Qt + astroenv)
cd /d "%~dp0"

echo.
echo ============================================================
echo   NPOAP AUTONOME Beta 2.0 -- Installation
echo ============================================================
echo   Profil : requirements autonome ^(coeur + optionnels PyPI^)
echo   GUI    : Qt via main_qt.py ^(PySide6 + pyqtgraph^)
echo   HOPS   : Tk externe -- conserver tkinter dans astroenv
echo   Env    : conda astroenv ^(Python 3.11^)
echo.
echo   Ce script prepare requirements.txt puis appelle
echo   INSTALLER_NPOAP_ASTROENV_WINDOWS.bat ^(meme dossier^).
echo.

if not exist "requirements.txt" (
  if exist "requirements_install_autonome.txt" (
    echo Copie requirements_install_autonome.txt -^> requirements.txt
    copy /Y "requirements_install_autonome.txt" "requirements.txt" >nul
    if errorlevel 1 (
      echo ERREUR: impossible de copier requirements_install_autonome.txt
      pause
      exit /b 1
    )
  ) else (
    echo ERREUR: requirements.txt / requirements_install_autonome.txt introuvable.
    echo Placez ce .bat a la racine de la distribution autonome Beta 2.0.
    pause
    exit /b 1
  )
)

REM Verifie que PySide6 / pyqtgraph sont bien declares ^(profil autonome Beta 2.0^)
findstr /i /c:"PySide6" "requirements.txt" >nul 2>&1
if errorlevel 1 (
  echo ATTENTION: PySide6 absent de requirements.txt -- GUI Qt risque d'echouer.
  echo Attendu : PySide6^>=6.6 et pyqtgraph^>=0.13
)
findstr /i /c:"pyqtgraph" "requirements.txt" >nul 2>&1
if errorlevel 1 (
  echo ATTENTION: pyqtgraph absent de requirements.txt -- GUI Qt risque d'echouer.
)

if not exist "%~dp0INSTALLER_NPOAP_ASTROENV_WINDOWS.bat" (
  echo ERREUR: INSTALLER_NPOAP_ASTROENV_WINDOWS.bat introuvable dans :
  echo   %~dp0
  echo Ce fichier est requis pour creer/utiliser conda astroenv et pip.
  echo Re-extraire la distribution autonome complete ^(Beta 2.0^).
  pause
  exit /b 1
)

REM Evite la double pause du sous-installateur
set "NPOAP_INSTALLER_NESTED=1"
call "%~dp0INSTALLER_NPOAP_ASTROENV_WINDOWS.bat"
set "RC=!errorlevel!"
set "NPOAP_INSTALLER_NESTED="
if not "!RC!"=="0" (
  echo.
  echo Echec installation pip/conda ^(code !RC!^).
  echo Astuce : repair_astroenv_pip_permissions.bat si "Acces refuse".
  pause
  exit /b !RC!
)

echo.
echo ------------------------------------------------------------
echo Installation pip/conda terminee.
echo ------------------------------------------------------------
echo   GUI Qt  : LANCER_NPOAP_ASTROENV.bat  ^(ou LANCER_NPOAP_QT_ASTROENV.bat^)
echo   Repli Tk: LANCER_NPOAP_TK_ASTROENV.bat  ^(historique^)
echo   HOPS    : tkinter doit rester dans astroenv
echo.

set "LAUNCHER="
if exist "%~dp0LANCER_NPOAP_ASTROENV.bat" set "LAUNCHER=LANCER_NPOAP_ASTROENV.bat"
if not defined LAUNCHER if exist "%~dp0LANCER_NPOAP_QT_ASTROENV.bat" set "LAUNCHER=LANCER_NPOAP_QT_ASTROENV.bat"
if defined LAUNCHER (
  echo Lancement recommande : !LAUNCHER!
) else (
  echo ATTENTION: aucun lanceur Qt trouve.
  echo Attendu : LANCER_NPOAP_ASTROENV.bat ou LANCER_NPOAP_QT_ASTROENV.bat
  echo Sinon : conda activate astroenv puis python main_qt.py
)

echo.
echo ------------------------------------------------------------
echo Suite systeme optionnelle ^(WSL very_Lite, hors pip^)
echo ------------------------------------------------------------
if exist "%~dp0install_wsl.bat" (
  echo   install_wsl.bat
) else (
  echo   install_wsl.bat                     ^(absent de cette copie^)
)
if exist "%~dp0install_ubuntu_wsl_very_lite.bat" (
  echo   install_ubuntu_wsl_very_lite.bat
) else (
  echo   install_ubuntu_wsl_very_lite.bat    ^(absent de cette copie^)
)
if exist "%~dp0install_kbmod_wsl.bat" (
  echo   install_kbmod_wsl.bat               ^(apres Miniconda dans WSL^)
)
if exist "%~dp0install_optionnels.bat" (
  echo   install_optionnels.bat              ^(MSVC / CMake / WSL si besoin^)
)
if exist "%~dp0docs\DISTRIBUTION_AUTONOME.md" (
  echo Doc: docs\DISTRIBUTION_AUTONOME.md
) else if exist "%~dp0external_apps\lite\optionnels\docs\DISTRIBUTION_AUTONOME.md" (
  echo Doc: external_apps\lite\optionnels\docs\DISTRIBUTION_AUTONOME.md
)
if exist "%~dp0docs\WSL_VERY_LITE.md" (
  echo Doc: docs\WSL_VERY_LITE.md
) else if exist "%~dp0external_apps\lite\optionnels\docs\WSL_VERY_LITE.md" (
  echo Doc: external_apps\lite\optionnels\docs\WSL_VERY_LITE.md
)
echo.
pause
exit /b 0
