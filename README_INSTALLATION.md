# Installation NPOAP Beta 2.0 — Windows

Ce guide décrit l’installation de **NPOAP Ver. Beta 2.0** sur Windows 10/11.

**Parcours recommandé (distribution autonome)** : double-clic sur `INSTALLER_NPOAP_AUTONOME_WINDOWS.bat` → environnement Conda `astroenv` → lancement Qt (`LANCER_NPOAP_ASTROENV.bat` / `main_qt.py`).

## Prérequis

- Windows 10 ou Windows 11 (x64 recommandé)
- Connexion internet (pip / éventuellement Miniconda)
- Environ **6–8 Go** d’espace disque libre (wheels Qt / PySide6 inclus dans `requirements.txt`)
- **Python cible** : **3.11.x** via l’environnement Conda **`astroenv`**
- **Miniconda** (ou Anaconda) déjà installé, ou à installer avant / pendant (voir ci-dessous)
- **Runtime C++** : Visual C++ Redistributable (souvent déjà présent ; requis par les wheels PySide6)

Droits administrateur : **pas obligatoires** pour le parcours autonome (`INSTALLER_NPOAP_AUTONOME_WINDOWS.bat` / `INSTALLER_NPOAP_ASTROENV_WINDOWS.bat`), sauf si Miniconda sous `ProgramData` refuse l’écriture pip (dans ce cas : admin, ou `repair_astroenv_pip_permissions.bat`).

## Installation rapide — distribution autonome (recommandé)

1. **Extrayez** l’archive ZIP de la distribution autonome Beta 2.0 dans un dossier de votre choix.
2. **Double-cliquez** sur **`INSTALLER_NPOAP_AUTONOME_WINDOWS.bat`** (à la racine de l’archive).
3. Le script :
   - prépare `requirements.txt` à partir de `requirements_install_autonome.txt` si besoin ;
   - vérifie la présence de **PySide6** / **pyqtgraph** dans les requirements ;
   - appelle **`INSTALLER_NPOAP_ASTROENV_WINDOWS.bat`** (même dossier) avec `NPOAP_INSTALLER_NESTED=1` (une seule pause en fin de parcours) ;
   - crée ou réutilise Conda **`astroenv`** (Python 3.11) ;
   - installe les dépendances via `pip install -r requirements.txt` ;
   - contrôle rapidement : `OK: PySide6 + pyqtgraph` et `OK: tkinter (HOPS)`.
4. **Lancez NPOAP** : double-clic sur **`LANCER_NPOAP_ASTROENV.bat`** (GUI **Qt** / `main_qt.py`).  
   Alias explicite : `LANCER_NPOAP_QT_ASTROENV.bat` (même entrée Qt).  
   Sur certaines copies runtime, seul l’alias QT peut être présent : utilisez-le.

### Ce que font les deux installateurs

| Script | Rôle |
|--------|------|
| `INSTALLER_NPOAP_AUTONOME_WINDOWS.bat` | Entrée **autonome** Beta 2.0 : profil requirements autonome, rappels Qt / HOPS / WSL, puis appel ASTROENV. |
| `INSTALLER_NPOAP_ASTROENV_WINDOWS.bat` | Cœur Conda + pip : localise Miniconda/Anaconda, crée `astroenv`, `pip install -r requirements.txt`, smoke PySide6 / pyqtgraph / tkinter. |

**GUI produit** : **Qt** (`main_qt.py`) avec **PySide6 ≥ 6.6** et **pyqtgraph ≥ 0.13** (pip uniquement — ne pas installer un paquet conda `qt` en parallèle).

**HOPS** : processus externe en Tk — **conservez `tkinter` / Tcl-Tk** dans `astroenv` (ne pas les retirer). Repli UI Tk historique NPOAP : `LANCER_NPOAP_TK_ASTROENV.bat` / `python main.py`.

**Hors périmètre de ces `.bat`** : fabrication d’archives (`construire_distribution*.bat`, `build/`). Pour l’utilisateur final, seuls les scripts d’install / lancement / optionnels WSL comptent.

