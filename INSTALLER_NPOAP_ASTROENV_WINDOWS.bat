@echo off
setlocal EnableDelayedExpansion
REM ===================================================================
REM NPOAP Beta 2.0 -- Installation dans l'environnement Conda "astroenv"
REM ===================================================================
REM A placer a la racine de la distribution (main_qt.py, requirements.txt).
REM Tous les profils (full, reduction, exoplanets, photometrie_exoplanetes,
REM autonome, ...) utilisent le meme environnement conda "astroenv"
REM (Python 3.11) et le requirements.txt fourni avec cette distribution.
REM GUI : PySide6 + pyqtgraph via pip (pas conda qt). tkinter reste pour HOPS.
REM
REM Important : ce fichier doit rester en ASCII pur (pas de caracteres
REM accentues ni de guillemets typographiques). cmd.exe lit les .bat avec
REM la codepage systeme et casse sur les sequences UTF-8 multi-octets.
REM
REM Appel imbrique : definir NPOAP_INSTALLER_NESTED=1 pour omettre la pause
REM finale (utilise par INSTALLER_NPOAP_AUTONOME_WINDOWS.bat).
REM
REM Prerequis : Miniconda ou Anaconda ;
REM   https://docs.conda.io/en/latest/miniconda.html
REM Optionnel MSVC Build Tools pour PHOEBE -- voir docs\MANUEL_INSTALLATION.md
REM Paquets Git (ex. ezpadova) : Git dans le PATH
REM ===================================================================

title NPOAP Beta 2.0 -- Installation conda astroenv

cd /d "%~dp0"

echo.
echo ============================================================
echo   NPOAP Beta 2.0 -- Installation conda "astroenv"
echo ============================================================
echo   GUI Qt : main_qt.py ^(PySide6 + pyqtgraph, pip-only^)
echo   HOPS   : conserver tkinter / Tcl-Tk dans astroenv
echo.
echo Dossier : %CD%
echo.

if not exist "requirements.txt" (
    echo ERREUR: requirements.txt introuvable.
    echo Pour le profil autonome : lancez INSTALLER_NPOAP_AUTONOME_WINDOWS.bat
    echo ou copiez requirements_install_autonome.txt vers requirements.txt.
    if /i not "%NPOAP_INSTALLER_NESTED%"=="1" pause
    exit /b 1
)

