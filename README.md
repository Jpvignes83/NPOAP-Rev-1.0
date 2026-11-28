# NPOAP Rev. 1.0

**NPOAP** (*Night Photometry and Observation Analysis Platform*) est une interface graphique qui assemble des outils Python d’astrophysique pour l’astrophotométrie et les transitoires : réduction CCD, astrométrie, photométrie, courbes de lumière, exoplanètes (**HOPS** modifié et workflow **ExTTV**), occultations, spectroscopie, etc.

L’interface produit par défaut est **Qt** (`main_qt.py`, PySide6). HOPS reste une application **Tk** lancée en processus externe depuis l’onglet *Photométrie Exoplanètes* ; le panneau droit **ExTTV** (*exploration des TTV*) traite les courbes satellitaires (batman / UltraNest / ExoTETHyS → mid-times / O − C).

## Documentation

| Document | Description |
|----------|-------------|
| [`doc/NPOAP-MANUEL.pdf`](doc/NPOAP-MANUEL.pdf) | Manuel général NPOAP (un chapitre par onglet / sous-onglet Qt) |
| [`doc/HOPS-MANUEL.pdf`](doc/HOPS-MANUEL.pdf) | Manuel **HOPS** fusionné : NPOAP / HOPS-modified + manuel officiel 3.3 traduit FR |
| [`README_INSTALLATION.md`](README_INSTALLATION.md) | Guide d’installation Windows (Conda `astroenv`) |
| [`docs/MANUEL_INSTALLATION.md`](docs/MANUEL_INSTALLATION.md) | Manuel d’installation détaillé |
| [`docs/MANUEL_UTILISATEUR.md`](docs/MANUEL_UTILISATEUR.md) | Manuel utilisateur complet (onglets) |
| [`docs/MANUEL_NPOAP.md`](docs/MANUEL_NPOAP.md) | Source Markdown du manuel général |
| [`docs/MANUEL_HOPS_MODIFIE.md`](docs/MANUEL_HOPS_MODIFIE.md) | Source Markdown du manuel HOPS modifié |
| [`docs/ACKNOWLEDGEMENTS.md`](docs/ACKNOWLEDGEMENTS.md) | Remerciements, licences et citations (HOPS-modified, ExTTV, SPDE, etc.) |
| [`docs/EXTTV_MODE_EMPLOI.md`](docs/EXTTV_MODE_EMPLOI.md) | Mode d’emploi **ExTTV** (exploration des TTV) |
| [`docs/WSL_VERY_LITE.md`](docs/WSL_VERY_LITE.md) | Installation WSL « very lite » |

## Prérequis

- Windows 10/11 (x64) recommandé pour les scripts d’installation fournis
- **Python 3.11.x** via Conda / Miniconda, environnement **`astroenv`**
- Dépendances listées dans `requirements.txt` (dont **PySide6**, **pyqtgraph**, **tkinter** pour HOPS)
- Connexion internet pour pip et certains services (Astrometry.net, catalogues)

## Installation

Parcours recommandé :

1. Extraire ou cloner le dépôt.
2. Lancer **`INSTALLER_NPOAP_AUTONOME_WINDOWS.bat`** (ou `INSTALLER_NPOAP_ASTROENV_WINDOWS.bat`).
3. Le script crée / réutilise `astroenv` et installe les dépendances.

Détails : [`README_INSTALLATION.md`](README_INSTALLATION.md).

## Lancement (Qt)

Après installation :

- Double-cliquer sur **`LANCER_NPOAP_QT_ASTROENV.bat`**, ou
- Dans `astroenv` : `python main_qt.py`

Le script `.bat` localise `astroenv\python.exe` (Miniconda / Anaconda) et démarre l’UI Qt. HOPS n’est **pas** embarqué dans le process Qt : il s’ouvre via le panneau dédié de l’onglet *Photométrie Exoplanètes* (ZIP `external_apps/hopsmodified.zip`).

Le repli historique Tk (`main.py`) peut rester disponible selon la distribution ; le parcours produit est **Qt**.

## Configuration locale

Si un modèle `config.example.json` est fourni, copiez-le vers **`config.json`** puis renseignez observatoire, matériel et clé API Astrometry.net. Ne poussez pas `config.json` sur GitHub.

## HOPS modifié

Archive livrée : `external_apps/hopsmodified.zip`.  
Intégration Qt : `gui_qt/hops_panel.py` (installer le ZIP, lancer / arrêter, journal).  
Crédits et licence : voir [`docs/ACKNOWLEDGEMENTS.md`](docs/ACKNOWLEDGEMENTS.md) et [`doc/HOPS-MANUEL.pdf`](doc/HOPS-MANUEL.pdf).

## Licence et crédits

NPOAP est distribué sous **Apache License 2.0** (`LICENSE`).  
Les outils tiers (dont HOPS, licence MIT) conservent leurs licences propres — voir [`docs/ACKNOWLEDGEMENTS.md`](docs/ACKNOWLEDGEMENTS.md).

**HOPS** (HOlomon Photometric Software) : Angelos Tsiaras & Konstantinos Karpouzas.  
**HOPS-modified / intégration NPOAP** : J.P. Vignes (`jeanpascal.vignes@gmail.com`).  
**ExTTV** (*exploration des TTV*) : batman / UltraNest / ExoTETHyS → mid-times / O − C — crédits dans [`docs/ACKNOWLEDGEMENTS.md`](docs/ACKNOWLEDGEMENTS.md).
