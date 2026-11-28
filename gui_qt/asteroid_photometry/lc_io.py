# -*- coding: utf-8 -*-
"""I/O courbes de lumière astéroïdes (helpers purs, sans widgets)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import pandas as pd

from core.alcdef_export import (
    LIGHT_CURVE_MAGNITUDE_HEADER,
    load_light_curve_txt,
    relative_flux_to_differential_magnitude,
)


def dataframe_to_lc_series(df: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]:
    """Extrait (time, flux, flux_err) depuis un CSV photométrie NPOAP.

    Colonnes flux : ``rel_flux_T1_fn`` (prioritaire), ``flux``, ``rel_flux`` ;
    sinon magnitude différentielle ``mag_T1_fn`` / ``mag_T1_G``.
    """
    time_col = next((c for c in ["JD-UTC", "JD_UTC", "time", "Time"] if c in df.columns), None)
    if time_col is None:
        raise ValueError("CSV : colonne temps absente (JD-UTC, time, …).")
    t = np.asarray(df[time_col], dtype=float)
    flux_col = next((c for c in ["rel_flux_T1_fn", "flux", "rel_flux"] if c in df.columns), None)
    if flux_col is not None:
        f = np.asarray(df[flux_col], dtype=float)
        err_col = next((c for c in ["rel_flux_err_T1", "flux_err", "err"] if c in df.columns), None)
        fe = np.asarray(df[err_col], dtype=float) if err_col else None
        return t, f, fe
    mag_col = next((c for c in ["mag_T1_fn", "mag_T1_G"] if c in df.columns), None)
    if mag_col is not None:
        mag = np.asarray(df[mag_col], dtype=float)
        f = np.full_like(mag, np.nan, dtype=float)
        ok = np.isfinite(mag)
        f[ok] = np.power(10.0, -0.4 * mag[ok])
        err_mag_col = next(
            (c for c in ["mag_err_T1_fn", "rmsMag_T1", "mag_err_T1_G"] if c in df.columns),
            None,
        )
        if err_mag_col is not None:
            sm = np.asarray(df[err_mag_col], dtype=float)
            fe = np.full_like(f, np.nan, dtype=float)
            o2 = ok & np.isfinite(sm) & np.isfinite(f) & (f > 0)
            fe[o2] = f[o2] * (np.log(10.0) * 0.4) * np.abs(sm[o2])
        else:
            fe = None
        return t, f, fe
    raise ValueError(
        "CSV : ni rel_flux_T1_fn (ou flux) ni magnitude différentielle "
        "(mag_T1_fn ou mag_T1_G)."
    )


def discover_default_lightcurve_path(directory: str | Path | None) -> str:
    """Chemin vers ``light_curve.txt`` ou ``results.csv`` dans le dossier courant."""
    if not directory:
        return ""
    base = Path(directory)
    for sub in (
        ("photometrie", "light_curve.txt"),
        ("aligned", "photometrie", "light_curve.txt"),
        ("science", "aligned", "photometrie", "light_curve.txt"),
    ):
        cand = base.joinpath(*sub)
        if cand.is_file():
            return str(cand.resolve())
    for name in ("light_curve.txt", "results.csv"):
        cand = base / "photometrie" / name
        if cand.is_file():
            return str(cand.resolve())
    return ""


def load_lc_file(path: str | Path) -> Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]:
    """Charge un ``.txt`` (ALCDEF / light_curve) ou un ``.csv`` photométrie."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(str(p))
    if p.suffix.lower() == ".csv":
        df = pd.read_csv(p)
        return dataframe_to_lc_series(df)
    return load_light_curve_txt(p)


def write_light_curve_from_results_csv(results_csv: str | Path, light_curve_txt: str | Path) -> Path:
    """Génère ``light_curve.txt`` (mag différentielle) depuis ``results.csv``."""
    result_path = Path(results_csv)
    out_path = Path(light_curve_txt)
    df = pd.read_csv(result_path)
    if "JD-UTC" not in df.columns or "rel_flux_T1_fn" not in df.columns:
        raise ValueError("results.csv : colonnes JD-UTC / rel_flux_T1_fn requises.")
    jd = df["JD-UTC"].to_numpy(dtype=float)
    fn = df["rel_flux_T1_fn"].to_numpy(dtype=float)
    fe = df["rel_flux_err_T1"].to_numpy(dtype=float) if "rel_flux_err_T1" in df.columns else None
    mag, me = relative_flux_to_differential_magnitude(fn, fe, normalize_median=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(LIGHT_CURVE_MAGNITUDE_HEADER)
        for i in range(len(df)):
            if not np.isfinite(jd[i]):
                continue
            m = float(mag[i])
            if not np.isfinite(m):
                continue
            if me is not None and np.isfinite(me[i]):
                f.write(f"{jd[i]:.6f} {m:.3f} {float(me[i]):.3f}\n")
            else:
                f.write(f"{jd[i]:.6f} {m:.3f} nan\n")
    return out_path
