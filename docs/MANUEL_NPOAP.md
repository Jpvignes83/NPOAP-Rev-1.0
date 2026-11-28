# Manuel NPOAP Rev. 1.0

Ce document est la source Markdown du PDF [`doc/NPOAP-MANUEL.pdf`](../doc/NPOAP-MANUEL.pdf).

## Présentation

NPOAP (*Night Photometry and Observation Analysis Platform*) assemble des outils Python d’astrophysique dans une interface unique : réduction d’images, astrométrie, photométrie (transitoires, astéroïdes, exoplanètes), occultations, spectroscopie, catalogues et observation de nuit.

L’interface produit est **Qt** (PySide6), démarrée par `main_qt.py` ou `LANCER_NPOAP_QT_ASTROENV.bat`. Certaines chaînes externes (notamment **HOPS**) restent en **Tk**, lancées hors du processus Qt.

## Installation (résumé)

1. Windows 10/11, Miniconda / Anaconda, Python **3.11** dans l’environnement **`astroenv`**.
2. Exécuter `INSTALLER_NPOAP_AUTONOME_WINDOWS.bat` (recommandé) ou `INSTALLER_NPOAP_ASTROENV_WINDOWS.bat`.
3. Vérifier que **PySide6**, **pyqtgraph** et **tkinter** sont disponibles.

Guide détaillé : `README_INSTALLATION.md` et `docs/MANUEL_INSTALLATION.md`.

## Lancement

- **Qt (recommandé)** : `LANCER_NPOAP_QT_ASTROENV.bat` ou `python main_qt.py` dans `astroenv`.
- Le script `.bat` cherche `astroenv\python.exe` sous les emplacements Miniconda / Anaconda courants.
- Ne retirez pas `tkinter` / Tcl-Tk de `astroenv` : HOPS en a besoin.

## Parcours utilisateur (onglets principaux)

Selon la distribution et `tabs_enabled.json`, NPOAP peut proposer notamment :

- **Accueil** — orientation et accès rapide
- **Observation de la nuit** — éphémérides (ExoClock, NASA, MPC, etc.)
- **Réduction de données** — calibrations, alignement, PTC
- **Photométrie Exoplanètes** — HOPS (gauche) + workflow ExoPlanetPie natif (droite)
- **Photométrie transitoires / astéroïdes** — détection, courbes, exports
- **Occultations** — prédictions / cartes (SORA)
- **Étoiles** — binaires, lucky imaging, variables (VSX / AAVSO)
- **Spectroscopie**, **Catalogues**, **Contrôle NINA**, etc.

Le détail opérationnel de chaque onglet figure dans `docs/MANUEL_UTILISATEUR.md`.

## HOPS modifié

Pour la photométrie d’exoplanètes sur séries FITS locales :

1. Ouvrir l’onglet *Photométrie Exoplanètes*.
2. Dans le panneau HOPS : **Installer / Réinstaller (ZIP)** (`external_apps/hopsmodified.zip`).
3. **Lancer HOPS** — une fenêtre Tk s’ouvre à côté de NPOAP-Qt.

Manuel dédié : [`doc/HOPS-MANUEL.pdf`](../doc/HOPS-MANUEL.pdf) et `docs/MANUEL_HOPS_MODIFIE.md`.

## Documentation associée

| Fichier | Rôle |
|---------|------|
| `doc/NPOAP-MANUEL.pdf` | Ce manuel (PDF) |
| `doc/HOPS-MANUEL.pdf` | Manuel HOPS modifié |
| `docs/MANUEL_UTILISATEUR.md` | Manuel utilisateur complet |
| `docs/ACKNOWLEDGEMENTS.md` | Crédits et citations |
| `docs/EXOPLANETPIE_MODE_EMPLOI.md` | Workflow ExoPlanetPie |

## Licence

NPOAP : Apache License 2.0.  
Outils tiers : licences propres (voir `docs/ACKNOWLEDGEMENTS.md`).
