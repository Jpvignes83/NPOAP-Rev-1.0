# -*- coding: utf-8 -*-
"""Tests smoke du pipeline BEER."""

from __future__ import annotations

import numpy as np

from types import SimpleNamespace

from core.beer_pipeline import (
    HAT_P_7_BEER_PRESET,
    beer_fields_from_planet_params,
    beer_model,
    beer_target_name_candidates,
    eclipse_mask,
    ephemeris_from_preset,
    mp_from_beaming_ppm,
    mp_from_ellipsoidal_ppm,
    orbital_phase,
    run_beer_analysis,
    synthesize_beer_lc,
)


def test_orbital_phase_wrap():
    t0 = 2455000.0
    p = 2.0
    phi = orbital_phase(np.array([t0, t0 + 0.5 * p, t0 + p]), t0, p)
    assert abs(phi[0]) < 1e-9
    assert abs(phi[1] - 0.5) < 1e-9
    assert abs(phi[2]) < 1e-9


def test_eclipse_mask_centers():
    phi = np.array([0.0, 0.25, 0.5, 0.75])
    m = eclipse_mask(phi, 0.05, 0.05)
    assert m[0] and m[2]
    assert not m[1] and not m[3]


def test_beer_model_amplitudes_scale():
    phi = np.linspace(0, 1, 400, endpoint=False)
    f = beer_model(phi, 10e-6, 40e-6, 50e-6, 0.0)
    assert abs(np.mean(f) - 1.0) < 5e-6
    assert np.max(f) - np.min(f) > 50e-6


def test_mp_inversions_finite():
    mp_b, k = mp_from_beaming_ppm(5.0, 2.2047, 1.47, 83.1)
    mp_e = mp_from_ellipsoidal_ppm(37.0, 4.15, 1.47, 83.1)
    assert np.isfinite(mp_b) and mp_b > 0
    assert np.isfinite(k) and k > 0
    assert np.isfinite(mp_e) and mp_e > 0


def test_fit_synthetic_recovers_order_of_magnitude():
    lc = synthesize_beer_lc(
        n=2500,
        a_b_ppm=5.0,
        a_e_ppm=37.0,
        a_r_ppm=60.0,
        noise_ppm=40.0,
        seed=7,
    )
    eph = ephemeris_from_preset(HAT_P_7_BEER_PRESET)
    eph.t0_bjd = float(lc["time"][0])
    res = run_beer_analysis(
        lc["time"],
        lc["flux"],
        lc["flux_err"],
        eph=eph,
        detrend=True,
        detrend_method="poly",
    )
    assert res.n_points > 100
    # Ordres de grandeur (bruit + masque) — pas une récupération exacte
    assert 10.0 < res.a_e_ppm < 80.0
    assert 15.0 < res.a_r_ppm < 120.0
    assert res.prob_e > 0.5
    assert res.prob_r > 0.5
    assert np.isfinite(res.ag_eff)
    assert "consistent" in res.mp_test


def test_beer_target_name_candidates_star_to_planet():
    cands = beer_target_name_candidates("HAT-P-7")
    assert "HAT-P-7" in cands
    assert "HAT-P-7 b" in cands


def test_beer_target_name_candidates_keeps_planet_letter():
    cands = beer_target_name_candidates("WASP-12 b")
    assert cands[0] == "WASP-12 b"
    assert "WASP-12 b b" not in cands


def test_beer_target_name_candidates_kepler_spaced():
    cands = beer_target_name_candidates("KEPLER 76 b")
    assert "Kepler-76 b" in cands
    assert "Kepler-76b" in cands


def test_ascii_planet_slug_for_results_filename():
    from gui_qt.beer_tab import _ascii_planet_slug

    assert _ascii_planet_slug("Kepler-76 b") == "Kepler-76_b"
    assert _ascii_planet_slug("HAT-P-7 b").endswith("b")
    assert "-results.txt" not in _ascii_planet_slug("x")
    assert _ascii_planet_slug("") == "beer"


def test_beer_fields_from_planet_params_half_phase():
    pl = SimpleNamespace(
        period_d=2.0,
        t0_bjd=2455000.0,
        sma_over_rs=8.0,
        rp_over_rs=0.1,
        inclination_deg=88.0,
        mstar_msun=1.1,
        rstar_rsun=1.2,
        teff=6000.0,
        duration_d=0.16,  # → half phase = 0.04
    )
    fields = beer_fields_from_planet_params(pl, mp_mjup=1.5, k_rv_ms=100.0)
    assert fields["period_d"] == 2.0
    assert fields["a_over_rs"] == 8.0
    assert fields["rstar_rsun"] == 1.2
    assert abs(fields["transit_half_phase"] - 0.04) < 1e-9
    assert fields["mp_rv_mjup"] == 1.5
    assert fields["k_rv_ms"] == 100.0