## Après l’installation autonome

### Lancer NPOAP (Qt)

1. **Double-cliquez sur `LANCER_NPOAP_ASTROENV.bat`** (ou `LANCER_NPOAP_QT_ASTROENV.bat`).

## Composants optionnels (scripts séparés)

| Script | Usage |
|--------|--------|
| `install_msvc_build_tools.bat` | Page Visual C++ Build Tools (MSVC) — utile si PHOEBE2 / compilations C++ échouent. |
| `install_cmake.bat` | Aide CMake (téléchargement ou `winget`). |
| `install_wsl.bat` | `wsl --install` (redémarrage possible). |
| `install_ubuntu_wsl_very_lite.bat` | **Recommandé** : Ubuntu Base very_Lite (`docs/WSL_VERY_LITE.md`). |
| `install_ubuntu_wsl.bat` | Ubuntu Store complète. |
| `install_astrometry_wsl.bat` | `astrometry.net` dans la distro WSL. |
| `install_kbmod_wsl.bat` | KBMOD sous WSL (`docs/INSTALL_KBMOD_WSL.md`). |
| `INSTALLER_PROSPECTOR_COMPLET_WINDOWS.bat` / `.ps1` | Prospector dans `astroenv` (Windows). |
| `Installation_fsps/prospector.bat` | Alternative Prospector + FSPS sous WSL (indépendant de Conda Windows). |

### Cosmologie SNe (sncosmo)

Inclus via `requirements.txt` sur les profils qui le fournissent. Filtres Gaia mappés vers `gaia::g` / `gaia::gbp` / `gaia::grp`. Premier lancement : téléchargement possible des surfaces SALT.

### Prospector / FSPS

Pour Prospector **dans le même Python que NPOAP** : `INSTALLER_PROSPECTOR_COMPLET_WINDOWS.bat`. Sans gfortran, `fsps` peut basculer en mode stub. Voir `docs/MANUEL_INSTALLATION.md` et `docs/PROTOCOLE_INSTALLATION_PROSPECTOR_WINDOWS.md`.

## Dépannage

### Conda introuvable

Installez Miniconda (Python 3.11) : https://docs.conda.io/en/latest/miniconda.html  
Aide locale éventuelle : `installation_miniconda_download.ps1`. Rouvrez ensuite l’installateur.

### PySide6 / pyqtgraph manquants

```cmd
call "...\miniconda3\Scripts\activate.bat" astroenv
python -m pip install "PySide6>=6.6" "pyqtgraph>=0.13"
```

### tkinter manquant (HOPS)

Réinstallez `astroenv` avec le Python conda officiel (Tcl/Tk inclus). Ne retirez pas tkinter de l’environnement.

### PHOEBE2 / compilation C++

`install_msvc_build_tools.bat`, charge utile « Desktop development with C++ », puis dans `astroenv` :  
`python -m pip install --force-reinstall phoebe`

### WSL demande un redémarrage

Redémarrez, puis continuez avec `install_ubuntu_wsl_very_lite.bat` (ou Store). Inutile de relancer l’installateur autonome pour cela.

### Erreurs pip

Vérifiez le réseau ; activez `astroenv` ; `python -m pip install -r requirements.txt`. Détails : `docs/MANUEL_INSTALLATION.md`.

## Protection des fichiers

Si `protect_files.bat` / `unprotect_files.bat` sont présents : lecture seule sur les sources (sauf `config.json`, `logs/`, `output/`). Protection faible — voir `INFO_PROTECTION.md` le cas échéant.

## Support

- **`docs/MANUEL_INSTALLATION.md`** — installation détaillée
- **`docs/MANUEL_UTILISATEUR.md`** — utilisation
- **`docs/DISTRIBUTION_AUTONOME.md`** — contenu des archives autonomes (runtime, exclusion `construire_*`)
- **`docs/WSL_VERY_LITE.md`** — profil Linux very_Lite
- Logs dans `logs/`

---

**NPOAP Beta 2.0 — Installation Windows (autonome Qt / `astroenv`)**
