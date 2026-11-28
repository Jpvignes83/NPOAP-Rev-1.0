# NPOAP_Rev-1.0
NPOAP est une interface graphique qui assemble des outils Python d'astrophysique 
# NPOAP

Application de traitement et d’analyse pour l’astrophotométrie et les transitoires (réduction CCD, astrométrie, photométrie, courbes de lumière, etc.).

## Configuration locale

Copiez **`config.example.json`** vers **`config.json`**, puis renseignez observatoire, matériel et clé API Astrometry.net. Le fichier **`config.json`** est ignoré par Git (ne pas le pousser sur GitHub).

## Installation

Voir **[README_INSTALLATION.md](README_INSTALLATION.md)** et la documentation dans le dossier `docs/`.

## Prérequis

- Windows recommandé pour le flux d’installation automatisé ; parties du code utilisent **WSL** pour certains outils (ex. astrometry.net local).
- Python **3.11.x** et dépendances listées dans `requirements.txt`.

## Lancement

Après installation, utiliser le script **`LANCER_NPOAP_QT_ASTROENV.bat`** ou exécuter `python main_qt.py` dans l’environnement **astroenv**.

### Onglet Analyse LC

Courbe de phase **BEER** (Beaming / Ellipsoïdal / Réflexion) : libellé UI **Analyse LC**, clé `beer` dans `tabs_enabled.json`, panneau `gui_qt/beer_tab.py`, pipeline `core/beer_pipeline.py`. Entrée CSV ou lightkurve ; acquisition auto des éphémérides (ExoClock / NASA / exoplanet.eu) à la requête MAST ; sorties Ag, Tb, A_b/A_e/A_r, test Mp et probabilités de détection. Voir `docs/MANUEL_NPOAP.md` §7bis.

## Licence et crédits

Consulter `docs/ACKNOWLEDGEMENTS.md` et les fichiers `LICENSE` éventuels des sous-projets tiers (ex. `external_apps/`).  
Parmi les dépendances récentes pour la chaîne TTV / mid-times : **[Wōtan](https://github.com/hippke/wotan)** (détrendage optionnel dans le viewer d’affinage Tc), avec citation scientifique indiquée dans les remerciements.
