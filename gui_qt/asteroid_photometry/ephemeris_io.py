# -*- coding: utf-8 -*-
"""Horizons + archive JSON trajectoire — helpers purs (phase 5b1, sans Tk)."""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import numpy as np

logger = logging.getLogger(__name__)

try:
    from astropy.table import Table
    from astropy.time import Time
    import astropy.units as u
except ImportError:  # pragma: no cover
    Table = None  # type: ignore[misc, assignment]
    Time = None  # type: ignore[misc, assignment]
    u = None  # type: ignore[misc, assignment]

try:
    from astroquery.jplhorizons import Horizons
except ImportError:  # pragma: no cover
    Horizons = None  # type: ignore[misc, assignment]


def jd_from_fits_header(header) -> Optional[float]:
    """JD-UTC milieu d'exposition depuis un header FITS."""
    if header is None or Time is None:
        return None
    exptime = float(header.get("EXPTIME", header.get("EXPOSURE", 0.0)) or 0.0)
    for key in (
        "JD-UTC",
        "JD_UTC",
        "JDUTC",
        "JD-UTC at mid exposure",
        "JD_UTC_at_mid_exposure",
    ):
        raw = header.get(key)
        if raw is None:
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            pass
    bjd = header.get("BJD-TDB", header.get("BJD_TDB"))
    if bjd is not None:
        try:
            return float(Time(float(bjd), format="jd", scale="tdb").utc.jd)
        except Exception:
            pass
    date_obs = header.get("DATE-OBS", header.get("DATE"))
    if not date_obs:
        return None
    try:
        t0 = Time(str(date_obs).replace(" ", "T"), scale="utc")
        if exptime > 0 and u is not None:
            t0 = t0 + (exptime / 2.0) * u.second
        return float(t0.jd)
    except Exception:
        return None


def jd_from_observation_record(obs: dict) -> Optional[float]:
    jd = obs.get("jd_utc")
    if jd is not None:
        try:
            return float(jd)
        except (TypeError, ValueError):
            pass
    ds = obs.get("date_obs")
    if ds and Time is not None:
        try:
            s = str(ds).strip().replace(" ", "T", 1)
            return float(Time(s, scale="utc").jd)
        except Exception:
            pass
    return None


def validate_observations_json(data: dict) -> tuple[bool, list[str]]:
    """Vérifie qu'un *_observations.json est utilisable pour une trajectoire."""
    messages: list[str] = []
    obs_list = data.get("observations")
    if not isinstance(obs_list, list) or len(obs_list) == 0:
        return False, ["Liste « observations » absente ou vide."]

    usable: list[dict] = []
    for i, obs in enumerate(obs_list):
        if not isinstance(obs, dict):
            messages.append(f"Entrée [{i}] : pas un objet JSON.")
            continue
        fn = obs.get("filename")
        if not fn or not str(fn).strip():
            messages.append(f"Entrée [{i}] : « filename » manquant.")
            continue
        fn = str(fn).strip()
        try:
            ra = float(obs["ra_deg"])
            dec = float(obs["dec_deg"])
        except (KeyError, TypeError, ValueError):
            messages.append(f"{fn} : ra_deg/dec_deg invalides.")
            continue
        if not (np.isfinite(ra) and np.isfinite(dec)) or abs(dec) > 90.0:
            messages.append(f"{fn} : coordonnées hors domaine.")
            continue
        jd = jd_from_observation_record(obs)
        if jd is None:
            messages.append(f"{fn} : pas de jd_utc / date_obs.")
            continue
        usable.append({"filename": fn, "ra": ra, "dec": dec, "jd": float(jd)})

    if not usable:
        return False, messages + ["Aucune observation exploitable."]

    by_fn: dict[str, list[dict]] = defaultdict(list)
    for urow in usable:
        by_fn[urow["filename"]].append(urow)
    dup_conflict = False
    for fn, rows in by_fn.items():
        if len(rows) < 2:
            continue
        ra0, dec0 = rows[0]["ra"], rows[0]["dec"]
        for r in rows[1:]:
            if abs(r["ra"] - ra0) > 1e-6 or abs(r["dec"] - dec0) > 1e-6:
                messages.append(
                    f"Le fichier « {fn} » apparaît plusieurs fois avec RA/Dec différents."
                )
                dup_conflict = True
                break

    n_unique_jd = int(len(np.unique(np.asarray([row["jd"] for row in usable], dtype=float))))
    if n_unique_jd < 2:
        messages.append("Moins de 2 époques JD distinctes.")
    ok = not dup_conflict and n_unique_jd >= 2
    return ok, messages


