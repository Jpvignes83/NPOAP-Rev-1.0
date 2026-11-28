# -*- coding: utf-8 -*-
"""Phase 6 — périmètre livré (6a / 6b / 6c1 / 6c2) vs reporté.

Document de suivi (pas d'UI). ExoPlanetPie F–H reste phase 3b (hors scope ici).
"""

from __future__ import annotations

PHASE_6A_DELIVERED = (
    "NightObservationTab Qt — saisie manuelle, altitude pyqtgraph, sélection ☑, "
    "export JSON NINA, API get_export_bundle_for_sora / get_selected_objects_ordered",
    "OccultationsTab Qt — SORA prédictions (thread), carte PNG, SharpCap/TXT, "
    "PyMovie/PyOTE, analyse LC (occ_detect / occ_lcfit / χ²)",
    "NinaControlTab Qt — connexion, slew, capture, séquence (cibles Night)",
)

PHASE_6B_DELIVERED = (
    "NightObservation — catalogues MPC / AAVSO / NASA TAP / ExoClock / ETD, "
    "filtrage Lune 50°, Astro-COLIBRI, intervalle multi-nuits, calcul QThread",
    "NightObservation — CSV NASA téléchargeable, détails objet (double-clic), "
    "export GLADE+→NINA pour transitoires COLIBRI, phase Lune statut",
    "SpectroscopyTab Qt — FITS/ASCII, continuum specutils, raies, export, "
    "SED photométrique + fit_stellar_properties Prospector (QThread, sans Tk)",
)

PHASE_6B_DEFERRED = ()  # vide : 6b complet vs Tk (hors polish plot avancé)

PHASE_6C_DELIVERED = (
    "TransientPhotometryTab Qt — STDPipe workflow (science/WCS/solve/réf/"
    "soustraction/détection/photométrie/export) + SncosmoPanel SN Ia + TNS search",
    "Sous-notebook Étoiles — BinaryStarsTab (CSV LC, périodogramme LS/BLS/Plavchan, "
    "PHOEBE create/compute simplifié), EasyLuckyImagingTab (BestOf + stack ELI + "
    "mesure séparation), VariableStarsTab (VSX, TargetSelector, batch, LC/phase, AAVSO)",
    "CataloguesTab Qt — extraction Vizier POPULAR_CATALOGS + save_table ; "
    "hook optionnel GaiaDR3Extractor.extract_both_hemispheres",
)

PHASE_6C2_DELIVERED = (
    "Transient — Astro-COLIBRI search/export NINA + GLADE+ (ColibriPanel) ; "
    "visualisation soustraction science/réf/diff (NpoapImageView ×3)",
    "BinaryStars — fit_parameters L-BFGS-B (période/t0/incl), save/load .phoebe, "
    "viewer 3D Kepler (binary_stars_viewer Qt)",
    "EasyLuckyImaging — binaires Laurent (LinearSeparationCalculator) + conversion "
    "CSV→NINA ; mesure interactive (clics + stretch + refine_centroid)",
    "VariableStars — ApertureEditorDialog (défauts 8/12/18) ; FitsImageViewerDialog "
    "(nav / stretch / overlays)",
    "Catalogues — formulaire Gaia DR3 paramétrique complet ; onglets MAST / "
    "édition FITS / TESS LcTools",
    "Occultations — cordes multiples (Occultation.chords.add_chord), modèle 3D OBJ "
    "(preview DamitShapeViewer + Body.shape), fit_shape SORA (QThread)",
)

# Vide : 6c2 complet (Transitoires / Étoiles / Catalogues / Occultations polish).
PHASE_6C2_DEFERRED = ()

# Vide : plus d'item « 6c » historique en attente.
PHASE_6C_DEFERRED = ()

PLACEHOLDER_REMAINING = ()  # transient / binary / lucky / variable / catalogues migrés
