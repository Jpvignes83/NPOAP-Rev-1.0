# Manuel NPOAP Rev. 1.0

Source Markdown du PDF [`doc/NPOAP-MANUEL.pdf`](../doc/NPOAP-MANUEL.pdf). Interface produit : **Qt** (`main_qt.py` / `LANCER_NPOAP_QT_ASTROENV.bat`). Onglets actifs : `tabs_enabled.json`.

Manuel HOPS : [`doc/HOPS-MANUEL.pdf`](../doc/HOPS-MANUEL.pdf). Référence longue : `docs/MANUEL_UTILISATEUR.md`.

---

## Table des matières

1. [Présentation et lancement](#1-présentation-et-lancement)
2. [Activation des onglets](#2-activation-des-onglets)
3. [Accueil](#3-accueil)
4. [Observation de la Nuit](#4-observation-de-la-nuit)
5. [Contrôle NINA](#5-contrôle-nina)
6. [Réduction de Données](#6-réduction-de-données)
7. [Photométrie Exoplanètes](#7-photométrie-exoplanètes)
7bis. [Analyse LC (BEER)](#7bis-analyse-lc-beer--courbe-de-phase)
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

**NPOAP** assemble réduction CCD, astrométrie, photométrie (exoplanètes, astéroïdes, transitoires, variables), occultations, spectroscopie, catalogues et préparation de nuit.

- Shell : `gui_qt/main_window.py`. HOPS = process Tk externe (`gui_qt/hops_panel.py`).
- Install : `INSTALLER_NPOAP_AUTONOME_WINDOWS.bat` → Conda **`astroenv`** (Python 3.11).
- Lancer : `LANCER_NPOAP_QT_ASTROENV.bat` ou `python main_qt.py`.
- Config : `config.json` (ne pas committer). Profil utilisateur : `~/.npoap` (Windows : `C:\Users\<compte>\.npoap`).

Dans un projet d’images, NPOAP crée souvent `science/`, `output/`, `output/calibrated/`, `output/astrometry/`, etc.

---

## 2. Activation des onglets

| Clé `tabs_enabled.json` | Onglet UI |
|-------------------------|-----------|
| `home` | Accueil |
| `ephemerides` | Observation de la Nuit |
| `nina_control` | Contrôle NINA |
| `data_reduction` | Réduction de Données |
| `photometry_exoplanets` / `data_analysis` | Photométrie Exoplanètes |
| `beer` | Analyse LC (BEER / courbe de phase) |
| `asteroid_photometry` | Photométrie Astéroïdes |
| `occultations` | Occultation |
| `transient_photometry` | Photométrie Transitoires |
| `binary_stars` / `easy_lucky_imaging` / `variable_stars` | Sous-onglets **Étoiles** |
| `cluster_analysis` | Analyse d’amas |
| `spectroscopy` | Spectroscopie |
| `catalogues` | Catalogues |

Ordre : `gui_qt/tabs_loader.py` → `TAB_PLACEHOLDERS`.

---

## 3. Accueil

**Module** : `gui_qt/home_tab.py`.

### Panneaux

Matériel (focale, pixel, gain, saturation…), observatoire (lat/lon/alt/TZ), clé **Astrometry.net**, échelle pixel/focale, affiliations / bibliographie.

### Workflow détaillé

**Prérequis** : installation `astroenv` OK ; droits d’écriture sur le dossier NPOAP.

**Étapes**

1. Ouvrir **Accueil** au premier lancement.
2. Renseigner le **site** (coordonnées exactes → éphémérides, occultations, altitude).
3. Renseigner le **matériel** (focale, taille de pixel, binning → échelle "/px).
4. Saisir le **gain caméra** (e⁻/ADU) si connu (PTC ou constructeur) — utile HOPS / SNR / photométrie.
5. Enregistrer la **clé API Astrometry.net** (plate solve NOVA) :
   1. Créer un compte (ou se connecter) sur [nova.astrometry.net](https://nova.astrometry.net/).
   2. Ouvrir votre **profil** / page compte (lien du type *Dashboard* ou *My Profile* une fois connecté).
   3. Copier la **API key** affichée (chaîne alphanumérique).
   4. La coller dans le champ prévu sur l’onglet **Accueil** NPOAP, puis enregistrer.
6. Sauvegarder la config (`config.json`) — la clé y est stockée localement (ne pas la committer sur GitHub).

**Entrées** : valeurs manuelles / fichier `config.json` existant.  
**Sorties** : `config.json` mis à jour ; paramètres lus par les autres onglets.

**Enchaînement typique** : Accueil → Observation de la Nuit ou Réduction.

**Pièges**

- Coordonnées site fausses → altitudes / cartes occultation décalées.
- Gain absent ou ≤ 0 → SNR HOPS affiché « - » ; photométrie moins fiable.
- Clé API vide → échec plate solve NOVA (repli WSL/`solve-field` possible).

---

## 4. Observation de la Nuit

**Clé** : `ephemerides` — `gui_qt/night_observation/`.

### Panneaux

Catalogues ; Paramètres ; Transitoires Astro-COLIBRI ; Ajout manuel ; Objets observables (☑) ; Graphique d’altitude.

### Workflow détaillé

**Prérequis** : site renseigné (Accueil) ; réseau pour catalogues en ligne (ExoClock, NASA, MPC…).

**Étapes**

1. Choisir la **date / nuit** et les paramètres d’horizon.
2. Activer les **catalogues** voulus ; lancer le calcul d’éphémérides.
3. (Option) interroger **Astro-COLIBRI** pour les transitoires.
4. Ajouter au besoin un objet **manuel**.
5. Consulter le **graphique d’altitude** ; cocher les cibles à suivre.
6. Ouvrir les fiches détail si besoin.

**Entrées** : date, site, filtres catalogue, nom d’objet manuel.  
**Sorties** : liste d’objets (état ☑) consommée par **Contrôle NINA** ; éventuel export JSON séquence NINA selon build.

**Enchaînement** : Accueil → Observation de la Nuit → Contrôle NINA (et/ou Occultation).

**Pièges**

- Sans réseau, certaines sources (ExoClock `planets_json`, MPC) échouent — vérifier le journal.
- Objet coché mais sous l’horizon : inutile pour NINA.
- Confondre préfixe **[ExoClock]** / **[NASA]** : catalogues différents, paramètres parfois divergents.

---

## 5. Contrôle NINA

**Clé** : `nina_control` — `gui_qt/nina_control_tab.py`.

### Panneaux

Connexion HTTP ; Séquence depuis cibles ☑ ; Journal.

### Workflow détaillé

**Prérequis** : NINA démarré sur le PC télescope ; **API avancée HTTP** activée ; firewall OK ; cibles cochées dans Observation de la Nuit.

**Étapes**

1. Saisir hôte / port NINA ; **tester la connexion**.
2. Vérifier équipement (monture, caméra) côté NINA.
3. Option : **slew** / capture test.
4. Construire la **séquence** à partir des ☑ (filtres, poses selon UI).
5. Lancer ; suivre le **journal**.

**Entrées** : URL API ; liste des cibles cochées.  
**Sorties** : commandes NINA (slew, captures, séquence) ; logs dans le panneau.

**Enchaînement** : Observation de la Nuit → Contrôle NINA → (nuit) → Réduction le lendemain.

**Pièges**

- API non activée ou mauvais port → timeout.
- Aucune cible ☑ → séquence vide.
- NPOAP et NINA sur machines distinctes : utiliser l’IP LAN, pas seulement `localhost`.

---

## 6. Réduction de Données

**Clé** : `data_reduction` — sous-onglets **CCDProc** + **Détection SPDE**.

### 6.1 CCDProc — panneaux

Fichiers & Calibration ; Astrométrie ; Post-traitement ; Qualité ; Visualisation ; Édition ; PTC éventuel.

### Workflow CCDProc

**Prérequis** : jeux bias / dark / flat / science cohérents (température, binning) ; `reproject` pour alignement WCS ; clé API ou WSL+`solve-field` pour l’astrométrie.

**Étapes**

1. Choisir le **répertoire de travail** (images brutes) — NPOAP prépare `science/`, `output/`, …
2. Lancer la **calibration** → masters dans `output/` ; calibrées dans `output/calibrated/`.
3. (Option) **PTC** pour mesurer/enregistrer le gain dans `config.json` et l’en-tête `GAIN`.
4. **Plate solve** (NOVA → `output/astrometry/` ou solve local → WCS dans `science/`).
5. **Aligner (WCS)** si besoin → `science/aligned/`.
6. Empiler / post-traiter selon besoin ; contrôler la **qualité**.

**Entrées** : FITS bruts + calibrations.  
**Sorties** : `master_*.fits`, `output/calibrated/`, images WCS, `science/aligned/`.

**Enchaînement** : CCDProc → Photométrie (exo / astéroïdes / transitoires / variables).

**Pièges**

- Mélanger binning / filtres dans un même run.
- Astrométrie sur non calibrées → échecs / WCS médiocre.
- Oublier `reproject` → bouton alignement inopérant.
- Gain PTC non sauvé → incohérence SNR aval.

### 6.2 Détection SPDE

**Module** : `gui_qt/source_detection_tab.py` — pipeline `core/spde_pipeline.py` + `core/lca_analysis.py`.

### Résumé — Dai, Zhou & Cao (2023)

**Citation complète** : Dai, Z.-B., Zhou, H. & Cao, J. 2023, *Full-frame data reduction method: a data mining tool to detect the potential variations in optical photometry*, *Research in Astronomy and Astrophysics*, **23**, 055011. DOI [10.1088/1674-4527/acc29e](https://doi.org/10.1088/1674-4527/acc29e) ; arXiv:[2304.06207](https://arxiv.org/abs/2304.06207).

Les auteurs (Observatoires du Yunnan / CAS et Université du Yunnan) proposent une méthode de **réduction photométrique plein champ** pour valoriser les séries temporelles prises aux télescopes sol au sol de petit/moyen diamètre. La photométrie différentielle classique ne traite souvent qu’une cible + 1–2 comparateurs et **abandonne** le reste du champ : SPDE vise à **surveiller indifféremment toutes les étoiles** du FOV afin de détecter des variations dans des objets jugés « constants », à faible coût, en complément des grands surveys (Kepler, Gaia, CRTS, etc.) dont l’échantillonnage (~1–2 poses/jour) renseigne peu sur la variabilité à court terme.

**SPDE** (*Synchronous Photometry Data Extraction*) est un pipeline Python fondé sur l’écosystème **Astropy** (**ccdproc**, **photutils**/DAOPHOT, **astroquery**). Il enchaîne cinq étapes : (1) classification des images, (2) pré-traitement / calibration, (3) choix d’une image de référence (qualité, max. de sources), (4) appariement automatique malgré les dérives de pointage (triangles de repères / étoiles brillantes), (5) photométrie d’ouverture à anneau pour chaque source appariée, puis sélection des **meilleures** courbes différentielles. Le logiciel n’est pas conçu pour un survey robotisé massif, mais pour des séries de quelques heures typiques d’observations ciblées.

**LCA** (*Light Curve Analysis*) exploite ensuite les productions SPDE : séparation / démonstration des variations, marquage sur l’image de référence, et **cross-identification** (SIMBAD, catalogues VizieR multi-longueurs d’onde) pour préparer des analyses ultérieures. Les auteurs classent provisoirement les courbes suspectes en types **périodique**, **transitoire** et **particulière**.

**Résultats publiés** : deux séries sur des variables cataclysmiques — RX J2102.0+3359 (ARCSAT 0,5 m, ~158 poses) et Paloma J0524+4244 (Xinglong 0,85 m, ~182 poses) — ont produit respectivement **363** et **641** courbes optimales ; un croisement SIMBAD a retrouvé **23** objets connus ; LCA a signalé **32** courbes potentiellement variables (18 + 14). Les paramètres DAOPHOT (σ, FWHM, seuil) et la qualité de série (grades) conditionnent le succès du matching.

Dans NPOAP, l’onglet **Détection SPDE** reprend cette logique métier (SPDE + LCA) pour un usage interactif Qt après CCDProc.

### À quoi ça sert (dans NPOAP)

**SPDE** extrait **automatiquement** des courbes de lumière pour **toutes les étoiles détectées** dans une **série temporelle** d’images (plein champ), sans choisir manuellement T1 / comparateurs comme dans HOPS ou les onglets photométrie ciblée. Enchaînement interne typique (aligné sur Dai et al.) :

1. Classification / tri des images
2. Pré-traitement (calibration si demandée)
3. Choix d’une image de référence (qualité)
4. Appariement des étoiles entre poses (triangles de repères)
5. Photométrie d’ouverture à anneau pour chaque source

**LCA** enchaîne : analyse des courbes SPDE, séparation variables / constantes, recherche de périodicité, classification et rapport — **criblage** de variables dans le champ.

Ce n’est **pas** un substitut à HOPS (transits exoplanètes guidés) ni à STDPipe (transitoires par soustraction d’images) : c’est une chaîne **multi-étoiles / multi-époques** orientée survey de champ, fidèle à l’esprit de Dai et al. (2023).

### Quand l’utiliser

- Série FITS d’un **même champ** (même pointage, idéalement calibrée) pour produire un lot de courbes d’un coup.
- Recherche exploratoire d’**étoiles variables** ou d’objets variables candidats dans le FOV (avec LCA).
- Après **CCDProc** (calibration ± WCS), avant un suivi plus ciblé (Étoiles Variables / HOPS) sur les meilleurs candidats.

**Moins adapté si** : une seule image ; cible unique déjà connue (préférer HOPS / photométrie astéroïdes / variables VSX) ; besoin d’une soustraction science−référence (→ Transitoires / STDPipe).

### Workflow SPDE / LCA

**Prérequis** : `photutils` (et `ccdproc` pour la calib intégrée) ; dossier de FITS d’une série temporelle ; idéalement images déjà calibrées via CCDProc.

1. Sélectionner le **dossier FITS**.
2. Activer la **calibration optionnelle** seulement si les frames ne sont pas déjà réduites.
3. Régler les paramètres **SPDE** (σ, FWHM, seuil de détection, nombre d’étoiles brillantes pour le matching).
4. Régler **LCA** (seuil de variation, amplitude / périodes min–max).
5. Lancer la détection ; contrôler la liste de sources, les courbes et le rapport / classifications.

**Entrées** : série FITS (même champ).  
**Sorties** : table de sources, courbes de lumière, classifications LCA, rapport.

**Enchaînement** : CCDProc → **Détection SPDE** → (candidats) Étoiles Variables ou analyse manuelle.

**Pièges**

- Paramètres trop agressifs → fausses détections sur fond bruité.
- Champ ou rotation trop variable entre poses → échec du matching triangles.
- Mélanger plusieurs champs / filtres dans le même dossier.
- Attendre un fit de transit exoplanète : ce n’est pas le rôle de SPDE (passer par HOPS / ExTTV).

---

## 7. Photométrie Exoplanètes

**Clés** : `photometry_exoplanets` / `data_analysis` — `gui_qt/photometry_exoplanets_tab.py`.

### 7.1 Panneau HOPS (gauche)

Installer ZIP ; Lancer/Arrêter ; journal.

Pour le détail du flux HOPS (six étapes, exports ExoClock/ETD/AAVSO, différences HOPS-modified), **reportez-vous au manuel dédié** [`doc/HOPS-MANUEL.pdf`](../doc/HOPS-MANUEL.pdf).

### Workflow HOPS (depuis NPOAP)

**Prérequis** : `tkinter` dans `astroenv` ; `external_apps/hopsmodified.zip` ; FITS science+calib dans **un** dossier, préfixes distincts.

**Étapes**

1. **Installer / Réinstaller (ZIP)** si besoin.
2. **Lancer HOPS** (fenêtre Tk à côté).
3. Suivre les 6 étapes HOPS (Data & Target → Fitting) — voir manuel HOPS.
4. Exporter ExoClock / ETD / AAVSO depuis le fitting.
5. Arrêter HOPS depuis le panneau Qt.

**Entrées** : dossier FITS. **Sorties** : `REDUCED_DATA/`, `PHOTOMETRY/`, rapports export.

**Pièges** : chemins relatifs ; première frame mauvaise ; comparateurs variables ; filtre incohérent. Ne pas retirer `tkinter`.

### 7.2 ExTTV natif (droite)

Sous-onglets A→H : Satellite Data ; NASA/AAVSO ; Get Planet ; Prepare Data ; Transit Fitter ; Merger ; TTV ; Visualizer.

### Workflow ExTTV

**Prérequis** : paquets `lightkurve`, `batman`, `ultranest`, `ExoTETHyS`, `wotan` (selon profil) ; réseau MAST / catalogues.

**Étapes typiques**

1. **C. Get Planet** — récupérer paramètres (ExoClock / NASA), corriger si besoin.
2. **A. Satellite Data** — chercher / télécharger LC TESS–Kepler–K2.
3. (Alt.) **B. NASA / AAVSO** pour une LC locale ou autre source.
4. **D. Prepare Data** — découper les cycles de transit.
5. **E. Transit Fitter** — fit bayésien ; inspecter modèle / résidus.
6. **F/G/H** — fusion mid-times, TTV, visualisation.

**Entrées** : nom planète / LC CSV / produits MAST.  
**Sorties** : `output/exttv/` (raw, préparées, fits, TTV…).

**Enchaînement** : Get Planet → Satellite → Prepare → Fitter → TTV.

---

## 7bis. Analyse LC (BEER — courbe de phase)

**Onglet UI** : **Analyse LC**. **Clé** : `beer` — `gui_qt/beer_tab.py` + pipeline `core/beer_pipeline.py`.

Fit Fourier **Beaming + Ellipsoïdal + Réflexion** hors transit/occultation (Faigler & Mazeh ; continuum Loeb & Gaudi / Pfahl / Welsh).

### Workflow

1. Charger une LC CSV (`time, flux[, flux_err]`) ou télécharger Kepler/TESS via **lightkurve** (cible MAST).
2. **Éphémérides** : bouton **Acquérir paramètres** (ExoClock / NASA Archive / **exoplanet.eu**, code ExoPlanetPie) ou laisser **Auto-remplir à la requête MAST** coché — remplit Porb, Tc/T0, a/R★, Rp/R★, i, M★, R★, Mp/K si dispo (variantes de noms type ``KEPLER 76 b`` → ``Kepler-76 b``).
3. Ajuster si besoin ; garder le **detrend doux** avec masque transit + occultation (auto / wotan / poly).
4. **Lancer l’analyse BEER**.

### Livrables UI

- Amplitudes **A_b**, **A_e**, **A_r** (ppm) + SNR et **probabilités de détection**
- **Ag** effectif bande ≈ A_r / (Rp/a)² ; **Tb** jour/nuit (approx. corps noir)
- **Test Mp** : masse depuis beaming vs ellipsoïdal vs RV
- Graphiques phase OOT + composantes
- **Sauvegarder résultats…** → ``output/Beer/{nom_planet}/{nom_planet}-results.txt`` (ASCII)

**Pièges** : detrend trop agressif (sous-estime A_e/A_r) ; beaming ~ppm souvent marginal sur TESS seul ; Ag/Tb dépendent du modèle — toujours noter les hypothèses.

**Pièges**

- Nom planète ambigu (`TOI-216.01` vs espaces) → fallback NASA ou échec.
- Métallicité hors grille ExoTETHyS → warnings / repli automatique.
- Confondre parcours **FITS HOPS** et parcours **LC satellite** (deux chaînes distinctes).

---

## 8. Photométrie Astéroïdes

**Clé** : `asteroid_photometry` — sous-onglets Astrométrie | Photométrie | Publication.

### Workflow détaillé

**Prérequis** : images idéalement calibrées/WCS ; code observatoire MPC ; réseau pour éphémérides ; (option) WSL/GPU pour KBMOD ; packs de coefficients dans `.npoap/Coeftransformation/`.

**Étapes — Astrométrie**

1. Choisir le dossier FITS ; saisir ID astéroïde + code obs.
2. Récupérer **éphémérides** / trajectoire.
3. Placer **T1** (clic) ; lancer astrométrie rapide.
4. (Option) KBMOD pour objets faibles / trails.
5. Contrôler zero-aperture / table ; préparer ADES si besoin.

**Étapes — Photométrie**

1. Même dossier (synchro auto avec Astrométrie).
2. SET-UP + batch d’ouvertures.
3. Charger **coefficients de transformation** (priorité « Coefficient médian »).
4. Produire la **courbe** ; détrendage (Wōtan biweight/median si dispo).
5. Périodogramme Lomb-Scargle ; modèle Fourier ; option DAMIT en phase.

**Étapes — Publication**

1. Compléter métadonnées ALCDEF / S-ALCDEF.
2. Joindre / visualiser modèle DAMIT 3D si disponible.
3. Exporter les fichiers de soumission.

**Entrées** : FITS, ID MPC, coeffs.  
**Sorties** : positions, courbe LC, rapports ALCDEF, ADES.

**Enchaînement** : Réduction → Astrométrie → Photométrie → Publication.

**Pièges**

- Éphéméride sur le **mauvais** objet : les RA/Dec suivent le modèle même si T1 visuel est juste — préférer ancres manuelles si doute.
- Coeffs d’un autre filtre / autre paire caméra.
- Ouvrir Publication sans courbe prête.

---

## 9. Occultation

**Clé** : `occultations` — Prédictions SORA | PyMovie | Analyse SORA.

### Workflow détaillé

**Prérequis** : `sora-astro` ; site Accueil à jour ; (analyse) fichiers de flux / cordes ; PyMovie/PyOTE dans leur env si utilisés.

**Étapes — Prédictions**

1. Paramétrer étoile + corps / date.
2. Vérifier le **site**.
3. Lancer la prédiction SORA ; lire la table.
4. Afficher la **carte** ; ajuster options.
5. Exporter TXT et/ou séquence **SharpCap** `.scs`.

**Étapes — PyMovie** : suivre les liens / env Conda documentés ; réduire la vidéo d’occultation hors ou via outils IOTA.

**Étapes — Analyse** : charger lightcurve ; régler géométrie/temps et fenêtre de fit ; multi-cordes / OBJ + `fit_shape` si disponible ; lire résultats.

**Entrées** : cibles occultation, site, LC/cordes.  
**Sorties** : table prédiction, carte, `.scs`, résultats fit.

**Enchaînement** : Observation de la Nuit (contexte) → Prédictions → (nuit) → PyMovie → Analyse.

**Pièges** : site non sauvé ; carte sans `cartopy` ; API ETD absente n’empêche pas SORA local.

---

## 10. Photométrie Transitoires

**Clé** : `transient_photometry` — STDPipe+SN Ia | TNS | Astro-COLIBRI.

### Workflow STDPipe + SN Ia

**Prérequis** : image science (+ référence ou téléchargement Pan-STARRS/SDSS/DES) ; `stdpipe` ; pour SN Ia : `sncosmo`.

**Étapes**

1. Charger **science** ; obtenir **référence**.
2. **Soustraction** ; inspecter avant/après.
3. **Détection** de candidats.
4. **Photométrie** calibrée.
5. Bloc **SN Ia** : colonnes CSV, modèle SALT, redshift, extinction MW.

**Entrées** : FITS science/réf ou CSV photométrique.  
**Sorties** : candidats, courbes, fits SN.

### Workflow TNS / COLIBRI

1. Configurer User-Agent TNS (obligatoire côté TNS).
2. Rechercher par nom / coordonnées / dates.
3. Ouvrir les fiches détail.

**Pièges** : User-Agent TNS invalide → refus API ; soustraction sans WCS aligné → artefacts ; filtres Gaia sncosmo mal mappés au premier run (téléchargements SALT).

---

## 11. Étoiles

Onglet parent avec jusqu’à 3 sous-onglets.

### 11.1 Étoiles Binaires (PHOEBE)

**Prérequis** : `phoebe` installé (compilations MSVC possibles).

**Étapes** : vérifier statut → charger LC → périodogramme → bundle PHOEBE + calcul → sauver/charger modèle.

**Pièges** : import PHOEBE échoue si Build Tools absents ; sur-paramétrer le bundle sans bonnes priors.

### 11.2 Easy Lucky Imaging

**Sous-sous-onglets** : Lucky Imaging | Mesure | Binaires Laurent.

**Étapes Lucky** : BestOf (FWHM/SNR) → liste de travail → stacking ELI.  
**Mesure** : mesurer séparation sur stack.  
**Laurent** : critère Gaia DR3 ; export NINA éventuel.

**Pièges** : séries non centrées ; pixel scale faux (Accueil) → séparation angulaire fausse.

### 11.3 Étoiles Variables

**Prérequis** : FITS **astrométriés** ; réseau VizieR ; `photutils`.

**Étapes**

1. Choisir le répertoire FITS.
2. Requête **VSX** sur le FOV.
3. Sélectionner T1 + comparateurs Gaia ; photométrie d’ouvertures.
4. Courbes temps/phase ; export **AAVSO Extended**.

**Pièges** : images sans WCS ; comparateurs variables ; filtre AAVSO non renseigné.

---

## 12. Analyse d’amas

**Clé** : `cluster_analysis`.

### Workflow

**Prérequis** : catalogue membres (souvent via Catalogues / Gaia).

**Étapes** : charger données → régler paramètres CMD → choisir amas de **référence** (distance connue) → lire distance / âge estimés.

**Entrées** : table sources (couleurs, mag). **Sorties** : estimations + graphiques.

**Pièges** : contamination champ ; bande photométrique incohérente avec la référence.

---

## 13. Spectroscopie

**Clé** : `spectroscopy` — StarExtractor | Analyse spectres.

### Workflow

**Prérequis** : spectre 1D/2D selon outil ; StarExtractor opérationnel ; (avancé) Prospector/FSPS via install dédiée / WSL.

**Étapes StarExtractor** : préparer / extraire le spectre depuis l’image.  
**Analyse** : charger → lancer analyses disponibles → consulter infos → exporter → visualiser.

**Entrées** : FITS/spectrum files. **Sorties** : spectres traités, exports, figures.

**Pièges** : Prospector « PyPI » ≠ version astronomique GitHub ; FSPS sans gfortran → mode stub.

---

## 14. Catalogues

**Clé** : `catalogues` — Vizier | Gaia DR3 | MAST | Édition FITS | TESS.

### Workflows

- **Vizier / Gaia** : définir centre + rayon → extraire → sauver table pour amas / variables / binaires.
- **MAST** : paramètres mission → requête → téléchargements.
- **Édition FITS** : nettoyer / fusionner (TIME trié, colonnes homogènes).
- **TESS** : priors, normalisation LcTools → `.txt`, catalogues TESS EBS / exoplanètes.

**Enchaînement** : Catalogues → Analyse d’amas / Étoiles / ExTTV.

**Pièges** : rayon trop grand (timeout) ; fusion FITS de schémas incompatibles ; quotas MAST.

---

## 15. Parcours recommandés

| Objectif | Enchaînement |
|---------|--------------|
| Nuit exoplanète sol | Accueil → Observation → (NINA) → Réduction → HOPS → export bases |
| LC TESS/Kepler | Exoplanètes → Get Planet → Satellite → Prepare → Fitter |
| Astéroïde | Réduction → Astrométrie → Photométrie → Publication |
| Variable | Réduction (WCS) → Étoiles Variables → export AAVSO |
| Occultation | Accueil site → Occultation prédiction → SharpCap → Analyse |
| Transitoire | STDPipe (science/réf) → détection → (SN Ia / TNS) |

Toujours commencer par un **Accueil** cohérent (site, gain, API).

---

## 16. Documentation associée

| Fichier | Rôle |
|---------|------|
| `doc/NPOAP-MANUEL.pdf` | Ce manuel |
| `doc/HOPS-MANUEL.pdf` | HOPS modifié + officiel 3.3 FR |
| `README.md` / `README_INSTALLATION.md` | Install / lancement |
| `docs/MANUEL_UTILISATEUR.md` | Détail exhaustif |
| `docs/EXTTV_MODE_EMPLOI.md` | ExTTV |
| `docs/ACKNOWLEDGEMENTS.md` | Crédits |
| `tabs_enabled.json` | Onglets actifs |

Licence NPOAP : Apache 2.0. Tiers : licences propres.
