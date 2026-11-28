"""Tests unitaires du modèle Phase Curve / Albedo (Welsh-like)."""

import numpy as np

from core.phase_curve_model import (
    HAT_P_7_WELSH_2010,
    PhaseCurveParams,
    cubic_detrend_global,
    evaluate_phase_curve,
    model_grid,
    normalize_at_phase,
    orbital_phase,
    phase_fold_bin,
)


def test_orbital_phase_wraps():
    t0 = 1000.0
    p = 2.0
    ph = orbital_phase(np.array([1000.0, 1001.0, 1002.0, 1003.0]), t0, p)
    assert np.allclose(ph, [0.0, 0.5, 0.0, 0.5])


def test_ellipsoidal_minima_at_0_and_0_5():
    params = PhaseCurveParams(
        ellipsoidal_ppm=40.0, occultation_ppm=0.0, nightside_ppm=0.0, transit_depth_ppm=0.0
    )
    out = evaluate_phase_curve(np.array([0.0, 0.25, 0.5, 0.75]), params, use_ag_scaling=False)
    ell = out["ellipsoidal"]
    assert ell[0] < 0 and ell[2] < 0
    assert ell[1] > 0 and ell[3] > 0


def test_occultation_zeros_planetary_at_0_5():
    params = PhaseCurveParams(
        occultation_ppm=100.0,
        nightside_ppm=20.0,
        transit_depth_ppm=0.0,
        occultation_half_width=0.05,
        ellipsoidal_ppm=0.0,
    )
    out = evaluate_phase_curve(np.array([0.5]), params, use_ag_scaling=False)
    assert abs(out["planetary"][0]) < 1e-12


def test_normalize_at_phase_half():
    ph = np.linspace(0, 1, 200, endpoint=False)
    flux = np.full_like(ph, 2.0)
    flux[(ph > 0.48) & (ph < 0.52)] = 1.5
    normed, scale = normalize_at_phase(flux, ph, target_phase=0.5, half_window=0.02)
    assert abs(scale - 1.5) < 1e-9
    assert abs(np.median(normed[(ph > 0.48) & (ph < 0.52)]) - 1.0) < 1e-9


def test_model_grid_hatp7_preset_finite():
    p = PhaseCurveParams(
        a_g=HAT_P_7_WELSH_2010["a_g"],
        redistribution=HAT_P_7_WELSH_2010["redistribution"],
        ellipsoidal_ppm=HAT_P_7_WELSH_2010["ellipsoidal_ppm"],
        occultation_ppm=HAT_P_7_WELSH_2010["occultation_ppm"],
        nightside_ppm=HAT_P_7_WELSH_2010["nightside_ppm"],
    )
    m = model_grid(p, n=100)
    assert m["total"].shape == (100,)
    assert np.all(np.isfinite(m["total"]))


def test_cubic_detrend_and_bin():
    t = np.linspace(0, 10, 500)
    ph = orbital_phase(t, 0.0, 2.0)
    flux = 1.0 + 1e-3 * t + 0.01 * np.sin(2 * np.pi * t / 30)
    det, _ = cubic_detrend_global(t, flux, ph)
    b = phase_fold_bin(ph, det, n_bins=20)
    assert b["phase"].size == 20
    assert np.nansum(b["counts"]) == 500
