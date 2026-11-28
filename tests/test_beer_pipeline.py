# -*- coding: utf-8 -*-
"""Tests smoke du pipeline BEER."""

from __future__ import annotations

import time

import numpy as np
import pytest

from core.beer_pipeline import (
    HAT_P_7_BEER_PRESET,
    KEPLER_BKJD_OFFSET,
    TESS_BTJD_OFFSET,
    LightkurveTimeout,
    align_lc_time_to_ephemeris_bjd,
    beer_model,
    call_with_timeout,
    default_lightkurve_author,
    eclipse_mask,
    ephemeris_from_preset,
    filter_search_single_target,
    lightkurve_time_to_bjd,
    looks_like_catalog_id,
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


def test_looks_like_catalog_id():
    assert looks_like_catalog_id("KIC 4570949")
    assert looks_like_catalog_id("kplr004570949")
    assert looks_like_catalog_id("TIC 138644215")
    assert looks_like_catalog_id("4570949")
    assert not looks_like_catalog_id("Kepler-76b")
    assert not looks_like_catalog_id("HAT-P-7")
    assert not looks_like_catalog_id("")


def test_default_lightkurve_author():
    assert default_lightkurve_author("Kepler") == "Kepler"
    assert default_lightkurve_author("TESS") == "SPOC"
    assert default_lightkurve_author("K2") == "K2"


def test_call_with_timeout_raises():
    def slow():
        time.sleep(2.0)
        return 1

    with pytest.raises(LightkurveTimeout):
        call_with_timeout(slow, 0.2, "slow_test")


def test_filter_search_single_target_kepler76_like():
    class _FakeSearch:
        def __init__(self, names):
            self.target_name = names
            self._names = names

        def __len__(self):
            return len(self._names)

        def __getitem__(self, mask):
            if isinstance(mask, np.ndarray) and mask.dtype == bool:
                kept = [n for n, m in zip(self._names, mask) if m]
                return _FakeSearch(kept)
            return self

    search = _FakeSearch(
        ["kplr004570931"] * 14 + ["kplr004570949"] * 14
    )
    filtered = filter_search_single_target(search, "Kepler-76b")
    assert len(filtered) == 14
    assert set(filtered.target_name) == {"kplr004570949"}


def test_lightkurve_time_to_bjd_bkjd_btjd():
    bkjd = np.array([100.0, 200.0])
    t, msg = lightkurve_time_to_bjd(bkjd, time_format="bkjd")
    assert np.allclose(t, bkjd + KEPLER_BKJD_OFFSET)
    assert "BKJD" in msg

    btjd = np.array([1500.0, 1600.0])
    t2, msg2 = lightkurve_time_to_bjd(btjd, time_format="btjd", mission="TESS")
    assert np.allclose(t2, btjd + TESS_BTJD_OFFSET)
    assert "BTJD" in msg2

    already = np.array([2455000.0, 2455001.0])
    t3, msg3 = lightkurve_time_to_bjd(already, time_format="jd")
    assert np.allclose(t3, already)
    assert "offset" in msg3.lower() or "jd" in msg3.lower()


def test_align_lc_time_to_ephemeris_bjd_kepler():
    t0 = 2455000.0
    bkjd = np.array([120.0, 130.0, 140.0])
    t, msg = align_lc_time_to_ephemeris_bjd(bkjd, t0)
    assert msg is not None and "BKJD" in msg
    assert np.allclose(t, bkjd + KEPLER_BKJD_OFFSET)
    # Déjà en BJD → pas de double offset
    t2, msg2 = align_lc_time_to_ephemeris_bjd(t, t0)
    assert msg2 is None
    assert np.allclose(t2, t)


def test_fit_recovers_when_time_was_bkjd():
    """Régression Kepler-76-like : TIME en BKJD + T0 BJD ne doit plus casser le masque."""
    lc = synthesize_beer_lc(
        n=2500,
        a_b_ppm=14.0,
        a_e_ppm=21.0,
        a_r_ppm=50.0,
        noise_ppm=40.0,
        seed=11,
    )
    eph = ephemeris_from_preset(HAT_P_7_BEER_PRESET)
    eph.t0_bjd = float(lc["time"][0])
    # Simule lightkurve brut : BKJD = BJD − 2454833
    time_bkjd = lc["time"] - KEPLER_BKJD_OFFSET
    res = run_beer_analysis(
        time_bkjd,
        lc["flux"],
        lc["flux_err"],
        eph=eph,
        detrend=True,
        detrend_method="poly",
    )
    assert any("BKJD" in m for m in res.messages)
    assert 5.0 < res.a_e_ppm < 50.0
    assert 15.0 < res.a_r_ppm < 120.0
    assert res.chi2_red < 50.0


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