REM --- Localiser conda (exe de preference pour "info --base") ---
REM AllUsers Miniconda : souvent absent du PATH dans une cmd "neuve" (comme double-clic .bat).
set "CONDA_EXE="
if exist "%ProgramData%\Miniconda3\Scripts\conda.exe" set "CONDA_EXE=%ProgramData%\Miniconda3\Scripts\conda.exe"
if not defined CONDA_EXE if exist "%ProgramData%\Anaconda3\Scripts\conda.exe" set "CONDA_EXE=%ProgramData%\Anaconda3\Scripts\conda.exe"
if not defined CONDA_EXE if exist "%USERPROFILE%\Miniconda3\Scripts\conda.exe" set "CONDA_EXE=%USERPROFILE%\Miniconda3\Scripts\conda.exe"
if not defined CONDA_EXE if exist "%USERPROFILE%\miniconda3\Scripts\conda.exe" set "CONDA_EXE=%USERPROFILE%\miniconda3\Scripts\conda.exe"
if not defined CONDA_EXE if exist "%USERPROFILE%\Anaconda3\Scripts\conda.exe" set "CONDA_EXE=%USERPROFILE%\Anaconda3\Scripts\conda.exe"
if not defined CONDA_EXE if exist "%USERPROFILE%\anaconda3\Scripts\conda.exe" set "CONDA_EXE=%USERPROFILE%\anaconda3\Scripts\conda.exe"
if not defined CONDA_EXE if exist "%LocalAppData%\miniconda3\Scripts\conda.exe" set "CONDA_EXE=%LocalAppData%\miniconda3\Scripts\conda.exe"
if not defined CONDA_EXE if exist "%LocalAppData%\Miniconda3\Scripts\conda.exe" set "CONDA_EXE=%LocalAppData%\Miniconda3\Scripts\conda.exe"
if not defined CONDA_EXE if exist "%LocalAppData%\anaconda3\Scripts\conda.exe" set "CONDA_EXE=%LocalAppData%\anaconda3\Scripts\conda.exe"
if not defined CONDA_EXE if exist "%LocalAppData%\Anaconda3\Scripts\conda.exe" set "CONDA_EXE=%LocalAppData%\Anaconda3\Scripts\conda.exe"
if not defined CONDA_EXE (
    where conda >nul 2>&1
    if !errorlevel! equ 0 (
        for /f "delims=" %%C in ('where conda 2^>nul') do (
            set "CAND=%%C"
            if /i "!CAND:~-9!"=="\conda.bat" (
                for %%P in ("!CAND!\..\Scripts\conda.exe") do if exist "%%~fP" set "CONDA_EXE=%%~fP"
            )
            if /i "!CAND:~-10!"=="\conda.exe" set "CONDA_EXE=!CAND!"
            if defined CONDA_EXE goto :found_conda
        )
    )
)
:found_conda
if not defined CONDA_EXE (
    echo ERREUR: conda introuvable.
    echo Installez Miniconda ^(Windows, Python 3.11^) :
    echo   https://docs.conda.io/en/latest/miniconda.html
    echo Puis rouvrez ce script ^(PATH ou relance du terminal^).
    if exist "%~dp0installation_miniconda_download.ps1" (
      echo Aide telechargement : installation_miniconda_download.ps1
    )
    if /i not "%NPOAP_INSTALLER_NESTED%"=="1" pause
    exit /b 1
)

for /f "delims=" %%B in ('"!CONDA_EXE!" info --base 2^>nul') do set "CONDA_ROOT=%%B"
if not defined CONDA_ROOT (
    echo ERREUR: impossible de determiner le repertoire de base conda.
    if /i not "%NPOAP_INSTALLER_NESTED%"=="1" pause
    exit /b 1
)

echo Conda : !CONDA_EXE!
echo Base  : !CONDA_ROOT!
"!CONDA_EXE!" --version
echo.

REM Conda 26+ : accepter les ToS des canaux Anaconda (sinon CondaToSNonInteractiveError)
echo Acceptation des conditions conda ^(tos^)...
"!CONDA_EXE!" tos accept --override-channels --channel https://repo.anaconda.com/pkgs/main >nul 2>&1
"!CONDA_EXE!" tos accept --override-channels --channel https://repo.anaconda.com/pkgs/r >nul 2>&1
"!CONDA_EXE!" tos accept --override-channels --channel https://repo.anaconda.com/pkgs/msys2 >nul 2>&1

set "ASTRO_PY=!CONDA_ROOT!\envs\astroenv\python.exe"
if not exist "!ASTRO_PY!" (
    echo Creation de l'environnement "astroenv" ^(python=3.11^)...
    "!CONDA_EXE!" create -n astroenv python=3.11 -y
    if errorlevel 1 (
        echo ERREUR: conda create -n astroenv a echoue.
        if /i not "%NPOAP_INSTALLER_NESTED%"=="1" pause
        exit /b 1
    )
) else (
    echo Environnement "astroenv" deja present.
)

REM Pip en session utilisateur : Miniconda sous ProgramData refuse souvent
REM les ecritures dans site-packages sans ACE Utilisateurs.
set "ASTRO_ENV_ROOT=!CONDA_ROOT!\envs\astroenv"
if exist "!ASTRO_ENV_ROOT!" (
    echo Ajustement des droits ecriture ^(groupe Utilisateurs / pip^) sur l'environnement...
    icacls "!ASTRO_ENV_ROOT!" /grant "*S-1-5-32-545:(OI)(CI)M" /T >nul 2>&1
    if !errorLevel! neq 0 (
        echo ATTENTION : icacls a echoue. En cas d'"Acces refuse" au pip :
        echo   - executer ce script en administrateur, ou
        echo   - icacls "!ASTRO_ENV_ROOT!" /grant "*S-1-5-32-545:(OI)(CI)M" /T
        if exist "%~dp0repair_astroenv_pip_permissions.bat" (
          echo   - ou : repair_astroenv_pip_permissions.bat
        )
    )
)