def observations_json_to_ephemeris_table(observations: list) -> Any:
    """Construit une Table (datetime_jd, RA, DEC, V) depuis une liste d'observations JSON."""
    if Table is None or not observations:
        return None
    jds, ras, decs, vs = [], [], [], []
    for obs in observations:
        if not isinstance(obs, dict):
            continue
        try:
            ra = float(obs["ra_deg"])
            dec = float(obs["dec_deg"])
        except (KeyError, TypeError, ValueError):
            continue
        jd = jd_from_observation_record(obs)
        if jd is None:
            continue
        jds.append(jd)
        ras.append(ra)
        decs.append(dec)
        m = obs.get("mag")
        try:
            vs.append(float(m) if m is not None and np.isfinite(float(m)) else np.nan)
        except (TypeError, ValueError):
            vs.append(np.nan)
    if not jds:
        return None
    jd_arr = np.asarray(jds, dtype=float)
    ra_arr = np.asarray(ras, dtype=float)
    dec_arr = np.asarray(decs, dtype=float)
    v_arr = np.asarray(vs, dtype=float)
    uniq_jd, inv = np.unique(jd_arr, return_inverse=True)
    nuniq = len(uniq_jd)
    ra_u = np.bincount(inv, weights=ra_arr, minlength=nuniq) / np.bincount(inv, minlength=nuniq)
    dec_u = np.bincount(inv, weights=dec_arr, minlength=nuniq) / np.bincount(inv, minlength=nuniq)
    v_u = np.full(nuniq, np.nan, dtype=float)
    for k in range(nuniq):
        vv = v_arr[inv == k]
        vv = vv[np.isfinite(vv)]
        if vv.size:
            v_u[k] = float(np.mean(vv))
    order = np.argsort(uniq_jd)
    tab = Table()
    tab["datetime_jd"] = uniq_jd[order]
    tab["RA"] = ra_u[order]
    tab["DEC"] = dec_u[order]
    tab["V"] = v_u[order]
    return tab


def load_observations_json(path: str | Path) -> tuple[Any, dict[str, dict], list[str]]:
    """
    Charge *_observations.json.

    Returns
    -------
    eph_table, astrometry_positions, messages
    """
    path = Path(path)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    ok, messages = validate_observations_json(data)
    if not ok:
        raise ValueError("Archive JSON invalide :\n" + "\n".join(messages))
    obs_list = data.get("observations") or []
    eph = observations_json_to_ephemeris_table(obs_list)
    positions: dict[str, dict] = {}
    for obs in obs_list:
        if not isinstance(obs, dict):
            continue
        fn = str(obs.get("filename") or "").strip()
        if not fn:
            continue
        try:
            ra = float(obs["ra_deg"])
            dec = float(obs["dec_deg"])
        except (KeyError, TypeError, ValueError):
            continue
        jd = jd_from_observation_record(obs)
        positions[fn] = {
            "ra_deg": ra,
            "dec_deg": dec,
            "jd_utc": jd,
            "mag": obs.get("mag"),
        }
    return eph, positions, messages


