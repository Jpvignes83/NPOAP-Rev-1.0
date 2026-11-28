# Manuel NPOAP Rev. 1.0

Source Markdown du PDF [`doc/NPOAP-MANUEL.pdf`](../doc/NPOAP-MANUEL.pdf). Interface produit : **Qt** (`main_qt.py` / `LANCER_NPOAP_QT_ASTROENV.bat`). Les onglets actifs sont pilotés par `tabs_enabled.json` (et, à défaut, `config/tabs_config.py`).

Manuel HOPS dédié : [`doc/HOPS-MANUEL.pdf`](../doc/HOPS-MANUEL.pdf). Guide utilisateur long : `docs/MANUEL_UTILISATEUR.md`.

---

## Table des matières

1. [Présentation et lancement](#1-présentation-et-lancement)
2. [Activation des onglets](#2-activation-des-onglets)
3. [Accueil](#3-accueil)
4. [Observation de la Nuit](#4-observation-de-la-nuit)
5. [Contrôle NINA](#5-contrôle-nina)
6. [Réduction de Données](#6-réduction-de-données)
7. [Photométrie Exoplanètes](#7-photométrie-exoplanètes)
8. [Photométrie Astéroïdes](#8-photométrie-astéroïdes)
9. [Occultation](#9-occultation)
10. [Photométrie Transitoires](#10-photométrie-transitoires)
11. [Étoiles](#11-étoiles)
12. [Analyse d’amas](#12-analyse-damas)
13. [Spectroscopie](#13-spectroscopie)
14. [Catalogues](#14-catalogues)
15. [Parcours recommandés](#15-parcours-recommandés)
16. [Documentation associée](#16-documentation-associée)

---

## 1. Présentation et lancement

**NPOAP** (*Night Photometry and Observation Analysis Platform*) assemble des outils Python d’astrophysique : réduction CCD, astrométrie, photométrie (exoplanètes, astéroïdes, transitoires, variables), occultations, spectroscopie, catalogues et observation de nuit.

- Shell Qt : `gui_qt/main_window.py` (QTabWidget).
- HOPS reste une UI **Tk** en processus externe (`gui_qt/hops_panel.py`).
- Installation : `INSTALLER_NPOAP_AUTONOME_WINDOWS.bat` / `INSTALLER_NPOAP_ASTROENV_WINDOWS.bat` → environnement Conda **`astroenv`** (Python 3.11).
- Lancement : `LANCER_NPOAP_QT_ASTROENV.bat` ou `python main_qt.py`.

Configuration locale typique : `config.json` (observatoire, matériel, clé Astrometry.net) — ne pas pousser sur GitHub.

---

## 2. Activation des onglets

Fichier racine **`tabs_enabled.json`** (prioritaire au build autonome). Clés booléennes, par exemple :

| Clé | Onglet UI |
|-----|-----------|
| `home` | Accueil (toujours monté) |
| `ephemerides` | Observation de la Nuit |
| `nina_control` | Contrôle NINA |
| `data_reduction` | Réduction de Données (+ sous-onglets) |
| `photometry_exoplanets` / `data_analysis` | Photométrie Exoplanètes |
| `asteroid_photometry` | Photométrie Astéroïdes |
| `occultations` | Occultation |
| `transient_photometry` | Photométrie Transitoires |
| `binary_stars` / `easy_lucky_imaging` / `variable_stars` | Sous-onglets de **Étoiles** |
| `cluster_analysis` | Analyse d’amas |
| `spectroscopy` | Spectroscopie |
| `catalogues` | Catalogues |

Ordre d’affichage : `gui_qt/tabs_loader.py` → `TAB_PLACEHOLDERS`. Les trois clés « étoiles » sont regroupées sous un onglet parent **Étoiles**.

---

## 3. Accueil

**Module** : `gui_qt/home_tab.py` — onglet **Accueil**.

### Rôle

Point d’entrée : identité de version, configuration observatoire / matériel, clé API Astrometry.net, affiliations / bibliographie, calculateur d’échelle de pixel.

### Panneaux principaux

- **Configuration du matériel** — diamètre, focale, capteur, binning, taille de pixel, gain (e⁻/ADU), read-noise, dark, limites linéarité / saturation.
- **Observatoire** — nom, latitude, longitude, altitude, fuseau (utilisé par Observation de la nuit, Occultations, etc.).
- **Clé API Astrometry.net** — enregistrement local pour le plate solve.
- **Échelle pixel vs focale** — graphique d’aide au dimensionnement.
- Affichages annexes : affiliations, articles / bibliographie selon `config.json`.

Les valeurs sont lues / écrites dans `config.json` à la racine du dépôt (ou du dossier d’installation).

---

## 4. Observation de la Nuit

**Clé** : `ephemerides` — **module** : `gui_qt/night_observation/` — libellé **Observation de la Nuit**.

### Rôle

Préparer la nuit : catalogues d’objets observables, paramètres de site / horizon, liste cochable, graphique d’altitude, lien vers NINA et occultations.

### Panneaux

1. **Catalogues** — sources d’éphémérides (ExoClock, NASA Exoplanet Archive, MPC, etc. selon build).
2. **Paramètres** — date, horizon, filtres d’affichage.
3. **Transitoires (Astro-COLIBRI)** — événements transitoires complémentaires.
4. **Ajouter un objet (manuel)** — saisie hors catalogue.
5. **Objets observables** — table avec cases à cocher (alimente Contrôle NINA).
6. **Graphique d’altitude** — évolution au cours de la nuit.

Dialogues de détails objet / Astro-COLIBRI disponibles depuis la liste.

---

## 5. Contrôle NINA

**Clé** : `nina_control` — **module** : `gui_qt/nina_control_tab.py`.

### Rôle

Piloter **NINA** (Nighttime Imaging 'N' Astronomy) via l’**API HTTP** avancée, en s’appuyant sur les cibles cochées dans Observation de la Nuit.

### Panneaux

- **Connexion NINA (HTTP)** — hôte, port, test de connexion, slew / capture de test.
- **Séquence (cibles ☑ Observation de la Nuit)** — construction / lancement de séquence multi-cibles / multi-filtres.
- **Journal** — messages d’exécution.

Prérequis : NINA installé et API avancée activée sur le PC télescope. L’onglet reçoit une référence vers `NightObservationTab` pour lire les cases cochées.

---

## 6. Réduction de Données

**Clé** : `data_reduction` — onglet parent avec **deux sous-onglets**.

### 6.1 CCDProc

**Module** : `gui_qt/data_reduction_tab.py`.

1. **Fichiers & Calibration** — bias / dark / flat / science, lancement de la réduction.
2. **Astrométrie (Plate Solving)** — NOVA / solve-field selon config et clé API.
3. **Post-Traitement** — alignement WCS, empilement, etc.
4. **Qualité des images** — métriques sur science ou calibrées.
5. **Visualisation** — aperçu des frames.
6. **Édition des images** — opérations ponctuelles sur FITS.

Peut inclure des outils PTC (Photon Transfer Curve) pour caractériser le gain caméra (lié à `config.json`).

### 6.2 Détection SPDE

**Module** : `gui_qt/source_detection_tab.py`.

1. **Sélection des fichiers**
2. **Calibration (optionnel)**
3. **Paramètres SPDE** — détection de sources
4. **Paramètres LCA** — analyse associée

---

## 7. Photométrie Exoplanètes

**Clés** : `photometry_exoplanets` (ou `data_analysis`) — **module** : `gui_qt/photometry_exoplanets_tab.py`.

Organisation en **deux colonnes** :

### 7.1 Panneau gauche — HOPS modifié

**Module** : `gui_qt/hops_panel.py`.

- Installer / Réinstaller depuis `external_apps/hopsmodified.zip`
- Lancer / Arrêter / Réinitialiser (processus Tk dédié)
- Journal stdout/stderr, statut de version
- Détail opérationnel : [`doc/HOPS-MANUEL.pdf`](../doc/HOPS-MANUEL.pdf)

### 7.2 Panneau droit — Workflow ExoPlanetPie natif

Sous-onglets du notebook :

| Sous-onglet | Contenu |
|-------------|---------|
| **A. Satellite Data** | Recherche / téléchargement TESS–Kepler–K2 via **lightkurve** / MAST |
| **B. NASA / AAVSO** | Sources complémentaires de courbes |
| **C. Get Planet** | Éphémérides et paramètres système (ExoClock / NASA), édition |
| **D. Prepare Data** | Chargement LC, découpage par cycles de transit |
| **E. Transit Fitter** | Ajustement **batman + ultranest** (+ ExoTETHyS / wotan selon chaîne), résultats et résidus |
| **F. Transit Merger** | Fusion de mid-times (stub / évolution phase 3b) |
| **G. TTV** | Analyse O–C / TTV |
| **H. Visualizer** | Relecture résultats, périodogrammes / marqueurs |

Sorties typiques sous `output/exoplanetpie/`. Mode d’emploi détaillé : `docs/EXOPLANETPIE_MODE_EMPLOI.md`.

---

## 8. Photométrie Astéroïdes

**Clé** : `asteroid_photometry` — **module** : `gui_qt/asteroid_photometry/`.

### 8.1 Astrométrie

- Dossier FITS, cible / code observatoire
- Éphémérides / trajectoire
- Position **T1** (clic image)
- Astrométrie rapide (`core.fast_astrometry`), options **KBMOD** (WSL/GPU) via dialogue dédié
- Tableau zero-aperture / exports ADES selon build

### 8.2 Photométrie

- Dossier d’observation synchronisé avec l’astrométrie
- SET-UP + batch
- Coefficients de transformation (packs `.npoap/Coeftransformation/`)
- Photométrie → courbe de lumière
- Espace analyse LC : détrendage (**Wōtan** si installé), Lomb-Scargle, modèles Fourier / cosinus, surimpression DAMIT

### 8.3 Publication

- Métadonnées rapport / commentaires **ALCDEF** / S-ALCDEF
- Modèle de forme **DAMIT 3D** (viewer)

---

## 9. Occultation

**Clé** : `occultations` — **module** : `gui_qt/occultations_tab.py` (+ `occultations_chords_panel.py`).

### Sous-onglets

1. **SORA — Prédictions** — paramètres de prédiction, site ( Accueil / config ), résultat tabulaire, carte d’occultation et options, exports (TXT, SharpCap `.scs`).
2. **Photométrie PyMovie** — liens / environnement Conda pour **PyMovie** et **PyOTE** (IOTA).
3. **Analyse SORA** — lightcurve, géométrie / temps, fenêtre de fit, résultats ; panneau cordes / modèle OBJ + `fit_shape` pour analyses multi-cordes.

L’onglet peut récupérer le contexte site depuis Observation de la Nuit.

---

## 10. Photométrie Transitoires

**Clé** : `transient_photometry` — **module** : `gui_qt/transient_photometry/`.

### Sous-onglets

1. **STDPipe + SN Ia**
   - Image science / référence
   - Soustraction d’images
   - Détection de transitoires
   - Photométrie calibrée
   - Bloc **SN Ia** (**sncosmo** SALT2/SALT3, extinction MW)
2. **TNS** — configuration User-Agent API, recherche d’objets TNS.
3. **Astro-COLIBRI** — configuration, recherche par dates, résultats / détails.

---

## 11. Étoiles

Onglet parent **Étoiles** regroupant jusqu’à trois sous-onglets selon `tabs_enabled.json`.

### 11.1 Étoiles Binaires

**Clé** : `binary_stars` — `gui_qt/stars/binary_stars_tab.py`.

1. Statut / dépendances (**PHOEBE2**)
2. Charger des données
3. Périodogramme
4. Bundle PHOEBE + calcul
5. Sauvegarder / Charger

### 11.2 Easy Lucky Imaging

**Clé** : `easy_lucky_imaging` — `gui_qt/stars/easy_lucky_imaging_tab.py`.

Sous-sous-onglets :

- **Lucky Imaging** — BestOf, liste de travail, stacking ELI (esprit REDUC)
- **Mesure** — séparation de couples
- **Binaires Laurent** — critère de séparation linéaire Gaia DR3 ; export éventuel vers NINA

### 11.3 Étoiles Variables

**Clé** : `variable_stars` — `gui_qt/stars/variable_stars_tab.py`.

1. Répertoire FITS (série astrométriée)
2. **VSX** dans le FOV (VizieR)
3. Photométrie (T1 + comparateurs Gaia), courbes, export **AAVSO Extended File Format**

---

## 12. Analyse d’amas

**Clé** : `cluster_analysis` — `gui_qt/cluster_analysis_tab.py`.

- **Données et paramètres** — catalogue / sélection pour diagramme couleur-magnitude
- **Amas de référence** — distance connue pour ancrage
- **Résultats** — estimation distance / âge (Gaia)

---

## 13. Spectroscopie

**Clé** : `spectroscopy` — `gui_qt/spectroscopy_tab.py`.

### Sous-onglets

1. **StarExtractor** — extraction / préparation (panneau `star_extractor_panel`)
2. **Analyse spectres**
   - Statut
   - Charger un spectre
   - Analyse (outils **specutils** / chaînes Prospector selon installation)
   - Informations
   - Export
   - Visualisation du spectre

---

## 14. Catalogues

**Clé** : `catalogues` — `gui_qt/catalogues_tab.py`.

### Sous-onglets

| Sous-onglet | Usage |
|-------------|--------|
| **Vizier** | Extraction circulaire de catalogues CDS |
| **Gaia DR3** | Extraction archive ESA / paramètres |
| **MAST** | Accès archives MAST |
| **Édition FITS** | Nettoyage / fusion de FITS (TIME trié, etc.) |
| **TESS** | Priors catalogues, normalisation LcTools → `.txt`, outils TESS EBS / exoplanètes selon panneaux |

---

## 15. Parcours recommandés

1. **Accueil** — renseigner observatoire, matériel, clé Astrometry.net.
2. **Réduction de Données → CCDProc** — calibrer et résoudre le champ.
3. Selon la science :
   - Exoplanètes FITS → **Photométrie Exoplanètes** (HOPS) ; courbes satellitaires → ExoPlanetPie.
   - Astéroïdes → **Photométrie Astéroïdes**.
   - Transitoires → **Photométrie Transitoires**.
   - Variables / binaires → **Étoiles**.
4. **Observation de la Nuit** + **Contrôle NINA** pour la conduite d’acquisition.
5. **Occultation** pour les prédictions / analyses SORA.

Profil utilisateur local : dossier `~/.npoap` (sous Windows : `C:\Users\<compte>\.npoap`) pour caches et coefficients.

---

## 16. Documentation associée

| Fichier | Rôle |
|---------|------|
| `doc/NPOAP-MANUEL.pdf` | Ce manuel (PDF) |
| `doc/HOPS-MANUEL.pdf` | HOPS modifié + manuel officiel 3.3 FR |
| `README.md` / `README_INSTALLATION.md` | Installation et démarrage |
| `docs/MANUEL_UTILISATEUR.md` | Manuel utilisateur exhaustif |
| `docs/MANUEL_INSTALLATION.md` | Installation détaillée |
| `docs/EXOPLANETPIE_MODE_EMPLOI.md` | Workflow ExoPlanetPie |
| `docs/ACKNOWLEDGEMENTS.md` | Crédits et citations |
| `tabs_enabled.json` | Activation des onglets |

Licence NPOAP : Apache 2.0. Outils tiers : licences propres (voir remerciements).
