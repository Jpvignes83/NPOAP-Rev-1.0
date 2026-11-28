# -*- coding: utf-8 -*-
"""
PdotQuest léger pour NPOAP — éphémérides linéaire vs quadratique (Ṗ).

Usage minimal
-------------
>>> from core.pdotquest import compare_ephemerides
>>> res = compare_ephemerides(times_bjd, errors_d, period0_d=1.09)
>>> print(res.summary())
>>> print(res.quadratic.pdot_ms_per_yr)

Depuis un CSV mid-times ExoPlanetPie / NPOAP :
>>> from core.pdotquest import from_midtimes_rows, compare_ephemerides
>>> times, errs, p0 = from_midtimes_rows(rows, period0_d=1.09)
>>> res = compare_ephemerides(times, errs, p0)

Dépendances : numpy, scipy (emcee optionnel pour incertitudes MCMC).
Inspiré de https://github.com/AeoN400/PdotQuest (MIT) — API réécrite pour NPOAP.
"""

from .ephemeris import (
    EphemerisFit,
    CompareResult,
    compare_ephemerides,
    fit_linear,
    fit_quadratic,
    from_midtimes_rows,
    load_midtimes_csv,
    epochs_from_times,
    pdot_ms_per_yr_from_dP_dN,
)

__all__ = [
    "EphemerisFit",
    "CompareResult",
    "compare_ephemerides",
    "fit_linear",
    "fit_quadratic",
    "from_midtimes_rows",
    "load_midtimes_csv",
    "epochs_from_times",
    "pdot_ms_per_yr_from_dP_dN",
]
