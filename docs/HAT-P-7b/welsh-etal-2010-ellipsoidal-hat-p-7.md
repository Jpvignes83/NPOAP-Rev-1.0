# The Discovery of Ellipsoidal Variations in the Kepler Light Curve of HAT-P-7

**Authors:** William F. Welsh, Jerome A. Orosz, Sara Seager, Jonathan J. Fortney, Jon Jenkins, Jason F. Rowe, David Koch, William J. Borucki  
**Journal:** ApJL 713, L145 (2010)  
**arXiv:** [1001.0413](https://arxiv.org/abs/1001.0413) (v2, 5 Feb 2010)  
**DOI / bibcode:** [2010ApJ...713L.145W](https://ui.adsabs.harvard.edu/abs/2010ApJ...713L.145W/abstract)  
**PDF local :** [THE_DISCOVERY_OF_ELLIPSOIDAL_VARIATIONS_IN_THE_KEPLER_LIGHT_CURVE_OF_HAT-P-7_f12a.pdf](THE_DISCOVERY_OF_ELLIPSOIDAL_VARIATIONS_IN_THE_KEPLER_LIGHT_CURVE_OF_HAT-P-7_f12a.pdf)

## Abstract (résumé)

Analyse des premières données Kepler (Q1, 33,5 j, short cadence) de HAT-P-7 b : transit, occultation, lumière planétaire dépendante de la phase, **et** variations ellipsoïdales stellaires (distorsion de marée, modulation ×2 par orbite, ~37 ppm). Sans les inclure, la courbe de phase planétaire est mal interprétée. Fit ELC (potentiel de Roche) → paramètres améliorés.

## Points clés

1. **Données** : Kepler Q1 (13 mai–15 juin 2009), cadence ~1 min ; 15 transits ; 49 023 points après rejet CR (+4σ, médiane glissante 30 min).
2. **Détrend long terme** : chute lente 0,13 % (focus / ouverture fixe) retirée par **polynôme cubique** (transits masqués) — volontairement « soft » pour garder la puissance sur ~P_orb.
3. **Normalisation** : flux ramenés à **phase 0,5 (mi-occultation)** car la planète est cachée → étoile seule (voir analyse §2 ci-dessous).
4. **Signal** : double bosse hors transit (maxima ~0,15–0,20 hors de l’occultation) = ellipsoïdal stellaire + phase planétaire ; amplitude ellipsoïdale **37,3 ppm** ; profondeur d’occultation **85,8 ppm** ; contribution nuit planétaire **22,1 ppm**.
5. **Modèle** : ELC (Orosz & Hauschildt) numérique (tuiles, limb/gravity darkening, Roche) ; e=0 ; planète tidally locked ; A_bol et T_p/T_* libres ; T_* = 6350 K fixé.
6. **Températures** (hypothèse thermique pure) : jour ~2885±100 K ; nuit ~2570±95 K ; A_g ~0,18 ; A_bol ~0,57.
7. **Message** : première détection d’ellipsoïdal sur un hôte d’exoplanète ; négliger ce terme biaise albedo / émission phase-dépendante.

## Structure

| Section | Contenu |
|--------|---------|
| 1. Introduction | Kepler, HAT-P-7 b, occultation Borucki et al. 2009, orbite rétrograde/polaire |
| **2. Observations** | Q1 SC, cubic detrend, **norm. phase 0,5**, phase-fold, Fig. 1 |
| 3. Modeling | ELC Roche + réflexion Wilson ; MCMC / génétique |
| 4. Results | Ellipsoïdal 37 ppm, décomposition Fig. 3, albedos / T, 3e corps possible |
| Table 1 | i, P, M_p, R_p, A_bol, T_jour/nuit, etc. |

---

## Focus §2 OBSERVATIONS — normalisation à phase 0,5

Citation (Welsh et al. 2010) :

> « Fluxes were normalized at phase 0.5 (mid occultation) because the planet is hidden at this phase and we see starlight alone. »

### Ce que Welsh font *exactement*

Ce n’est **pas** un détrending local autour de chaque transit, ni une baseline continuum OOT classique.

Pipeline §2, dans l’ordre :

1. **Détrend instrumental global** : polynôme **cubique** sur la série temporelle (chute 0,13 %), **transits masqués** — continuum long-terme / focus, pas une fenêtre locale autour du transit.
2. **Échelle photométrique absolue** : division / renormalisation pour que le flux à **phase 0,5** (mi-occultation) vaille ~1, parce qu’à cet instant on ne voit **que l’étoile** (planète derrière le disque).
3. **Phase-fold** sur P_orb pour produire la courbe de phase (Fig. 1), puis fit physique ELC (transit + occultation + ellipsoïdal + réflexion).

Donc : **échelle de continuum stellaire définie à l’occultation** + phase-fold + modèle global. Ce n’est **pas** « isoler le flux autour de mid-occultation pour détrendre avant un transit fit ».

### Suggestion utilisateur : normaliser / détrendre via phase 0,5 pour un transit fit ?

| Usage | Utile ? | Pourquoi |
|-------|---------|----------|
| **Courbes de phase / albedo / occultation** | **Oui** | Référence « étoile seule » correcte pour séparer F_star, F_night, F_day ; cohérent avec Welsh. |
| **Détrending transit-by-transit** (profondeur, TTV, limb darkening) | **Non comme méthode principale** | Welsh n’utilisent pas l’occultation pour enlever le continuum local du transit ; ils utilisent un poly long-terme + un modèle qui porte tout le signal orbital. |

### Avantages (si on l’utilise pour l’échelle / phase curves)

- Référence physique claire : F(0.5) = flux stellaire seul (pas étoile + face nuit).
- Pour HAT-P-7, la face nuit ~22 ppm : normaliser sur l’OOT classique (près du transit) **inclut** cette contribution → biais subtil sur l’interprétation de profondeur / albedo si on confond « continuum hors transit » et « continuum stellaire ».
- Naturel quand on **modélise** ensemble occultation + phase curve + ellipsoïdal.

### Pièges pour un pipeline de transit fitting

1. **Éclipse secondaire ≠ continuum hors transit**  
   - Occultation (φ≈0,5) : étoile seule.  
   - Hors transit (près de φ=0) : étoile + lumière planétaire de nuit (+ ellipsoïdal à une autre phase).  
   Normaliser à 0,5 change le zéro photométrique relatif au continuum OOT habituel ; pour un fit de transit *seul*, la profondeur mesurée par rapport à l’OOT local reste le standard opérationnel.

2. **e ≠ 0**  
   L’occultation n’est plus à 0,5. Forcer une fenêtre « phase 0,5 » rate le vrai mid-occultation (ou mélange ingress/egress). Il faut φ_occ = 0,5 + f(e, ω).

3. **TTV / dérive d’éphéméride**  
   Une normalisation empilée à φ=0,5 fixe suppose une éphéméride exacte. TTV → mal centrage de la fenêtre d’occultation → biais d’échelle.

4. **Courbe de phase / ellipsoïdal**  
   À φ=0,5 le flux stellaire n’est **pas** le flux stellaire moyen : l’ellipsoïdal a un **minimum** près de 0,0 et 0,5 (minima inégaux). « Starlight alone » = étoile à *cette* phase (aire projetée + gravity darkening), pas un continuum plat. Welsh le modélisent ; un simple rescale à 0,5 **sans** modèle ellipsoïdal ne « détrende » pas ce signal (37 ppm, comparable à une fraction de la profondeur d’occultation).

5. **Bruit**  
   Peu de points dans le fond d’occultation → variance élevée de l’échelle si on normalise transit-par-transit sur l’occultation seule. L’OOT autour du transit a bien plus de levier statistique pour une baseline locale.

6. **Vs polynôme / GP local autour du transit**  
   Pour des paramètres de transit (Rp/R*, i, u1,u2, mid-times), le détrending **local** (poly/spline/GP sur une fenêtre ±quelques heures autour de chaque transit, occultations éventuellement masquées ou modélisées à part) reste préférable. La norme à 0,5 est une **calibration d’échelle** pour l’analyse de phase, pas un substitut au continuum local.

### Recommandation concrète

- **Pour phase curves / occultation / albedo (protocole type Welsh)** :  
  1) détrender les tendances instrumentales lentes (en masquant eclipses) ;  
  2) **normaliser le continuum stellaire à mi-occultation** (étoile seule) ;  
  3) phase-fold ;  
  4) **fit joint** transit + occultation + ellipsoïdal + réflexion (ne pas « détrendre » l’ellipsoïdal avant le fit).

- **Pour transit fitting / TTV / profondeur** :  
  **Ne pas** remplacer le détrending local par une normalisation à φ=0,5.  
  Protocole : baseline locale (ou modèle systematics) **autour de chaque transit** ; optionnellement, si on veut une profondeur relative à l’étoile pure, **modéliser** (pas soustraire aveuglément) la face nuit + ellipsoïdal, ou appliquer une correction d’échelle *a posteriori* une fois l’occultation bien éphéméridée.

**Verdict** : la phrase de Welsh est une **définition d’échelle pour la courbe de phase** (« F=1 = étoile seule »), pas une recette de détrending pré-transit. Utile et recommandée pour l’analyse phase-curve ; **peu utile / risquée** comme détrendeur principal d’un pipeline transit-by-transit.

---

## Citation

Welsh, W. F., Orosz, J. A., Seager, S., Fortney, J. J., Jenkins, J., Rowe, J. F., Koch, D., & Borucki, W. J. 2010, *ApJL*, 713, L145, doi:10.1088/2041-8205/713/2/L145 ; arXiv:1001.0413.
