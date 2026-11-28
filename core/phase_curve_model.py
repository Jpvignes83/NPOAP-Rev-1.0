"""
Modèle pédagogique de courbe de phase exoplanète + ellipsoïdal (Welsh et al. 2010).

Composantes (φ = 0 au mid-transit, φ = 0.5 à mi-occultation) :
  - transit (planète devant l'étoile)
  - occultation (planète derrière l'étoile → flux planétaire masqué)
  - phase planétaire (réflexion / émission jour–nuit)
  - ellipsoïdal stellaire ~ −cos(4πφ) (deux minima par orbite, ~φ=0 et 0.5)

Normalisation Welsh : F(φ=0.5) ≈ 1 car planète cachée → étoile seule
(échelle de continuum pour phase curves / albedo — PAS un détrending local transit).

Réf. : Welsh et al. 2010, ApJL 713, L145 (HAT-P-7 : ell. ~37 ppm, nuit ~22 ppm, occ. ~86 ppm).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Tuple

import numpy as np


# Présets HAT-P-7b (Welsh et al. 2010, ordres de grandeur)
HAT_P_7_WELSH_2010: Dict[str, Any] = {
    "name": "HAT-P-7 b (Welsh 2010)",
    "period_d": 2.2047354,
    "a_g": 0.18,
    "redistribution": 0.35,
    "ellipsoidal_ppm": 37.3,
    "occultation_ppm": 85.8,
    "nightside_ppm": 22.1,
    "transit_depth_ppm": 6700.0,
    "transit_half_width": 0.04,
    "occultation_half_width": 0.04,
}


@dataclass
class PhaseCurveParams:
    """Paramètres UI / modèle pour la courbe de phase."""

    a_g: float = 0.18
    redistribution: float = 0.35
    ellipsoidal_ppm: float = 37.3
    occultation_ppm: float = 85.8
    nightside_ppm: float = 22.1
    transit_depth_ppm: float = 6700.0
    transit_half_width: float = 0.04
    occultation_half_width: float = 0.04
    phase_offset: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def orbital_phase(
    time: np.ndarray,
    t0_bjd: float,
    period_d: float,
) -> np.ndarray:
    """Phase orbitale φ ∈ [0, 1) ; φ=0 mid-transit, φ=0.5 mid-occultation (e≈0)."""
    t = np.asarray(time, dtype=float)
    if period_d <= 0:
        raise ValueError("period_d doit être > 0")
    return np.mod((t - float(t0_bjd)) / float(period_d), 1.0)


def _box_mask(phi: np.ndarray, center: float, half_width: float) -> np.ndarray:
    """Masque 1.0 à l'intérieur d'une fenêtre périodique autour de ``center``."""
    d = np.abs(np.mod(phi - center + 0.5, 1.0) - 0.5)
    return (d <= float(half_width)).astype(float)


def dayside_ppm_from_ag_redistribution(
    a_g: float,
    redistribution: float,
    occultation_ppm: float,
) -> Tuple[float, float]:
    """
    Relie albédo / redistribution à (F_day, F_night) en ppm.

    L'échelle principale reste la profondeur d'occultation (contraste face jour).
    A_g module le poids « réflexion » ; redistribution alimente la face nuit.
    """
    a_g = float(np.clip(a_g, 0.0, 1.5))
    red = float(np.clip(redistribution, 0.0, 1.0))
    occ = float(max(occultation_ppm, 0.0))
    f_day = occ * (0.5 + 0.5 * min(a_g / 0.3, 2.0) / 2.0) if occ > 0 else a_g * 100.0
    f_night = red * occ * 0.4
    return float(f_day), float(f_night)


def ellipsoidal_component(phi: np.ndarray, amplitude_ppm: float) -> np.ndarray:
    """Variation ellipsoïdale stellaire ~ −cos(4πφ), minima près de 0 et 0.5."""
    amp = float(amplitude_ppm) * 1e-6
    # Signe négatif : minima aux conjonctions (transit / occultation),
    # maxima près de 0.25 / 0.75 — Welsh et al. 2010.
    return -amp * np.cos(4.0 * np.pi * np.asarray(phi, dtype=float))


def planetary_phase_component(
    phi: np.ndarray,
    f_day_ppm: float,
    f_night_ppm: float,
    phase_offset: float = 0.0,
) -> np.ndarray:
    """
    Flux planétaire hors occultation : nuit + (jour−nuit)×max(0, cos θ).

    θ = 2π(φ − 0.5 − offset) : maximum près de φ=0.5 (face jour).
    """
    ph = np.asarray(phi, dtype=float)
    theta = 2.0 * np.pi * (ph - 0.5 - float(phase_offset))
    illum = np.clip(np.cos(theta), 0.0, None)
    f_day = float(f_day_ppm) * 1e-6
    f_night = float(f_night_ppm) * 1e-6
    return f_night + (f_day - f_night) * illum


def transit_component(phi: np.ndarray, depth_ppm: float, half_width: float) -> np.ndarray:
    """Déficit de flux relatif pendant le transit (négatif)."""
    depth = float(depth_ppm) * 1e-6
    return -depth * _box_mask(phi, 0.0, half_width)


def occultation_mask(phi: np.ndarray, half_width: float) -> np.ndarray:
    """1.0 hors occultation, 0.0 pendant (planète cachée)."""
    return 1.0 - _box_mask(phi, 0.5, half_width)


def evaluate_phase_curve(
    phi: np.ndarray,
    params: PhaseCurveParams,
    *,
    use_ag_scaling: bool = True,
) -> Dict[str, np.ndarray]:
    """
    Décompose le modèle en composantes additives (flux relatif, continuum ~1).

    Retourne dict : phase, ellipsoidal, planetary, transit, occultation_gate,
    total, total_no_transit.
    """
    ph = np.asarray(phi, dtype=float)
    if use_ag_scaling:
        f_day, f_night_from_red = dayside_ppm_from_ag_redistribution(
            params.a_g, params.redistribution, params.occultation_ppm
        )
        f_night = params.nightside_ppm if params.nightside_ppm > 0 else f_night_from_red
        if params.occultation_ppm > 0:
            f_day = float(params.occultation_ppm)
    else:
        f_day = float(params.occultation_ppm)
        f_night = float(params.nightside_ppm)

    ell = ellipsoidal_component(ph, params.ellipsoidal_ppm)
    planet = planetary_phase_component(ph, f_day, f_night, params.phase_offset)
    gate = occultation_mask(ph, params.occultation_half_width)
    planet_vis = planet * gate
    transit = transit_component(ph, params.transit_depth_ppm, params.transit_half_width)

    total = 1.0 + ell + planet_vis + transit
    return {
        "phase": ph,
        "ellipsoidal": ell,
        "planetary": planet_vis,
        "planetary_unocculted": planet,
        "transit": transit,
        "occultation_gate": gate,
        "total": total,
        "total_no_transit": 1.0 + ell + planet_vis,
    }


def normalize_at_phase(
    flux: np.ndarray,
    phase: np.ndarray,
    *,
    target_phase: float = 0.5,
    half_window: float = 0.02,
) -> Tuple[np.ndarray, float]:
    """
    Normalise le flux pour que la médiane près de ``target_phase`` vaille 1
    (protocole Welsh : φ=0.5 = étoile seule).
    """
    f = np.asarray(flux, dtype=float)
    ph = np.asarray(phase, dtype=float)
    d = np.abs(np.mod(ph - target_phase + 0.5, 1.0) - 0.5)
    mask = d <= float(half_window)
    if not np.any(mask):
        scale = float(np.nanmedian(f))
    else:
        scale = float(np.nanmedian(f[mask]))
    if not np.isfinite(scale) or scale == 0.0:
        scale = 1.0
    return f / scale, scale


def cubic_detrend_global(
    time: np.ndarray,
    flux: np.ndarray,
    phase: np.ndarray,
    *,
    mask_transit_half_width: float = 0.06,
    mask_occultation_half_width: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Détrend long-terme type Welsh : polynôme cubique en temps, eclipses masquées.

    Ne remplace PAS le détrending local des transits (onglet E).
    """
    t = np.asarray(time, dtype=float)
    f = np.asarray(flux, dtype=float)
    ph = np.asarray(phase, dtype=float)
    keep = np.ones(t.size, dtype=bool)
    if mask_transit_half_width > 0:
        keep &= _box_mask(ph, 0.0, mask_transit_half_width) < 0.5
    if mask_occultation_half_width > 0:
        keep &= _box_mask(ph, 0.5, mask_occultation_half_width) < 0.5
    if np.count_nonzero(keep) < 8:
        keep = np.ones(t.size, dtype=bool)
    x = t - np.nanmedian(t[keep])
    coeff = np.polyfit(x[keep], f[keep], 3)
    trend = np.polyval(coeff, x)
    safe = np.where(np.abs(trend) > 1e-12, trend, 1.0)
    return f / safe, trend


