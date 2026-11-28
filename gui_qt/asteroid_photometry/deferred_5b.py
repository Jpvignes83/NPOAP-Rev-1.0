# -*- coding: utf-8 -*-
"""Périmètre après phase 5b2 — ce qui reste éventuel / limites externes.

**Livré en 5b1**
- Navigation FITS, clic T1 / ancres first-last, FWHM
- Horizons + charge ``*_observations.json``
- Solve ``core.fast_astrometry`` (ZA0 / classique) + export ADES PSV / JSON
- SET-UP Qt (``TargetSelectorDialog``) + batch ``process_photometry_series``
- Validation publication + S-ALCDEF + rapport + métadonnées Gaia DR3 (si comps)

**Livré en 5b2**
- Tableau zéro-ouverture 6 ouvertures / image (sélection, double-clic, CSV)
- Exports ADES ZA0 extrapolé (filtre selected)
- KBMOD via WSL + profils GPU/CUDA (UI + accroche ``scripts/kbmod_wsl_detect.py`` ;
  message clair si WSL / kbmod absents)
- Dialogue ouvertures manuelles Qt (``ApertureEditorDialog``) — le Tk
  ``core.photometry_pipeline_asteroids.launch_photometry_aperture`` reste pour l'UI Tk
- Photométrie image unique + coeffs transformation UI (passés aussi au batch)
- Viewer modèle de forme DAMIT 3D (``core.asteroid_shape_model`` + matplotlib QtAgg)

**Limites / report éventuel**
- KBMOD nécessite WSL + package ``kbmod`` (souvent GPU CUDA) — non embarqué sous Windows natif
- Photométrie image Qt : flux / m_inst (+ mag_ref si coeffs) ; pas le merge Gaia DR3+DR2
  complet du Tk ``run_photometry_single_image`` (comps calibrés restent via batch / SET-UP)
- ``launch_photometry_aperture`` Tk non modifié (core inchangé) — parcours Qt n'y appelle plus
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from gui_qt.theme import accent_label_qss, muted_label_qss


def make_deferred_page(title: str, bullets: list[str], parent: QWidget | None = None) -> QWidget:
    """Page stub lisible (pas de Tk embarqué) — utilisée seulement si besoin."""
    page = QWidget(parent)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(24, 24, 24, 24)
    head = QLabel(title)
    head.setStyleSheet(accent_label_qss())
    layout.addWidget(head)
    intro = QLabel(
        "Limites restantes après 5b2 (outils externes / profondeur Tk non portée)."
    )
    intro.setWordWrap(True)
    intro.setStyleSheet(muted_label_qss())
    layout.addWidget(intro)
    for line in bullets:
        lbl = QLabel(f"• {line}")
        lbl.setWordWrap(True)
        lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(lbl)
    layout.addStretch(1)
    return page


ASTROMETRY_BULLETS_REMAINING = [
    "KBMOD natif Windows (sans WSL) — hors scope ; utiliser WSL + INSTALL_KBMOD_WSL.md",
]

PUBLICATION_BULLETS_REMAINING = [
    "Photométrie image : calibration Gaia champ complète (merge DR3+DR2) comme en Tk",
]

# Alias rétro-compat
ASTROMETRY_BULLETS_5B2 = ASTROMETRY_BULLETS_REMAINING
PUBLICATION_BULLETS_5B2 = PUBLICATION_BULLETS_REMAINING
ASTROMETRY_BULLETS = ASTROMETRY_BULLETS_REMAINING
PUBLICATION_BULLETS = PUBLICATION_BULLETS_REMAINING