def observation_time_range(fits_paths: list[Path]) -> Optional[tuple[Any, Any]]:
    """(t_start, t_stop) Time UTC couvrant les images (± marge), ou None."""
    if Time is None or not fits_paths:
        return None
    try:
        from astropy.io import fits
    except ImportError:
        return None
    jds: list[float] = []
    for p in fits_paths:
        try:
            with fits.open(p) as hdul:
                jd = jd_from_fits_header(hdul[0].header)
            if jd is not None:
                jds.append(jd)
        except Exception:
            continue
    if not jds:
        return None
    t0 = Time(min(jds) - 0.02, format="jd", scale="utc")
    t1 = Time(max(jds) + 0.02, format="jd", scale="utc")
    return t0, t1


def fetch_horizons_ephemeris(
    target_id: str,
    *,
    location: Any,
    t_start: Any,
    t_stop: Any,
    step: str = "2m",
) -> Any:
    """Requête JPL Horizons → Table (datetime_jd, RA, DEC, V, …)."""
    if Horizons is None or Table is None:
        raise RuntimeError("astroquery.jplhorizons / astropy.table indisponibles.")
    step_value = (step or "2m").strip()
    if step_value and step_value[-1].isdigit():
        step_value = f"{step_value}m"
    quantities_full = "1,9,20,23,24,25"
    obj = Horizons(
        id=target_id,
        location=location,
        epochs={"start": t_start.isot, "stop": t_stop.isot, "step": step_value},
    )
    eph_table = obj.ephemerides(quantities=quantities_full)
    if eph_table is None or len(eph_table) == 0:
        raise ValueError("Aucune éphéméride retournée par JPL Horizons.")

    eph_data = Table()
    if "datetime_jd" in eph_table.colnames:
        eph_data["datetime_jd"] = eph_table["datetime_jd"]
    else:
        datetime_jd_list = []
        for dt_str in eph_table["datetime_str"]:
            dt_str_clean = str(dt_str).strip()
            try:
                dt = datetime.strptime(dt_str_clean, "%Y-%b-%d %H:%M:%S.%f")
            except ValueError:
                dt = datetime.strptime(dt_str_clean, "%Y-%b-%d %H:%M:%S")
            datetime_jd_list.append(Time(dt, scale="utc").jd)
        eph_data["datetime_jd"] = datetime_jd_list

    if hasattr(eph_table["RA"], "deg"):
        eph_data["RA"] = eph_table["RA"].deg
    else:
        eph_data["RA"] = np.array([float(ra) for ra in eph_table["RA"]])
    if hasattr(eph_table["DEC"], "deg"):
        eph_data["DEC"] = eph_table["DEC"].deg
    else:
        eph_data["DEC"] = np.array([float(dec) for dec in eph_table["DEC"]])

    if "V" in eph_table.colnames:
        eph_data["V"] = eph_table["V"]
    else:
        eph_data["V"] = np.full(len(eph_data), 99.0)

    def _get_col(table, *names):
        cols_lower = {c.lower(): c for c in table.colnames}
        for name in names:
            key = name.lower()
            if key in cols_lower:
                return table[cols_lower[key]]
        return None

    for dest, names in (
        ("delta", ("delta",)),
        ("deldot", ("deldot",)),
        ("S-brt", ("S-brt", "SBR", "S_BRT", "surf_brt")),
        ("S-O-T", ("S-O-T", "elong", "ELONG")),
    ):
        col = _get_col(eph_table, *names)
        if col is not None:
            eph_data[dest] = col

    logger.info("Horizons : %d points pour %s", len(eph_data), target_id)
    return eph_data


def horizons_location(obs_code: str) -> Any:
    """Code MPC ou dict lon/lat/elev_km depuis config.OBSERVATORY."""
    code = (obs_code or "").strip().upper()
    if code:
        return code
    try:
        import config

        lon = float(config.OBSERVATORY["lon"])
        lat = float(config.OBSERVATORY["lat"])
        elev_km = float(config.OBSERVATORY["elev"]) / 1000.0
        return {"lon": lon, "lat": lat, "elevation": elev_km}
    except Exception as exc:
        raise ValueError(
            "Code MPC vide et config.OBSERVATORY indisponible."
        ) from exc
