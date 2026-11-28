# Manuel HOPS — NPOAP Rev. 1.0

Document fusionné : **partie NPOAP / HOPS-modified**, puis **manuel utilisateur officiel HOPS 3.3** traduit en français.

- PDF : [`doc/HOPS-MANUEL.pdf`](../doc/HOPS-MANUEL.pdf)
- Source upstream (anglais) : [hops33_manual_en.pdf](https://www.exoworldsspies.com/static/HOPS_manual/hops33_manual_en.pdf) (v3.3.3)
- Auteurs HOPS : Angelos Tsiaras & Konstantinos Karpouzas (MIT)
- HOPS-modified / intégration NPOAP : J.P. Vignes

---

## Table des matières

### Partie A — HOPS modifié dans NPOAP

1. [Présentation](#a1-présentation)
2. [Prérequis NPOAP](#a2-prérequis-npoap)
3. [Lancement depuis NPOAP](#a3-lancement-depuis-npoap)
4. [Flux photométrie (vue d’ensemble)](#a4-flux-photométrie-vue-densemble)
5. [Exports ExoClock / ETD / AAVSO](#a5-exports-exoclock--etd--aavso)
6. [Différences vs HOPS upstream](#a6-différences-vs-hops-upstream)
7. [Dépannage rapide](#a7-dépannage-rapide)
8. [Crédits (partie A)](#a8-crédits-partie-a)

### Partie B — Manuel officiel HOPS 3.3 (traduction FR)

1. [Prérequis](#b1-prérequis)
2. [Installation de Python](#b2-installation-de-python)
3. [Installation de HOPS (standalone)](#b3-installation-de-hops-standalone)
4. [Avant de lancer HOPS](#b4-avant-de-lancer-hops)
5. [Fenêtre principale — les six étapes](#b5-fenêtre-principale--les-six-étapes)
6. [Étape 1 — Données et cible](#b6-étape-1--données-et-cible)
7. [Étape 2 — Réduction](#b7-étape-2--réduction)
8. [Étape 3 — Inspection des images](#b8-étape-3--inspection-des-images)
9. [Étape 4 — Alignement](#b9-étape-4--alignement)
10. [Étape 5 — Photométrie](#b10-étape-5--photométrie)
11. [Étape 6 — Ajustement de transit](#b11-étape-6--ajustement-de-transit)
12. [Profil utilisateur](#b12-profil-utilisateur)
13. [Note de traduction](#b13-note-de-traduction)

---

# Partie A — HOPS modifié dans NPOAP

## A.1 Présentation

**HOPS** (*HOlomon Photometric Software*) est une chaîne de photométrie pour les observations de transits d’exoplanètes : réduction FITS, inspection, alignement, photométrie d’ouverture, ajustement de transit et export vers bases de données.

- **Auteurs d’origine** : Angelos Tsiaras et Konstantinos Karpouzas (licence MIT).
- **Upstream** : [exoworldsspies.com/software](https://exoworldsspies.com/software).
- **HOPS-modified** : version adaptée et intégrée à NPOAP par **J.P. Vignes** (`jeanpascal.vignes@gmail.com`), livrée en `external_apps/hopsmodified.zip` (v3.3.7 typique).

Dans NPOAP Rev. 1.0, HOPS n’est **pas** embarqué dans le process Qt : l’UI reste **Tk**, contrôlée depuis le panneau `gui_qt/hops_panel.py`.

La **partie B** de ce manuel reprend le contenu du manuel officiel v3.3.3, traduit en français. La partie A décrit uniquement le parcours et les extensions **dans NPOAP**.

## A.2 Prérequis NPOAP

- Environnement Conda **`astroenv`** (Python 3.11) déjà installé pour NPOAP.
- **tkinter** / Tcl-Tk présents dans `astroenv` (vérifiés par l’installateur autonome).
- Archive `external_apps/hopsmodified.zip` (ou ZIP HOPS-modified sélectionné à l’installation).
- Connexion réseau utile pour plate solve, Gaia / ExoClock et catalogues.
- Données : images **science + calibrations brutes** (bias, darks, flats) dans **un même dossier**, sans sous-dossiers, avec préfixes de noms distincts.

## A.3 Lancement depuis NPOAP

1. Démarrer NPOAP Qt : `LANCER_NPOAP_QT_ASTROENV.bat` ou `python main_qt.py`.
2. Ouvrir l’onglet **Photométrie Exoplanètes**.
3. Panneau **HOPS modifié** (colonne gauche) :
   - **Installer / Réinstaller (ZIP)** — déploie vers `external_apps/hops/hops-master` (ou chemin *lite* équivalent).
   - **Lancer HOPS** — exécute `python -m hops` dans un `QProcess` dédié.
   - **Arrêter** / **Réinitialiser** / **Ouvrir dossier HOPS** / journal stdout-stderr.

Le statut affiche la version lue dans `hops/__init__.py` et l’état (prêt / en cours).

## A.4 Flux photométrie (vue d’ensemble)

| Étape | Rôle |
|-------|------|
| 1. Data & Target | Répertoire de travail, mots-clés FITS, cible (header / SIMBAD / RA-Dec), observateur |
| 2. Reduction | Masters et réduction des science frames |
| 3. Inspect Frames | Qualité (ciel, PSF) ; exclusion de frames ; **HOPS-modified** : `quality_criteria.txt` et mise en évidence des ~10 % les plus dégradées |
| 4. Alignment | Alignement ; exclusion possible si détection d’étoiles échoue |
| 5. Photometry | Cible T1 + ≥ 2 comparateurs ; ouvertures ; RUN PHOTOMETRY |
| 6. Exoplanet Fitting | Choix de la courbe ; paramètres planète ; RUN TEST puis RUN FITTING |

Bonnes pratiques : calibrations brutes (pas seulement des masters préfabriqués) ; première image représentative ; comparateurs stables, de magnitude et couleur proches ; filtre cohérent avec l’acquisition. Détail des étapes : **partie B**.

## A.5 Exports ExoClock / ETD / AAVSO

Après le fitting, le bouton **EXPORT FOR DATABASES (ExoClock / ETD / AAVSO)** ouvre une fenêtre de choix :

| Base | Usage typique |
|------|----------------|
| **ExoClock** | Suivi d’éphémérides (ARIEL / sol) — [exoclock.space](https://www.exoclock.space/) |
| **ETD** | Exoplanet Transit Database (VarAstro) — [var.astro.cz](https://var.astro.cz/fr/Exoplanets) ; gain caméra ; décalage mi-exposition |
| **AAVSO** | Rapport d’observateur ; **OBSCODE** obligatoire ; fichier `detrended_model.txt` ; sortie `HOPS_*_AAVSO_report.txt` |

Vérifiez toujours les règles de soumission du site cible avant dépôt.

## A.6 Différences vs HOPS upstream

Par rapport à la distribution ExoWorlds Spies « stock », HOPS-modified / NPOAP apporte notamment :

- Installation et contrôle depuis le panneau Qt NPOAP (ZIP `hopsmodified.zip`, process séparé).
- Critères de qualité des frames (`quality_criteria.txt`, tri, surbrillance inspection).
- Enregistrement des masters dans le dossier de réduction.
- Photométrie : **OBJCTRA/OBJCTDEC**, Gaia DR3, libellé planète / ExoClock, autres planètes dans le FOV, indicateurs de variables, colonne SNR.
- Target Name SIMBAD allégé (sans suffixes « Host of: … »).
- Passbands Gaia NPOAP et option coefficients de transformation NPOAP.
- Robustesse chemins FITS absolus et retours utilisateur (timeouts, dialogues).
- Exports étendus **ExoClock / ETD / AAVSO** (au-delà du seul export ExoClock du manuel officiel).

Les captures d’écran du manuel officiel (partie B) restent valides pour l’UI Tk de HOPS ; le panneau Qt NPOAP n’embarque pas cette UI.

## A.7 Dépannage rapide

| Symptôme | Piste |
|----------|--------|
| HOPS non installé | Utiliser **Installer / Réinstaller (ZIP)** ; vérifier `hops/__main__.py` |
| Échec de lancement | Vérifier `tkinter` dans `astroenv` ; lire le journal du panneau |
| Réduction bloquée à 0 % | Chemins FITS / répertoire de travail ; calibrations dans le même dossier |
| Plate solve / Gaia | Connexion réseau ; services externes |
| Journal fichier | `…/hops-master/runtime_logs/hops_runtime.log` (si présent) |

## A.8 Crédits (partie A)

- HOPS : **Angelos Tsiaras**, **Konstantinos Karpouzas** — MIT.
- HOPS-modified / intégration NPOAP : **J.P. Vignes**.
- Voir aussi `docs/ACKNOWLEDGEMENTS.md`.

---

# Partie B — Manuel officiel HOPS 3.3 (traduction française)

Traduction fidèle du *USER MANUAL* HOPS **v3.3.3** (ExoWorlds Spies). Les libellés de boutons et menus sont souvent laissés en anglais, comme dans l’interface.

**HOPS — HOlomon Photometric Software — v3.3.3 — Manuel utilisateur**

## B.1 Prérequis

Pour exécuter HOPS sur votre ordinateur :

- Windows, macOS ou Linux
- Au moins **4 Go** de RAM disponible
- Au moins **4 Go** d’espace disque libre
- **Python 3.7** ou plus récent (**3.8+** recommandé)

Si Python n’est pas encore installé, suivez la section suivante. Sinon, passez à l’installation de HOPS.

> Sous NPOAP, Python est fourni par l’environnement **`astroenv`** : vous n’avez en général **pas** besoin d’installer Anaconda séparément pour HOPS.

## B.2 Installation de Python

### Via Anaconda (recommandé dans le manuel officiel)

1. Télécharger Python / Anaconda depuis [anaconda.com/products/individual](https://www.anaconda.com/products/individual#download-section).
2. Choisir la version adaptée à votre système et suivre l’installateur.
3. Sous Windows : ajouter Python aux variables système ; installer de préférence « pour vous uniquement ».

**Vérification (Windows)** — ouvrir une invite de commandes et taper `python` : vous devez entrer dans un interpréteur (ex. `Python 3.8.5 ... Anaconda`). Commandes utiles : `python --version`, `conda --version`, `conda list`. Si la commande n’est pas reconnue, fermer l’invite, ajouter Python au `PATH`, puis recommencer.

### Via python.org (alternative)

Télécharger depuis [python.org/downloads](https://www.python.org/downloads/) une version en maintenance « security », de préférence l’installateur Windows 64-bit. Utiliser *Install Now* ou *Custom installation* selon le besoin.

## B.3 Installation de HOPS (standalone)

Procédure **upstream** (hors NPOAP) :

1. Visiter [exoworldsspies.com/en/software](https://www.exoworldsspies.com/en/software/).
2. Télécharger la dernière version ; décompresser `hops-master.zip`.
3. Double-cliquer sur l’installateur adapté à l’OS.
4. Un fichier / raccourci nommé `hops` apparaît sur le bureau ; double-cliquer pour démarrer.

**Problème connu (macOS Mojave 10.14.6)** : Tkinter (backend GUI de HOPS) peut provoquer une déconnexion de session. Solution : passer à Catalina, ou rétrograder Python en 3.7.0.

> Sous NPOAP, préférer **Installer / Réinstaller (ZIP)** dans le panneau HOPS (partie A) plutôt que ce raccourci bureau.

## B.4 Avant de lancer HOPS

### Sécuriser les frames de calibration

- Même température caméra, binning et sous-fenêtre que les images science.
- Au moins **cinq bias** (exposition nulle, obturateur / cache) sans lumière parasite.
- Au moins **cinq darks** (même temps de pose que la science, cache) sans lumière parasite.
- Au moins **cinq flats** (surface uniformément éclairée, comptes ≈ **2/3** du plein puits) ; en flat de ciel, aucune étoile visible.
- **Ne pas** prétraiter (ne pas créer de masters à l’avance) : HOPS construit les masters et les applique.

### Organiser les données

- Toutes les images science et calibration dans **un seul dossier**, **sans sous-dossiers**.
- Identifiants de noms distincts, par exemple :
  - science : `WASP-10b-001.fits`, …
  - bias : `bias-001.fits`, …
  - dark : `dark-001.fits`, …
  - flat : `flat-001.fits`, …
- Chaque catégorie doit avoir un préfixe clairement différent.
- Données d’entraînement possibles : [exoworldsspies.com/en/observers](https://www.exoworldsspies.com/en/observers/).

## B.5 Fenêtre principale — les six étapes

La fenêtre de contrôle principale propose **six étapes** d’analyse. Les étapes **1, 2, 4 et 5** sont **obligatoires**. Accès rapide au manuel utilisateur et personnalisation de paramètres pour vos données.

## B.6 Étape 1 — Données et cible

Commencer par **STEP 1: Select Data & Target**.

### Répertoire et identifiants

- **Select Directory** : dossier contenant toutes vos images (exemple du manuel : WASP-10b).
- Vérifier ensuite **Name identifiers** et **Header information**.
- **Show files** ouvre la liste des fichiers. Impossible de continuer avec **0** fichier d’observation.
- Pour changer l’identifiant automatique, saisir le vôtre. Le message **OK** apparaît lorsque l’identifiant correspond aux fichiers listés.

### Conseils sur les calibrations

Il est recommandé de ne pas avancer sans frames de calibration, sauf cas particuliers :

- Données **déjà entièrement réduites** par l’observatoire → possible sans bias/dark/flat.
- Données déjà **corrigées du bias** → possible sans bias.
- Données déjà **corrigées bias + dark** → possible sans bias ni dark.

**Ne pas continuer** si :

- données brutes + dark + flat **sans** bias (images réduites déformées) ;
- données brutes + flat seuls (flats non corrigés bias/dark problématique).

### Informations d’en-tête

- **Show header** affiche l’en-tête FITS. Le message **OK** doit apparaître partout pour continuer.
- Vérifier / saisir les mots-clés : temps d’exposition, date, heure (liste des mots-clés d’en-tête).
- Menu **Time-stamp** : l’heure du header est souvent le **début** d’exposition — vérifier le cas de votre instrument.
- Menu **Filter** : sélectionner le filtre réellement utilisé.

### Choix de la cible

Bouton **Select/Change target** — trois options :

1. Disponible si RA/Dec sont dans l’en-tête des images.
2. Disponible avec connexion Internet : coordonnées **SIMBAD** à partir du nom de cible.
3. Toujours disponible : saisir RA/Dec au format `+hh:mm:ss ±dd:mm:ss`.

### Lieu et observateur (optionnel)

- Lieu : LAT/LONG du header ou saisie manuelle.
- Observateur : nom, observatoire, télescope, caméra — non requis pour l’analyse, mais imprimés sur l’image des résultats finaux.

Ensuite : **Save options & proceed** (étape 2) ou **Save options & return to main menu**.

## B.7 Étape 2 — Réduction

Le processus démarre **automatiquement** après l’étape 1. Attendre la fin de la réduction (peut être long). À la fin, passage automatique à l’étape 3.

- **Show all frames** : affiche toutes les images (inspection visuelle) mais **ralentit** le traitement.
- **Stop reduction & return to main menu** : interrompt et revient au menu.

## B.8 Étape 3 — Inspection des images

Étape **non obligatoire**, mais utile pour filtrer les images défectueuses (nuages / crépuscule → SKY élevé ; problèmes de pointage → PSF élevée).

- Double-cliquer un point des graphiques SKY ou PSF pour visualiser l’image (flèche rouge).
- Contraste, zoom, déplacement, flip, miroir, négatif, réinitialisation disponibles.
- La **première image** est critique pour les étapes suivantes : vérifier surexposition et tracking représentatifs de la nuit.
- **EXCLUDE** / **INCLUDE** pour la frame sélectionnée ; exclusion groupée via zoom + **EXCLUDE** pour toutes les frames du graphe SKY ou PSF.
- Sur le graphe PSF, un seuil ~**2,5** est souvent adapté comme limite haute.
- **RETURN TO MAIN MENU** : progres non sauvegardé. **SAVE OPTIONS & PROCEED** : sauvegarde et passage à l’étape 4.

> HOPS-modified ajoute `quality_criteria.txt` et met en évidence les ~10 % de frames les plus dégradées (partie A).

## B.9 Étape 4 — Alignement

Démarre automatiquement après l’étape 3.

- **STOP ALIGNMENT & RETURN TO MAIN MENU** pour interrompre.
- Si les étoiles ne sont pas détectées : **YES** si l’image est défectueuse ; **NO** si elle est seulement décalée / retournée.

## B.10 Étape 5 — Photométrie

### Sélection de la cible

- Bouton de résolution automatique de la cible, ou **Check SIMBAD** pour une recherche manuelle.
- Contrastes / flip / miroir pour faciliter le choix des comparateurs.
- Dans le tableau de droite, l’option **Target** configure les données photométriques de la cible. Double-cliquer les étoiles sur l’image pour les identifier.

### Étoiles de comparaison

- Choisir des étoiles **dans le carré rouge** (FOV utile constant).
- En jaune : étoiles de flux similaire.
- Au moins **deux** comparateurs pour continuer.
- Critères : ouverture, **Gbp−Grp**, HWHM proches de la cible.
- Règles générales : proximité, magnitude et couleur similaires, **stabilité** (non variables — SIMBAD, AAVSO, ou inspection des courbes). Si aucun bon comparateur n’existe, poursuivre avec des étoiles sous-optimales (très faibles ou très brillantes).
- En cas d’erreur de sélection, zoomer et réessayer.

### Rayon d’ouverture et réglages avancés

- L’ouverture doit enfermer l’étoile sans voisines ; ajuster le contraste.
- Option : faire varier l’ouverture proportionnellement aux variations de PSF.
- Option : centrer l’ouverture sur le centre géométrique plutôt que le pic PSF (asymétries fortes).

### Lancement et inspection des courbes

- **CLEAR** pour ne garder que les meilleurs comparateurs.
- **RUN PHOTOMETRY** pour lancer ; possibilité d’arrêter et revenir à la sélection.
- Les courbes permettent de détecter un comparateur nuisible (cases à cocher pour activer/désactiver). Toujours ≥ 2 comparateurs actifs.
- Courbe cible = cible / somme des comparateurs ; courbe d’un comparateur = ce comparateur / somme des autres.
- Une étoile **variable** apparaît souvent **anti-corrélée** aux autres courbes (y compris la cible).
- **SAVE RESULTS** autant que nécessaire pour différents scénarios.
- Menu **Load options from previous runs** pour recharger un travail sauvegardé, puis passer au fitting.

## B.11 Étape 6 — Ajustement de transit

### Fichier et paramètres

- Choisir le fichier de photométrie : **APERTURE** ou **GAUSS (PSF)**.
- Paramètres planète : catalogue intégré (~400 exoplanètes, non exhaustif) selon les coordonnées ; sinon **Enter param. Manually**.
- **RUN TEST** pour l’aperçu.

### Aperçu (RUN TEST)

- Données détrenduées (terme quadratique).
- Modèle rouge = meilleur ajustement sur les données (pas encore MCMC).
- Modèle cyan = modèle attendu selon les paramètres fournis.
- Résidus + diagnostics **STD** et **AutoCorr** (plus petits = meilleur).

**Évaluer avant RUN FITTING** : profondeur de transit cohérente avec le modèle attendu ; sinon revenir à la photométrie (autres comparateurs) ou à la réduction (flats). Changer de comparateurs peut fortement modifier le résultat (effets d’airmass / types spectraux). Bonnes pratiques : bons flats ; observer longtemps avant/après le transit ; rester dans la réponse linéaire de la caméra.

### MCMC

- HOPS utilise un ajustement **MCMC** par petits pas.
- **MCMC iterations** : défaut 5000 ; monter à 10000 si courbe très bruitée.
- **MCMC burn-in** : défaut 1000 (pas initiaux ignorés) ; augmenter avec les itérations, sans dépasser le nombre d’itérations.
- Puis **RUN FITTING**.

Boutons typiques : retour menu sans sauver ; aperçu ; fitting ; sauver et retour photométrie / menu principal.

### Sorties

Pendant le fitting, une fenêtre de progression s’affiche ; un message indique le dossier de résultats.

Dans le répertoire de données initial, HOPS crée notamment :

- `log.yaml`, `all_frames.pickle`, `all_stars.pickle` — fichiers de support (**ne pas supprimer**)
- `REDUCED_DATA` — données réduites (**ne pas supprimer ni annoter** ; retravailler depuis le brut si besoin)
- `PHOTOMETRY` — résultats de chaque run / sauvegarde de photométrie
- `PHOTOMETRY_APERTURE_FITTING` ou `PHOTOMETRY_GAUSS_FITTING` — résultats de fitting
- Fichiers `.txt` de description détaillée dans les dossiers PHOTOMETRY / FITTING

### Export pour bases de données

Production d’un fichier `.txt` décrivant l’observation et indiquant quel fichier déposer pour tenir à jour la base **ExoClock**.

> Sous HOPS-modified / NPOAP, l’export couvre aussi **ETD** et **AAVSO** (partie A § A.5).

## B.12 Profil utilisateur

**My profile** permet de fixer des valeurs par défaut pour certains paramètres afin d’accélérer les sessions ultérieures.

## B.13 Note de traduction

- Source : manuel anglais HOPS v3.3.3, ExoWorlds Spies — [hops33_manual_en.pdf](https://www.exoworldsspies.com/static/HOPS_manual/hops33_manual_en.pdf).
- Traduction française préparée pour NPOAP Rev. 1.0 ; libellés d’interface souvent conservés en anglais.
- Les illustrations du PDF original (captures d’écran) ne sont pas reproduites ici ; se reporter au PDF anglais pour les figures.
- Copyright / licence HOPS : MIT — Angelos Tsiaras (& Konstantinos Karpouzas). Intégration NPOAP : J.P. Vignes.