if not exist "!CONDA_ROOT!\Scripts\activate.bat" (
    echo ERREUR: activate.bat introuvable.
    if /i not "%NPOAP_INSTALLER_NESTED%"=="1" pause
    exit /b 1
)

call "!CONDA_ROOT!\Scripts\activate.bat" astroenv
if errorlevel 1 (
    echo ERREUR: impossible d'activer astroenv.
    if /i not "%NPOAP_INSTALLER_NESTED%"=="1" pause
    exit /b 1
)

set "PYTHONNOUSERSITE=1"
set "PIP_USER="

"!ASTRO_PY!" -c "import sys; raise SystemExit(0 if sys.version_info>=(3,11) else 1)" 2>nul
if errorlevel 1 (
    echo.
    echo ATTENTION: le Python d'astroenv est ^< 3.11. Commandes conseillees :
    echo   conda activate astroenv
    echo   conda install "python>=3.11" -y
    echo.
    if /i "%NPOAP_INSTALLER_NESTED%"=="1" (
      echo Mode imbrique : poursuite automatique du pip install.
    ) else (
      set /p CONTINUE="Continuer quand meme pip install -r requirements.txt ? (O/N): "
      if /i not "!CONTINUE!"=="O" exit /b 1
    )
)

echo.
echo Mise a jour de pip...
"!ASTRO_PY!" -m pip install --no-warn-script-location --upgrade pip
if errorlevel 1 (
    echo ERREUR: mise a jour pip.
    if /i not "%NPOAP_INSTALLER_NESTED%"=="1" pause
    exit /b 1
)

echo.
echo Installation des paquets depuis requirements.txt...
echo ^(selon le profil de cette distribution -- peut prendre plusieurs minutes^)
echo Inclut PySide6 / pyqtgraph pour la GUI Qt Beta 2.0.
echo.
"!ASTRO_PY!" -m pip install --no-warn-script-location -r "requirements.txt"
set "PIP_RC=!errorlevel!"

echo.
echo Verification rapide GUI / HOPS...
"!ASTRO_PY!" -c "import PySide6, pyqtgraph; print('OK: PySide6 + pyqtgraph')" 2>nul
if errorlevel 1 (
  echo ATTENTION: import PySide6/pyqtgraph echoue -- GUI Qt indisponible.
  echo   Relancer : "!ASTRO_PY!" -m pip install --no-warn-script-location "PySide6>=6.6" "pyqtgraph>=0.13"
) else (
  echo OK: PySide6 + pyqtgraph importables.
)
"!ASTRO_PY!" -c "import tkinter; print('OK: tkinter (HOPS)')" 2>nul
if errorlevel 1 (
  echo ATTENTION: tkinter indisponible -- HOPS ^(processus externe^) echouera.
  echo   Reinstaller astroenv avec le Python conda officiel ^(tk inclus^).
) else (
  echo OK: tkinter present ^(HOPS^).
)

echo.
echo ============================================================
if !PIP_RC! neq 0 (
    echo   Installation pip terminee avec erreurs -- voir messages ci-dessus.
    echo   PHOEBE : souvent Microsoft C++ Build Tools requis.
) else (
    echo   Installation pip reussie dans "astroenv" ^(Beta 2.0^).
)
echo ============================================================
echo.
echo Lancement Qt : LANCER_NPOAP_ASTROENV.bat ^(main_qt.py^)
echo   alias     : LANCER_NPOAP_QT_ASTROENV.bat
echo Repli Tk    : LANCER_NPOAP_TK_ASTROENV.bat ^(main.py^) - HOPS exige tkinter
echo.
if /i not "%NPOAP_INSTALLER_NESTED%"=="1" pause
exit /b !PIP_RC!
