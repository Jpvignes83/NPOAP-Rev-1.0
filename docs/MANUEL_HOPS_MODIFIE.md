# Manuel HOPS modifié (NPOAP Rev. 1.0)

Source Markdown du PDF [`doc/HOPS-MANUEL.pdf`](../doc/HOPS-MANUEL.pdf).

## 1. Présentation

**HOPS** (*HOlomon Photometric Software*) est une chaîne de photométrie pour les observations de transits d’exoplanètes : réduction FITS, inspection, alignement, photométrie d’ouverture, ajustement de transit et export vers bases de données.

- **Auteurs d’origine** : Angelos Tsiaras et Konstantinos Karpouzas (licence MIT).
- **Upstream** : [exoworldsspies.com/software](https://exoworldsspies.com/software).
- **HOPS-modified** : version adaptée et intégrée à NPOAP par **J.P. Vignes** (`jeanpascal.vignes@gmail.com`), livrée en `external_apps/hopsmodified.zip` (v3.3.7 typique).

Dans NPOAP Rev. 1.0, HOPS n’est **pas** embarqué dans le process Qt : l’UI reste **Tk**, contrôlée depuis le panneau `gui_qt/hops_panel.py`.

## 2. Prérequis

- Environnement Conda **`astroenv`** (Python 3.11) déjà installé pour NPOAP.
- **tkinter** / Tcl-Tk présents dans `astroenv` (vérifiés par l’installateur autonome).
- Archive `external_apps/hopsmodified.zip` (ou ZIP HOPS-modified sélectionné à l’installation).
- Connexion réseau utile pour plate solve, Gaia / ExoClock et catalogues.
- Données : images **science + calibrations brutes** (bias, darks, flats) dans **un même dossier**, sans sous-dossiers, avec préfixes de noms distincts.

## 3. Lancement depuis NPOAP

1. Démarrer NPOAP Qt : `LANCER_NPOAP_QT_ASTROENV.bat` ou `python main_qt.py`.
2. Ouvrir l’onglet **Photométrie Exoplanètes**.
3. Panneau **HOPS modifié** (colonne gauche) :
   - **Installer / Réinstaller (ZIP)** — déploie vers `external_apps/hops/hops-master` (ou chemin *lite* équivalent).
   - **Lancer HOPS** — exécute `python -m hops` dans un `QProcess` dédié.
   - **Arrêter** / **Réinitialiser** / **Ouvrir dossier HOPS** / journal stdout-stderr.

Le statut affiche la version lue dans `hops/__init__.py` et l’état (prêt / en cours).

## 4. Flux photométrie exoplanètes (six étapes)

| Étape | Rôle |
|-------|------|
| 1. Data & Target | Répertoire de travail, mots-clés FITS, cible (header / SIMBAD / RA-Dec), observateur |
| 2. Reduction | Masters et réduction des science frames |
| 3. Inspect Frames | Qualité (ciel, PSF) ; exclusion de frames ; **HOPS-modified** : `quality_criteria.txt` et mise en évidence des ~10 % les plus dégradées |
| 4. Alignment | Alignement ; exclusion possible si détection d’étoiles échoue |
| 5. Photometry | Cible T1 + ≥ 2 comparateurs ; ouvertures ; RUN PHOTOMETRY |
| 6. Exoplanet Fitting | Choix de la courbe ; paramètres planète ; RUN TEST puis RUN FITTING |

Bonnes pratiques : calibrations brutes (pas seulement des masters préfabriqués) ; première image représentative ; comparateurs stables, de magnitude et couleur proches ; filtre cohérent avec l’acquisition.

## 5. Exports ExoClock / ETD / AAVSO

Après le fitting, le bouton **EXPORT FOR DATABASES (ExoClock / ETD / AAVSO)** ouvre une fenêtre de choix :

| Base | Usage typique |
|------|----------------|
| **ExoClock** | Suivi d’éphémérides (ARIEL / sol) — [exoclock.space](https://www.exoclock.space/) |
| **ETD** | Exoplanet Transit Database (VarAstro) — [var.astro.cz](https://var.astro.cz/fr/Exoplanets) ; gain caméra ; décalage mi-exposition |
| **AAVSO** | Rapport d’observateur ; **OBSCODE** obligatoire ; fichier `detrended_model.txt` ; sortie `HOPS_*_AAVSO_report.txt` |

Vérifiez toujours les règles de soumission du site cible avant dépôt.

## 6. Différences vs HOPS upstream

Par rapport à la distribution ExoWorlds Spies « stock », HOPS-modified / NPOAP apporte notamment :

- Installation et contrôle depuis le panneau Qt NPOAP (ZIP `hopsmodified.zip`, process séparé).
- Critères de qualité des frames (`quality_criteria.txt`, tri, surbrillance inspection).
- Enregistrement des masters dans le dossier de réduction.
- Photométrie : **OBJCTRA/OBJCTDEC**, Gaia DR3, libellé planète / ExoClock, autres planètes dans le FOV, indicateurs de variables, colonne SNR.
- Target Name SIMBAD allégé (sans suffixes « Host of: … »).
- Passbands Gaia NPOAP et option coefficients de transformation NPOAP.
- Robustesse chemins FITS absolus et retours utilisateur (timeouts, dialogues).

Le manuel officiel upstream (*hops33_manual_en.pdf*) reste la référence pour les captures d’écran génériques ; le présent document couvre le parcours **dans NPOAP**.

## 7. Dépannage rapide

| Symptôme | Piste |
|----------|--------|
| HOPS non installé | Utiliser **Installer / Réinstaller (ZIP)** ; vérifier `hops/__main__.py` |
| Échec de lancement | Vérifier `tkinter` dans `astroenv` ; lire le journal du panneau |
| Réduction bloquée à 0 % | Chemins FITS / répertoire de travail ; calibrations dans le même dossier |
| Plate solve / Gaia | Connexion réseau ; services externes |
| Journal fichier | `…/hops-master/runtime_logs/hops_runtime.log` (si présent) |

## 8. Crédits

- HOPS : **Angelos Tsiaras**, **Konstantinos Karpouzas** — MIT.
- HOPS-modified / intégration NPOAP : **J.P. Vignes**.
- Voir aussi `docs/ACKNOWLEDGEMENTS.md`.