def phase_fold_bin(
    phase: np.ndarray,
    flux: np.ndarray,
    *,
    n_bins: int = 100,
    flux_err: Optional[np.ndarray] = None,
) -> Dict[str, np.ndarray]:
    """Moyenne par bin de phase (0–1)."""
    ph = np.asarray(phase, dtype=float)
    fl = np.asarray(flux, dtype=float)
    edges = np.linspace(0.0, 1.0, int(n_bins) + 1)
    centers = 0.5 * (edges[:-1] + edges[1:])
    mean = np.full(n_bins, np.nan)
    err = np.full(n_bins, np.nan)
    counts = np.zeros(n_bins, dtype=int)
    for i in range(n_bins):
        m = (ph >= edges[i]) & (ph < edges[i + 1] if i < n_bins - 1 else ph <= edges[i + 1])
        counts[i] = int(np.count_nonzero(m))
        if counts[i] == 0:
            continue
        mean[i] = float(np.nanmean(fl[m]))
        if flux_err is not None:
            fe = np.asarray(flux_err, dtype=float)[m]
            err[i] = float(np.sqrt(np.nansum(fe**2)) / counts[i])
        else:
            err[i] = float(np.nanstd(fl[m]) / max(np.sqrt(counts[i]), 1.0))
    return {"phase": centers, "flux": mean, "flux_err": err, "counts": counts}


def model_grid(
    params: PhaseCurveParams,
    *,
    n: int = 800,
    use_ag_scaling: bool = True,
) -> Dict[str, np.ndarray]:
    """Grille fine φ∈[0,1] pour le tracé du modèle."""
    phi = np.linspace(0.0, 1.0, int(n), endpoint=False)
    return evaluate_phase_curve(phi, params, use_ag_scaling=use_ag_scaling)
