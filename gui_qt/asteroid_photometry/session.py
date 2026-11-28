# -*- coding: utf-8 -*-
"""État partagé Photométrie Astéroïdes Qt (phase 5b1 + 5b2) — pas de Tk."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class AsteroidSession:
    """Session partagée entre Astrométrie / Photométrie / Publication."""

    directory: Optional[str] = None
    asteroid_id: str = ""
    observatory_code: str = ""

    # Éphémérides (Table Astropy datetime_jd, RA, DEC [, V, …])
    ephemeris_data: Any = None
    ephemeris_from_json_archive: bool = False
    ephemeris_source_label: str = ""

    # Ancres T1 manuelles (première / dernière image)
    manual_t1_anchor_first: Optional[dict[str, float]] = None
    manual_t1_anchor_last: Optional[dict[str, float]] = None

    # Positions astrométriques mesurées {filename: {ra_deg, dec_deg, jd_utc, …}}
    astrometry_positions: dict[str, dict[str, Any]] = field(default_factory=dict)

    # Séries zéro-ouverture par image (clé = chemin résolu) — phase 5b2
    # Chaque entrée : list[{phot_ap, rms_ra, rms_dec, rms_fit, selected, …}]
    zero_aperture_series: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    # SET-UP photométrie
    target_coord: Any = None
    comps: list = field(default_factory=list)
    selections: list = field(default_factory=list)
    ref_image: Optional[str] = None
    setup_comp_skycoords: list = field(default_factory=list)  # pour ALCDEF Gaia

    # Coefficients transformation (optionnels, batch / image unique)
    transformation_coeff: Optional[dict[str, Any]] = None

    # Snapshot publication (après « Valider pour publication »)
    publication_snapshot: Optional[dict[str, Any]] = None

    def clear_directory_dependent(self) -> None:
        self.ephemeris_data = None
        self.ephemeris_from_json_archive = False
        self.ephemeris_source_label = ""
        self.manual_t1_anchor_first = None
        self.manual_t1_anchor_last = None
        self.astrometry_positions.clear()
        self.zero_aperture_series.clear()
        self.target_coord = None
        self.comps = []
        self.selections = []
        self.ref_image = None
        self.setup_comp_skycoords = []
        self.transformation_coeff = None
        self.publication_snapshot = None
