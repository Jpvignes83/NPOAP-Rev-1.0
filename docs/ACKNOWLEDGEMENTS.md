# Remerciements

NPOAP (*Night Photometry and Observation Analysis Platform*) s’appuie sur des bibliothèques, logiciels et services open-source de la communauté astronomique. Ce document regroupe les crédits, licences et citations utiles.

Manuels : [`doc/NPOAP-MANUEL.pdf`](../doc/NPOAP-MANUEL.pdf), [`doc/HOPS-MANUEL.pdf`](../doc/HOPS-MANUEL.pdf).  
Mode d’emploi ExTTV : [`EXTTV_MODE_EMPLOI.md`](EXTTV_MODE_EMPLOI.md).

---

## 1. NPOAP

- **Licence** : Apache License 2.0 (`LICENSE`).
- **Intégration HOPS-modified / documentation** : J.P. Vignes (`jeanpascal.vignes@gmail.com`).
- Interface produit : Qt (`main_qt.py`, PySide6) ; HOPS reste une UI Tk en processus externe.

---

## 2. HOPS et HOPS-modified

### HOPS (upstream)

- **Nom** : HOlomon Photometric Software.
- **Auteurs** : Angelos Tsiaras et Konstantinos Karpouzas.
- **Copyright** : © 2017–2020 Angelos Tsiaras — licence **MIT**.
- **Site** : [exoworldsspies.com/software](https://exoworldsspies.com/software).
- Chaîne : réduction FITS → inspection → alignement → photométrie → ajustement de transit ; exports **ExoClock**, **ETD** (VarAstro), **AAVSO**.

### HOPS-modified (NPOAP)

- Adaptations, correctifs et intégration Qt : **J.P. Vignes**.
- Archive : `external_apps/hopsmodified.zip` (v3.3.7 typique).
- Panneau : `gui_qt/hops_panel.py` (install ZIP, lancement `python -m hops`, journal).
- Manuel : [`doc/HOPS-MANUEL.pdf`](../doc/HOPS-MANUEL.pdf) (partie NPOAP + manuel officiel 3.3 traduit ; source EN : [hops33_manual_en.pdf](https://www.exoworldsspies.com/static/HOPS_manual/hops33_manual_en.pdf)).

---

## 3. ExTTV (exploration des TTV)

**ExTTV = exploration des TTV** (*Transit Timing Variations*). Panneau droit de l’onglet *Photométrie Exoplanètes* : chaîne **batman + UltraNest + ExoTETHyS** (+ **lightkurve** / MAST, **Wōtan**), catalogues **ExoClock** / **NASA Exoplanet Archive**, pour produire des mid-times et analyser les O − C. Backend : `core/exttv_pipeline.py` ; sorties : `output/exttv/`.

| Composant | Rôle | Citation / lien |
|-----------|------|-----------------|
| **batman-package** | Modèle de transit | Kreidberg (2015), *PASP*, 127, 1161 ; DOI [10.1086/683602](https://doi.org/10.1086/683602) |
| **UltraNest** | Nested sampling | Buchner (2021), *JOSS*, 6, 3001 |
| **ExoTETHyS** | Coefficients de limb-darkening | Morello et al. (2020), *AJ*, 159, 75 ; DOI [10.3847/1538-3881/ab63dc](https://doi.org/10.3847/1538-3881/ab63dc) |
| **lightkurve** | Courbes TESS / Kepler / K2 | ASCL:1812.013 |
| **Wōtan** | Détrendage | Hippke et al. (2019), *AJ*, 158, 143 ; DOI [10.3847/1538-3881/ab3984](https://doi.org/10.3847/1538-3881/ab3984) |
| **pylightcurve** | Modélisation LC (écosystème UCL) | [ucl-exoplanets/pylightcurve](https://github.com/ucl-exoplanets/pylightcurve) |

Base analytique des transits : Mandel & Agol (2002), *ApJ*, 580, L171 ; loi Claret-4 : Claret (2000), *A&A*, 363, 1081.

---

## 4. Détection SPDE / LCA

Pipeline plein champ (sous-onglet *Détection SPDE*) inspiré de :

**Dai, Z.-B., Zhou, H. & Cao, J.** 2023, *Full-frame data reduction method: a data mining tool to detect the potential variations in optical photometry*, *Research in Astronomy and Astrophysics*, **23**, 055011. DOI [10.1088/1674-4527/acc29e](https://doi.org/10.1088/1674-4527/acc29e) ; arXiv:[2304.06207](https://arxiv.org/abs/2304.06207).

Implémentation NPOAP : `core/spde_pipeline.py`, `core/lca_analysis.py` (Astropy, photutils, ccdproc, astroquery).

---

## 5. Bibliothèques Python

### Calcul et données

- **NumPy** — https://numpy.org/
- **SciPy** — https://scipy.org/
- **Pandas** — https://pandas.pydata.org/

### Astronomie (écosystème Astropy)

- **Astropy** — FITS, WCS, coordonnées — https://www.astropy.org/
- **photutils** — détection et photométrie d’ouverture — https://photutils.readthedocs.io/
- **astroquery** — VizieR, Gaia, VSX, Horizons, etc. — https://astroquery.readthedocs.io/
- **reproject** — alignement WCS (réduction, soustraction) — https://reproject.readthedocs.io/
- **specutils** / **synphot** — spectroscopie et photométrie synthétique

### Interface

- **PySide6** — shell Qt (`main_qt.py` / `LANCER_NPOAP_QT_ASTROENV.bat`)
- **pyqtgraph** — graphiques interactifs
- **tkinter** — HOPS (processus externe) et repli `main.py`
- **Matplotlib** — figures / exports
- **Cartopy** — cartes d’occultation (via SORA)

### Occultations

- **SORA** (`sora-astro`) — Rio Group — https://sora.readthedocs.io/
- **occultation-tools** (Michael Camilleri) — modèles SharpCap — https://github.com/labstercam/occultation-tools (BSD-3-Clause)

### Étoiles binaires et variables

- **PHOEBE2** — https://phoebe-project.org/

### Inférence et dynamiques

- **emcee** — MCMC / TTV
- **statsmodels** — statistiques
- **rebound** — N-body (Rein & Liu 2012 ; Rein & Spiegel 2015, *MNRAS*, 446, 1424) — `sim.cite()` pour la citation complète
- **UltraNest** — voir § ExTTV
- **dynesty** — nested sampling (Prospector) ; Speagle (2020), *MNRAS*, 493, 3132

### Transitoires

- **STDPipe** (Sergey Karpov) — https://stdpipe.readthedocs.io/ (MIT)
- **sncosmo** — SALT2/SALT3 (BSD)

### Spectroscopie / populations stellaires

- **Prospector** / **sedpy** (BD-J) — installer depuis GitHub (pas le paquet PyPI homonyme)
- **FSPS** (Charlie Conroy et al.) — https://github.com/cconroy20/fsps

### Utilitaires

- **Pillow**, **requests**, **reportlab** (génération des manuels PDF)

---

## 6. Services et catalogues

### Acquisition et astrométrie

- **NINA** — https://nighttime-imaging.eu/ — API HTTP (onglet Contrôle NINA) ; sequences flats/bias / PTC
- **Astrometry.net / NOVA** — https://nova.astrometry.net/
- **WSL** — astrometry locale, Prospector/FSPS, KBMOD selon profil

### Catalogues et éphémérides

- **Gaia DR3** (ESA)
- **VizieR / CDS**
- **VSX** et standards **AAVSO** (Extended File Format)
- **SB9**, **DEBCat**, **WDS**
- **MPC** (NEA, comètes, MPES)
- **JPL Horizons**
- **NASA Exoplanet Archive** (TAP `pscomppars`)
- **ExoClock** (`planets_json`, module `exoclock`) — https://www.exoclock.space/
- **ETD / VarAstro** — https://var.astro.cz/fr/Exoplanets
- **Exoplanet.eu**, **TESS EBS**
- **IRSA Dust** (E(B-V) / SFD) pour SN Ia

### Images de référence (transitoires)

- **Pan-STARRS**, **SDSS**, **DES**

---

## 7. Méthodes et références complémentaires

- **Photon Transfer Curve (PTC)** — caractérisation gain caméra ; Janesick, *Photon Transfer* (SPIE Press).
- **Zero-Aperture-Astrometry** (Ben Sharkey) — https://github.com/bensharkey/Zero-Aperture-Astrometry (GPL-3.0) ; adapté aux FITS dans Photométrie Astéroïdes.
- **REDUC** (BestOf, ELI, centroiding) — http://www.astrosurf.com/hfosaf/reduc/tutoriel.htm — Easy Lucky Imaging.
- **Farnocchia et al. (2022)** — *PSJ*, 3:156 ; DOI [10.3847/PSJ/ac7224](https://doi.org/10.3847/PSJ/ac7224) — astrométrie / timing.
- **Prša (2018)** — PHOEBE ; DOI 10.1088/978-0-7503-1287-5.
- **Laurent (2022)** — séparation linéaire / binaires physiques Gaia (*Étoiles Doubles* n°05).

---

## 8. Licences

NPOAP : **Apache 2.0**. Les composants tiers conservent leurs licences (MIT, BSD, GPL, etc.). Consulter les fichiers `LICENSE` / `COPYRIGHT` de chaque projet et les sites officiels.

---

## 9. Remerciements

Remerciements particuliers à :

- **Angelos Tsiaras** et **Konstantinos Karpouzas** (HOPS) ; **J.P. Vignes** (HOPS-modified / NPOAP)
- Communauté **Astropy** ; **Laura Kreidberg** (batman) ; **Johannes Buchner** (UltraNest) ; **UCL Exoplanets** (ExoTETHyS, pylightcurve) ; **Michael Hippke** (Wōtan) ; équipes **lightkurve** / Kepler–TESS GO Office
- **Zhi-Bin Dai**, **Hao Zhou** et **Jin Cao** (SPDE / LCA, 2023)
- **AAVSO** / **VSX** ; **ExoClock** ; **VarAstro / ETD** ; **NASA Exoplanet Archive** / IPAC ; **MPC**
- **Rio Group** (SORA) ; **Michael Camilleri** (occultation-tools) ; **Ben Sharkey** (zero-aperture)
- **Sergey Karpov** (STDPipe) ; **sncosmo** ; **PHOEBE** ; équipes **Prospector / sedpy / FSPS**
- La communauté astronomique open-source dans son ensemble

---

*NPOAP — Remerciements*
