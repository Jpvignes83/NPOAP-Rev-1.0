# -*- coding: utf-8 -*-
"""Catalogues Observation de la Nuit (Qt) — logique pure sans Tk.

MPC / AAVSO / NASA TAP / ExoClock / ETD / Astro-COLIBRI + filtre Lune.
Miroir de ``gui.night_observation_tab`` (parties métier).
"""

from __future__ import annotations

import csv
import io
import logging
import math
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

import pytz
import requests
from astropy import units as u
from astropy.coordinates import AltAz, EarthLocation, SkyCoord, get_body, get_sun
from astropy.time import Time

from gui_qt.night_observation.models import (
    EXO_ASTRO_SUN_ALT_DEG,
    EphemerisObject,
    NightEphemerides,
)

logger = logging.getLogger(__name__)

try:
    from core.astro_colibri_client import AstroColibriClient

    ASTRO_COLIBRI_AVAILABLE = True
except Exception:
    AstroColibriClient = None  # type: ignore[misc, assignment]
    ASTRO_COLIBRI_AVAILABLE = False

try:
    import exoclock

    EXOCLOCK_MODULE_AVAILABLE = True
except Exception:
    exoclock = None
    EXOCLOCK_MODULE_AVAILABLE = False

EXOCLOCK_AVAILABLE = True

NASA_EXOARCHIVE_TAP_SYNC = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
NASA_EXOPLANET_LOCAL_CSV = "nasa_exoplanet_transits.csv"
ETD_EXOPLANETS_URL = "https://var.astro.cz/fr/Exoplanets"
ETD_SEARCH_API_URL = "https://var.astro.cz/api/Search/Exoplanets"
EXOPLANET_PROVIDER_NASA = "nasa"
EXOPLANET_PROVIDER_EXOCLOCK = "exoclock"
EXOPLANET_PROVIDER_ETD = "etd"

EXO_TRANSIT_MIN_ALT_DEG = 25.0
NIGHT_MOON_MIN_SEPARATION_DEG = 50.0
R_EARTH_OVER_R_SUN = 6.3781e6 / 6.957e8
R_JUP_OVER_R_SUN = 7.1492e7 / 6.957e8

MPC_NEA_URL = "https://www.minorplanetcenter.net/iau/MPCORB/NEA.txt"
MPC_COMET_URL = "https://minorplanetcenter.net/iau/MPCORB/AllCometEls.txt"
AAVSO_INDEX_URL = "https://targettool.aavso.org/TargetTool/default/index.csv?ev=on&settype=true"


# ---------------------------------------------------------------------------
# Helpers géométrie / noms
# ---------------------------------------------------------------------------


def moon_object_separation_deg_icrs(
    ra_deg: float, dec_deg: float, obstime: Time, location: EarthLocation
) -> float:
    coord = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg, frame="icrs")
    moon = get_body("moon", obstime, location=location)
    return float(coord.separation(moon).deg)


def moon_phase_french_name_and_illumination(t_utc: datetime) -> Tuple[str, float, float]:
    if t_utc.tzinfo is None:
        t_utc = pytz.UTC.localize(t_utc)
    else:
        t_utc = t_utc.astimezone(pytz.UTC)
    t_ast = Time(t_utc)
    sun = get_sun(t_ast)
    moon = get_body("moon", t_ast, location=None)
    elong = float(sun.separation(moon).deg)
    illumination = 0.5 * (1.0 - math.cos(math.radians(elong)))
    e = elong % 360.0
    if e < 22.5 or e >= 337.5:
        name = "Nouvelle lune"
    elif e < 67.5:
        name = "Premier croissant"
    elif e < 112.5:
        name = "Premier quartier"
    elif e < 157.5:
        name = "Gibbeuse croissante"
    elif e < 202.5:
        name = "Pleine lune"
    elif e < 247.5:
        name = "Gibbeuse décroissante"
    elif e < 292.5:
        name = "Dernier quartier"
    else:
        name = "Dernier croissant"
    return name, illumination, elong


def declination_bounds_for_latitude(lat_deg: float) -> Tuple[float, float]:
    return max(-90.0, lat_deg - 90.0), min(90.0, lat_deg + 90.0)


def build_nasa_exoplanet_tap_adql(dec_min: float, dec_max: float) -> str:
    return (
        "SELECT pl_name, ra, dec, sy_vmag, sy_gaiamag, sy_jmag, sy_kmag, pl_orbper, pl_tranmid, "
        "pl_trandur, pl_ratror, pl_rade, pl_radj, st_rad FROM pscomppars "
        f"WHERE tran_flag=1 AND dec >= {dec_min:.6f} AND dec <= {dec_max:.6f}"
    )


def host_star_magnitude_from_nasa_row(row: dict) -> Optional[float]:
    for key in ("sy_vmag", "sy_gaiamag", "sy_jmag", "sy_kmag"):
        raw = row.get(key)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            x = float(raw)
            if math.isfinite(x) and -4.0 <= x <= 25.0:
                return x
        except (TypeError, ValueError):
            continue
    return None


def transitdepthcalc_percent_from_row(row: dict) -> float:
    def _pos_float(key: str) -> Optional[float]:
        v = row.get(key)
        if v is None or str(v).strip() == "":
            return None
        try:
            x = float(v)
            return x if x > 0 else None
        except (TypeError, ValueError):
            return None

    st_rad_solar = _pos_float("st_rad") or 1.0
    rat = _pos_float("pl_ratror")
    if rat is not None:
        rp_over_rs = rat
    else:
        pl_rade = _pos_float("pl_rade")
        pl_radj = _pos_float("pl_radj")
        if pl_rade is not None:
            rp_over_rs = pl_rade * R_EARTH_OVER_R_SUN / st_rad_solar
        elif pl_radj is not None:
            rp_over_rs = pl_radj * R_JUP_OVER_R_SUN / st_rad_solar
        else:
            return 0.0
    return 100.0 * rp_over_rs * rp_over_rs


def parse_ra_dec(ra_str: str, dec_str: str) -> Tuple[Optional[float], Optional[float]]:
    ra_deg = None
    try:
        if not ra_str or not isinstance(ra_str, str):
            return None, None
        ra_clean = ra_str.strip().replace("h", " ").replace("m", " ").replace("s", " ").strip()
        parts = ra_clean.split()
        if len(parts) >= 3:
            hours = float(parts[0]) + float(parts[1]) / 60.0 + float(parts[2]) / 3600.0
            ra_deg = hours * 15.0
        elif len(parts) == 2:
            ra_deg = (float(parts[0]) + float(parts[1]) / 60.0) * 15.0
        elif len(parts) == 1:
            ra_deg = float(parts[0]) * 15.0
    except (ValueError, IndexError):
        pass

    dec_deg = None
    try:
        if not dec_str or not isinstance(dec_str, str):
            return ra_deg, None
        dec_clean = (
            dec_str.strip()
            .replace("d", " ")
            .replace("°", " ")
            .replace("'", " ")
            .replace('"', " ")
            .replace("m", " ")
            .replace("s", " ")
            .strip()
        )
        parts = dec_clean.split()
        if len(parts) >= 3:
            deg = float(parts[0])
            m = float(parts[1])
            s = float(parts[2])
            sign = 1.0 if deg >= 0 else -1.0
            dec_deg = deg + sign * m / 60.0 + sign * s / 3600.0
        elif len(parts) == 2:
            deg = float(parts[0])
            m = float(parts[1])
            sign = 1.0 if deg >= 0 else -1.0
            dec_deg = deg + sign * m / 60.0
        elif len(parts) == 1:
            dec_deg = float(parts[0])
    except (ValueError, IndexError):
        pass
    return ra_deg, dec_deg


def normalize_exoplanet_name(name: str) -> str:
    txt = " ".join(str(name or "").strip().split())
    if not txt:
        return txt
    return re.sub(r"^(.+?\d)\s+([a-z])$", r"\1\2", txt, flags=re.IGNORECASE)


def comet_mpes_designation_from_mpc_line(line: str) -> Optional[str]:
    s = line.strip()
    if len(s) < 8:
        return None
    tokens = s.split()
    if not tokens:
        return None
    for i, t in enumerate(tokens):
        if not re.fullmatch(r"(19|20)\d{6}", t):
            continue
        j = i + 1
        for _ in range(2):
            if j < len(tokens) and re.match(
                r"^[-+]?\d+(\.\d+)?([eE][-+]?\d+)?$", tokens[j]
            ):
                j += 1
        parts: List[str] = []
        while j < len(tokens):
            tj = tokens[j]
            if tj == "MPEC" or tj == "MPC" or tj.startswith("MPC") or re.match(r"^\d+,$", tj):
                break
            parts.append(tj)
            j += 1
        if parts and "/" in " ".join(parts):
            return " ".join(parts)
    m = re.match(r"^0*(\d+)P$", tokens[0], re.I)
    if m:
        base = f"{m.group(1)}P"
        if len(tokens) > 1 and len(tokens[1]) == 1 and tokens[1].isalpha():
            return f"{base}-{tokens[1].upper()}"
        return base
    for i, tok in enumerate(tokens):
        if tok.startswith(("C/", "D/", "X/")) or (tok.startswith("P/") and len(tok) > 2):
            parts = [tok]
            j = i + 1
            while j < len(tokens):
                tj = tokens[j]
                if tj in ("MPEC", "MPC") or tj.startswith("MPC") or re.match(r"^\d+,$", tj):
                    break
                if re.fullmatch(r"[-+]?\d+\.\d+", tj):
                    break
                if re.fullmatch(r"-?\d{1,5}", tj) or (
                    re.fullmatch(r"[A-Za-z]\d*", tj) and len(tj) <= 6
                ):
                    parts.append(tj)
                    j += 1
                    continue
                break
            cand = " ".join(parts).strip()
            if "/" in cand and len(cand) > 3:
                return cand
    return None


def _to_float_or_none(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        txt = str(value).strip()
        if txt == "":
            return None
        return float(txt)
    except (TypeError, ValueError):
        return None


def _nested_get(data: dict, *path: str):
    cur: Any = data
    for key in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
        if cur is None:
            return None
    return cur


# ---------------------------------------------------------------------------
# Téléchargements
# ---------------------------------------------------------------------------


def download_mpc_catalogs(mpc_dir: Path) -> Tuple[Path, Path]:
    mpc_dir.mkdir(parents=True, exist_ok=True)
    nea_file = mpc_dir / "NEA.txt"
    comet_file = mpc_dir / "AllCometEls.txt"
    r1 = requests.get(MPC_NEA_URL, timeout=120)
    if r1.status_code == 200:
        nea_file.write_bytes(r1.content)
    else:
        logger.warning("MPC NEA HTTP %s", r1.status_code)
    r2 = requests.get(MPC_COMET_URL, timeout=120)
    if r2.status_code == 200:
        comet_file.write_bytes(r2.content)
    else:
        logger.warning("MPC comètes HTTP %s", r2.status_code)
    return nea_file, comet_file


def download_aavso_index(aavso_dir: Path) -> Path:
    aavso_dir.mkdir(parents=True, exist_ok=True)
    index_csv = aavso_dir / "index.csv"
    response = requests.get(AAVSO_INDEX_URL, timeout=60)
    response.raise_for_status()
    content = response.text
    if not content.strip():
        raise ValueError("Réponse AAVSO vide")
    index_csv.write_text(content, encoding="utf-8")
    return index_csv


def fetch_nasa_exoplanet_tap_rows(dec_min: float, dec_max: float) -> List[dict]:
    adql = build_nasa_exoplanet_tap_adql(dec_min, dec_max)
    response = requests.get(
        NASA_EXOARCHIVE_TAP_SYNC,
        params={"query": adql, "format": "csv"},
        timeout=180,
    )
    response.raise_for_status()
    text = response.text.strip()
    if not text:
        return []
    return list(csv.DictReader(io.StringIO(text)))


def probe_etd_authentication() -> bool:
    try:
        api_probe = requests.get(f"{ETD_SEARCH_API_URL}?pageId=1&pageSize=1", timeout=20)
        if api_probe.status_code == 401:
            return False
        return api_probe.status_code == 200
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Chargeurs
# ---------------------------------------------------------------------------


def load_aavso_objects(index_path: Path) -> List[EphemerisObject]:
    if not index_path.exists():
        return []
    objects: List[EphemerisObject] = []
    with open(index_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                var_type = row.get("Var. Type", row.get("Var.Type", "")).strip()
                if "EB" not in var_type and "EA" not in var_type:
                    continue
                name = row.get("Star Name", "").strip()
                if not name:
                    continue
                ra_str = row.get("RA (J2000.0)", row.get("RA(J2000.0)", row.get("RA", "")))
                dec_str = row.get(
                    "Dec (J2000.0)", row.get("Dec(J2000.0)", row.get("Dec", row.get("DEC", "")))
                )
                if not ra_str or not dec_str:
                    continue
                ra, dec = parse_ra_dec(ra_str, dec_str)
                if ra is None or dec is None:
                    continue
                mag_str = row.get("Max Mag", row.get("MaxMag", row.get("Magnitude", "")))
                magnitude = None
                if mag_str:
                    try:
                        mag_parts = mag_str.strip().split()
                        if mag_parts and mag_parts[0].lower() != "none":
                            mag_val = float(mag_parts[0])
                            if mag_val > 15.0:
                                continue
                            magnitude = mag_val
                    except (ValueError, IndexError):
                        pass
                objects.append(
                    EphemerisObject(
                        name=name,
                        ra=ra,
                        dec=dec,
                        magnitude=magnitude,
                        obj_type="eclipsing_binary",
                    )
                )
            except Exception:
                continue
    logger.info("%s binaires AAVSO chargées", len(objects))
    return objects


def parse_mpc_response(
    content: str, designation: str, obj_type: str
) -> Tuple[Optional[EphemerisObject], str]:
    ra = None
    dec = None
    mag = None
    for line in content.strip().split("\n"):
        line_stripped = line.strip()
        if len(line_stripped) <= 50:
            continue
        if not (
            re.match(r"\d{4}\s+\d{1,2}\s+\d{1,2}", line_stripped)
            or re.match(r"\d{1,2}\s+\d{2}", line_stripped)
        ):
            continue
        parts = line_stripped.split()
        if len(parts) < 8:
            continue
        try:
            idx = 0
            if len(parts) >= 3 and parts[0].isdigit() and len(parts[0]) == 4:
                idx = 3
            if idx < len(parts) and parts[idx].isdigit() and len(parts[idx]) == 6:
                idx += 1
            elif idx < len(parts) and parts[idx].isdigit() and len(parts[idx]) <= 2:
                idx += 2
            if idx + 2 < len(parts):
                ra = (
                    float(parts[idx])
                    + float(parts[idx + 1]) / 60.0
                    + float(parts[idx + 2]) / 3600.0
                ) * 15.0
            if idx + 5 < len(parts):
                dec_str = parts[idx + 3]
                dec_sign = -1 if dec_str.startswith(("-", "−")) else 1
                dec_str = dec_str.lstrip("-").lstrip("−")
                dec = (
                    float(dec_str) * dec_sign
                    + dec_sign * float(parts[idx + 4]) / 60.0
                    + dec_sign * float(parts[idx + 5]) / 3600.0
                )
            for j in range(min(idx + 6, len(parts)), len(parts)):
                try:
                    val = float(parts[j])
                    if 8.0 <= val <= 25.0:
                        mag = val
                        break
                except (ValueError, IndexError):
                    continue
            if ra is not None and dec is not None:
                break
        except (ValueError, IndexError):
            continue

    if ra is None or dec is None:
        return None, "parse_no_coordinates"
    max_mag = 18.0 if obj_type == "asteroid" else 20.0
    if mag and mag > max_mag:
        return None, "parse_magnitude_filter"
    return (
        EphemerisObject(
            name=designation, ra=ra, dec=dec, magnitude=mag, obj_type=obj_type
        ),
        "ok",
    )


def get_mpc_ephemeris_for_object(
    designation: str,
    obs_date: datetime,
    location: EarthLocation,
    obj_type: str = "asteroid",
) -> Tuple[Optional[EphemerisObject], str]:
    try:
        base_url = "https://cgi.minorplanetcenter.net/cgi-bin/mpeph2.cgi"
        geod = location.geodetic
        t0 = Time(obs_date, scale="utc", precision=0)
        params = {
            "ty": "e",
            "TextArea": designation.strip(),
            "uto": "0",
            "igd": "n",
            "ibh": "n",
            "fp": "y",
            "adir": "N",
            "tit": "",
            "bu": "",
            "long": geod[0].deg,
            "lat": geod[1].deg,
            "alt": geod[2].to(u.m).value,
            "d": t0.iso.replace(":", ""),
            "i": "1",
            "u": "d",
            "l": "1",
            "raty": "a",
            "s": "t",
            "m": "h",
        }
        response = requests.post(base_url, data=params, timeout=10)
        if response.status_code != 200:
            return None, f"http_{response.status_code}"
        return parse_mpc_response(response.text, designation, obj_type)
    except requests.Timeout:
        return None, "timeout"
    except requests.RequestException as e:
        return None, f"request_{type(e).__name__}"
    except Exception as e:
        return None, f"request_{type(e).__name__}"


def parse_mpc_orbital_elements(
    file_path: Path,
    obs_date: datetime,
    location: EarthLocation,
    obj_type: str = "asteroid",
    progress: Optional[Callable[[str], None]] = None,
) -> List[EphemerisObject]:
    objects: List[EphemerisObject] = []
    with open(file_path, "r", encoding="latin-1") as f:
        lines = f.readlines()
    header_skip = 3 if obj_type == "asteroid" else 0
    limit = 200 if obj_type == "asteroid" else 100
    for line_num, line in enumerate(lines, 1):
        if line_num <= header_skip or not line.strip():
            continue
        try:
            if obj_type == "asteroid":
                if len(line) < 202:
                    continue
                designation = line[0:7].strip()
                try:
                    h_val = float(line[8:13].strip() or "99")
                except ValueError:
                    continue
                if h_val > 18.5:
                    continue
                mpc_obj, _ = get_mpc_ephemeris_for_object(
                    designation, obs_date, location, "asteroid"
                )
                if mpc_obj:
                    objects.append(mpc_obj)
                    if progress and len(objects) % 10 == 0:
                        progress(f"MPC NEA : {len(objects)} objets…")
                if len(objects) >= limit:
                    break
            else:
                designation = comet_mpes_designation_from_mpc_line(line.rstrip("\n\r"))
                if not designation:
                    continue
                mpc_obj, _ = get_mpc_ephemeris_for_object(
                    designation, obs_date, location, "comet"
                )
                if mpc_obj:
                    objects.append(mpc_obj)
                if len(objects) >= limit:
                    break
        except Exception:
            continue
    return objects


# ---------------------------------------------------------------------------
# Moteur catalogues (nuit)
# ---------------------------------------------------------------------------


class NightCatalogEngine:
    """Orchestration catalogues + filtres pour une nuit / intervalle."""

    def __init__(
        self,
        location: EarthLocation,
        timezone_str: str,
        mpc_dir: Path,
        aavso_dir: Path,
    ) -> None:
        self.location = location
        self.timezone_str = timezone_str
        self.mpc_dir = Path(mpc_dir)
        self.aavso_dir = Path(aavso_dir)
        self.last_exoplanet_provider_counts: dict = {}
        self.etd_authenticated = False

    def night_eph(self) -> NightEphemerides:
        return NightEphemerides(
            latitude=float(self.location.lat.deg),
            longitude=float(self.location.lon.deg),
            elevation=float(self.location.height.to(u.m).value),
        )

    def aavso_index_path(self) -> Path:
        return self.aavso_dir / "index.csv"

    def nasa_csv_path(self) -> Path:
        return self.aavso_dir / NASA_EXOPLANET_LOCAL_CSV

    def catalog_status(self) -> dict[str, str]:
        nea = self.mpc_dir / "NEA.txt"
        comet = self.mpc_dir / "AllCometEls.txt"
        idx = self.aavso_index_path()
        nasa = self.nasa_csv_path()
        return {
            "mpc": (
                f"OK ({nea.name}, {comet.name})"
                if nea.exists() or comet.exists()
                else "Non téléchargé"
            ),
            "aavso": f"OK ({idx.name})" if idx.exists() else "Non téléchargé",
            "nasa": f"OK ({nasa.name})" if nasa.exists() else "Non téléchargé",
        }

    def utc_astronomical_night_segments(
        self, start_date: datetime, end_date: Optional[datetime]
    ) -> List[Tuple[datetime, datetime]]:
        ne = self.night_eph()
        if end_date is None:
            days = [start_date.date()]
        else:
            d0, d1 = start_date.date(), end_date.date()
            if d1 < d0:
                d0, d1 = d1, d0
            days = []
            cur = d0
            while cur <= d1:
                days.append(cur)
                cur += timedelta(days=1)
        segments: List[Tuple[datetime, datetime]] = []
        for d in days:
            obs = datetime.combine(d, datetime.min.time())
            dusk_local, dawn_local, _ = ne.get_astronomical_twilight_bounds(
                obs, self.timezone_str
            )
            segments.append(
                (dusk_local.astimezone(pytz.UTC), dawn_local.astimezone(pytz.UTC))
            )
        return segments

    def exo_observable_from_site_during_nights(
        self,
        ra_deg: float,
        dec_deg: float,
        astro_night_segments_utc: List[Tuple[datetime, datetime]],
        pl_orbper: Optional[float],
        pl_tranmid_jd: Optional[float],
        pl_trandur_h: Optional[float],
    ) -> bool:
        if (
            pl_orbper is None
            or pl_tranmid_jd is None
            or pl_trandur_h is None
            or pl_orbper <= 0
            or pl_trandur_h <= 0
        ):
            return False
        coord = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg, frame="icrs")
        half_dur_d = (pl_trandur_h / 2.0) / 24.0
        margin_d = 1.0 / 24.0
        for t_dusk_utc, t_dawn_utc in astro_night_segments_utc:
            if t_dawn_utc <= t_dusk_utc:
                continue
            jd_start = float(Time(t_dusk_utc).jd)
            jd_end = float(Time(t_dawn_utc).jd)
            jd_lo = jd_start + half_dur_d + margin_d
            jd_hi = jd_end - half_dur_d - margin_d
            if jd_lo > jd_hi:
                continue
            k_min = math.ceil((jd_lo - pl_tranmid_jd) / pl_orbper)
            k_max = math.floor((jd_hi - pl_tranmid_jd) / pl_orbper)
            if k_min > k_max:
                continue
            for k in range(k_min, k_max + 1):
                t_mid = pl_tranmid_jd + k * pl_orbper
                t1_jd = t_mid - half_dur_d - margin_d
                t2_jd = t_mid + half_dur_d + margin_d
                if t1_jd < jd_start - 1e-9 or t2_jd > jd_end + 1e-9:
                    continue
                ta1 = Time(t1_jd, format="jd")
                ta2 = Time(t2_jd, format="jd")
                alt1 = coord.transform_to(AltAz(obstime=ta1, location=self.location)).alt.deg
                alt2 = coord.transform_to(AltAz(obstime=ta2, location=self.location)).alt.deg
                if alt1 > EXO_TRANSIT_MIN_ALT_DEG and alt2 > EXO_TRANSIT_MIN_ALT_DEG:
                    t_mid_ast = Time(t_mid, format="jd")
                    seps = (
                        moon_object_separation_deg_icrs(
                            ra_deg, dec_deg, ta1, self.location
                        ),
                        moon_object_separation_deg_icrs(
                            ra_deg, dec_deg, t_mid_ast, self.location
                        ),
                        moon_object_separation_deg_icrs(
                            ra_deg, dec_deg, ta2, self.location
                        ),
                    )
                    if min(seps) < NIGHT_MOON_MIN_SEPARATION_DEG:
                        continue
                    return True
        return False

    def object_clear_of_moon(
        self,
        obj: EphemerisObject,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> bool:
        if obj.obj_type not in ("exoplanet", "asteroid", "comet", "transient"):
            return True
        min_sep = NIGHT_MOON_MIN_SEPARATION_DEG
        if obj.obj_type == "exoplanet":
            t0 = obj.exo_pl_tranmid_jd
            p = obj.period
            if t0 is not None and p is not None and p > 0 and start_time and end_time:
                st = start_time if start_time.tzinfo else pytz.UTC.localize(start_time)
                et = end_time if end_time.tzinfo else pytz.UTC.localize(end_time)
                st = st.astimezone(pytz.UTC)
                et = et.astimezone(pytz.UTC)
                jd_start = float(Time(st).jd)
                jd_end = float(Time(et).jd)
                k_min = math.ceil((jd_start - t0) / p)
                k_max = math.floor((jd_end - t0) / p)
                if k_min <= k_max:
                    t_mid_jd = t0 + k_min * p
                    times_ast = [Time(t_mid_jd, format="jd")]
                    tdur_h = obj.exo_pl_trandur_h
                    if tdur_h is not None and tdur_h > 0:
                        half_d = (tdur_h / 2.0) / 24.0
                        margin_d = 1.0 / 24.0
                        times_ast = [
                            Time(t_mid_jd - half_d - margin_d, format="jd"),
                            Time(t_mid_jd, format="jd"),
                            Time(t_mid_jd + half_d + margin_d, format="jd"),
                        ]
                    for t_ast in times_ast:
                        if (
                            moon_object_separation_deg_icrs(
                                obj.ra, obj.dec, t_ast, self.location
                            )
                            < min_sep
                        ):
                            return False
                    return True
        t = obj.alt_max_time
        if t is None:
            return True
        if t.tzinfo is None:
            t = pytz.UTC.localize(t)
        else:
            t = t.astimezone(pytz.UTC)
        return (
            moon_object_separation_deg_icrs(obj.ra, obj.dec, Time(t), self.location)
            >= min_sep
        )

    def load_nasa_exoplanet_objects(
        self, obs_date: datetime, date_end: Optional[datetime] = None
    ) -> List[EphemerisObject]:
        objects: List[EphemerisObject] = []
        lat_deg = float(self.location.lat.deg)
        dec_min, dec_max = declination_bounds_for_latitude(lat_deg)
        segments = self.utc_astronomical_night_segments(obs_date, date_end)
        try:
            rows = fetch_nasa_exoplanet_tap_rows(dec_min, dec_max)
        except Exception as e:
            logger.error("TAP NASA : %s", e, exc_info=True)
            raise
        for row in rows:
            try:
                name = normalize_exoplanet_name((row.get("pl_name") or "").strip())
                if not name:
                    continue
                ra = float(row["ra"])
                dec = float(row["dec"])
                p_orb = (
                    float(row["pl_orbper"])
                    if row.get("pl_orbper") not in (None, "")
                    else None
                )
                tmid = (
                    float(row["pl_tranmid"])
                    if row.get("pl_tranmid") not in (None, "")
                    else None
                )
                tdur = (
                    float(row["pl_trandur"])
                    if row.get("pl_trandur") not in (None, "")
                    else None
                )
            except (KeyError, TypeError, ValueError):
                continue
            if not self.exo_observable_from_site_during_nights(
                ra, dec, segments, p_orb, tmid, tdur
            ):
                continue
            objects.append(
                EphemerisObject(
                    name=name,
                    ra=ra,
                    dec=dec,
                    magnitude=host_star_magnitude_from_nasa_row(row),
                    obj_type="exoplanet",
                    period=p_orb,
                    exo_pl_tranmid_jd=tmid,
                    exo_pl_trandur_h=tdur,
                    exo_transitdepthcalc_pct=transitdepthcalc_percent_from_row(row),
                    exo_source=EXOPLANET_PROVIDER_NASA,
                )
            )
        return objects

    def _exoclock_ra_dec_degrees(
        self, rec: dict
    ) -> Tuple[Optional[float], Optional[float]]:
        ra = _to_float_or_none(
            rec.get("ra")
            or rec.get("ra_deg")
            or rec.get("ra_j2000_deg")
            or _nested_get(rec, "star", "ra_deg")
            or _nested_get(rec, "star", "ra")
        )
        dec = _to_float_or_none(
            rec.get("dec")
            or rec.get("dec_deg")
            or rec.get("dec_j2000_deg")
            or _nested_get(rec, "star", "dec_deg")
            or _nested_get(rec, "star", "dec")
        )
        if ra is not None and dec is not None:
            return ra, dec
        ra_s = rec.get("ra_j2000") or _nested_get(rec, "star", "ra_j2000")
        dec_s = rec.get("dec_j2000") or _nested_get(rec, "star", "dec_j2000")
        if ra_s is not None and dec_s is not None:
            return parse_ra_dec(
                str(ra_s).strip().replace(":", " "),
                str(dec_s).strip().replace(":", " "),
            )
        return None, None

    def _normalize_exoclock_planet_record(self, rec: dict) -> Optional[dict]:
        if not isinstance(rec, dict):
            return None
        name = (
            rec.get("name")
            or rec.get("planet_name")
            or rec.get("pl_name")
            or _nested_get(rec, "planet", "name")
        )
        if not name:
            return None
        ra, dec = self._exoclock_ra_dec_degrees(rec)
        if ra is None or dec is None:
            return None
        period = _to_float_or_none(
            rec.get("pl_orbper")
            or rec.get("ephem_period")
            or rec.get("period_days")
            or _nested_get(rec, "planet", "ephem_period")
            or _nested_get(rec, "planet", "period")
        )
        tmid = _to_float_or_none(
            rec.get("pl_tranmid")
            or rec.get("ephem_mid_time")
            or rec.get("t0_bjd_tdb")
            or _nested_get(rec, "planet", "ephem_mid_time")
            or _nested_get(rec, "planet", "mid_time")
        )
        tdur = _to_float_or_none(
            rec.get("pl_trandur")
            or rec.get("duration_hours")
            or rec.get("transit_duration_h")
            or rec.get("transit_duration")
            or _nested_get(rec, "planet", "transit_duration")
            or _nested_get(rec, "planet", "duration")
        )
        if tdur is not None and tdur > 24.0:
            tdur = tdur / 60.0
        rp_over_rs = _to_float_or_none(
            rec.get("pl_ratror")
            or rec.get("rp_over_rs")
            or rec.get("tess_rp_over_rs")
            or _nested_get(rec, "planet", "rp_over_rs")
        )
        depth_pct = None
        if rp_over_rs is not None and rp_over_rs > 0:
            depth_pct = 100.0 * rp_over_rs * rp_over_rs
        else:
            depth_mmag = _to_float_or_none(rec.get("depth_r_mmag"))
            if depth_mmag is not None and depth_mmag > 0:
                depth_pct = depth_mmag / 10.0
        mag = _to_float_or_none(
            rec.get("sy_vmag")
            or rec.get("sy_gaiamag")
            or rec.get("vmag")
            or rec.get("v_mag")
            or rec.get("Vmag")
            or rec.get("r_mag")
            or rec.get("brightness")
            or _nested_get(rec, "star", "vmag")
            or _nested_get(rec, "star", "mag")
        )
        if mag is not None and (not math.isfinite(mag) or mag < -4.0 or mag > 25.0):
            mag = None
        return {
            "name": str(name).strip(),
            "ra": ra,
            "dec": dec,
            "period": period,
            "tmid": tmid,
            "tdur_h": tdur,
            "depth_pct": depth_pct,
            "mag": mag,
        }

    def _fetch_exoclock_catalog_records(self) -> List[dict]:
        try:
            from core.exoplanetpie_pipeline import fetch_exoclock_planets_catalog

            catalog = fetch_exoclock_planets_catalog()
            return [v for v in catalog.values() if isinstance(v, dict)]
        except Exception as e:
            logger.warning("ExoClock HTTP : %s", e)
        if not EXOCLOCK_MODULE_AVAILABLE:
            return []
        try:
            raw = exoclock.get_all_planets()
        except Exception as e:
            logger.warning("ExoClock module : %s", e)
            return []
        if isinstance(raw, list):
            return raw
        if isinstance(raw, dict):
            if isinstance(raw.get("planets"), list):
                return raw["planets"]
            return list(raw.values())
        return []

    def load_exoclock_exoplanet_objects(
        self, obs_date: datetime, date_end: Optional[datetime] = None
    ) -> List[EphemerisObject]:
        objects: List[EphemerisObject] = []
        segments = self.utc_astronomical_night_segments(obs_date, date_end)
        for rec in self._fetch_exoclock_catalog_records():
            if isinstance(rec, str) and EXOCLOCK_MODULE_AVAILABLE:
                try:
                    rec = exoclock.get_planet(rec)
                except Exception:
                    continue
            norm = self._normalize_exoclock_planet_record(rec)  # type: ignore[arg-type]
            if norm is None:
                continue
            if not self.exo_observable_from_site_during_nights(
                norm["ra"],
                norm["dec"],
                segments,
                norm["period"],
                norm["tmid"],
                norm["tdur_h"],
            ):
                continue
            objects.append(
                EphemerisObject(
                    name=normalize_exoplanet_name(norm["name"]),
                    ra=norm["ra"],
                    dec=norm["dec"],
                    magnitude=norm["mag"],
                    obj_type="exoplanet",
                    period=norm["period"],
                    exo_pl_tranmid_jd=norm["tmid"],
                    exo_pl_trandur_h=norm["tdur_h"],
                    exo_transitdepthcalc_pct=norm["depth_pct"],
                    exo_source=EXOPLANET_PROVIDER_EXOCLOCK,
                )
            )
        return objects

    def load_etd_exoplanet_objects(
        self, obs_date: datetime, date_end: Optional[datetime] = None
    ) -> List[EphemerisObject]:
        if not self.etd_authenticated:
            return []
        objects: List[EphemerisObject] = []
        segments = self.utc_astronomical_night_segments(obs_date, date_end)
        try:
            import pandas as pd

            response = requests.get(ETD_EXOPLANETS_URL, timeout=60)
            response.raise_for_status()
            tables = pd.read_html(io.StringIO(response.text))
        except Exception as e:
            logger.warning("ETD : %s", e)
            return []
        etd_table = None
        for t in tables:
            cols = {str(c).strip().lower() for c in t.columns}
            if "nom" in cols and "ascension droite" in cols and "déclinaison" in cols:
                etd_table = t
                break
        if etd_table is None:
            return []
        for _, row in etd_table.iterrows():
            try:
                name = normalize_exoplanet_name(str(row.get("Nom", "")).strip())
                if not name or name.lower() == "nan":
                    continue
                ra, dec = parse_ra_dec(
                    str(row.get("Ascension droite", "")).strip(),
                    str(row.get("Déclinaison", "")).strip(),
                )
                if ra is None or dec is None:
                    continue
                mag = _to_float_or_none(row.get("Luminosité (Mag)"))
                period = _to_float_or_none(row.get("Période"))
                tmid = _to_float_or_none(row.get("Époch"))
                dur_min = _to_float_or_none(row.get("Durée (m)"))
                tdur_h = (dur_min / 60.0) if dur_min is not None else None
                depth_pct = _to_float_or_none(row.get("Profondeur (%)"))
            except Exception:
                continue
            if not self.exo_observable_from_site_during_nights(
                ra, dec, segments, period, tmid, tdur_h
            ):
                continue
            objects.append(
                EphemerisObject(
                    name=name,
                    ra=ra,
                    dec=dec,
                    magnitude=mag,
                    obj_type="exoplanet",
                    period=period,
                    exo_pl_tranmid_jd=tmid,
                    exo_pl_trandur_h=tdur_h,
                    exo_transitdepthcalc_pct=depth_pct,
                    exo_source=EXOPLANET_PROVIDER_ETD,
                )
            )
        return objects

    def load_exoplanet_objects(
        self, obs_date: datetime, date_end: Optional[datetime] = None
    ) -> List[EphemerisObject]:
        providers = [EXOPLANET_PROVIDER_EXOCLOCK, EXOPLANET_PROVIDER_NASA]
        if self.etd_authenticated:
            providers.append(EXOPLANET_PROVIDER_ETD)
        all_objects: List[EphemerisObject] = []
        counts: dict = {}
        for provider in providers:
            if provider == EXOPLANET_PROVIDER_NASA:
                objs = self.load_nasa_exoplanet_objects(obs_date, date_end)
            elif provider == EXOPLANET_PROVIDER_EXOCLOCK:
                objs = self.load_exoclock_exoplanet_objects(obs_date, date_end)
            else:
                objs = self.load_etd_exoplanet_objects(obs_date, date_end)
            counts[provider] = len(objs)
            all_objects.extend(objs)

        deduped: List[EphemerisObject] = []
        seen: dict = {}

        def _key(name: str) -> str:
            return re.sub(r"[^a-z0-9]", "", (name or "").strip().lower())

        for obj in all_objects:
            key = _key(obj.name)
            if not key:
                continue
            if key not in seen:
                seen[key] = obj
                deduped.append(obj)
                continue
            kept = seen[key]
            obj_src = (obj.exo_source or "").lower()
            kept_src = (kept.exo_source or "").lower()
            if obj_src == EXOPLANET_PROVIDER_EXOCLOCK and kept_src != EXOPLANET_PROVIDER_EXOCLOCK:
                kept.exo_source = EXOPLANET_PROVIDER_EXOCLOCK
            if obj.magnitude is not None:
                if kept.magnitude is None or (
                    obj_src == EXOPLANET_PROVIDER_NASA
                    and kept_src != EXOPLANET_PROVIDER_NASA
                ):
                    kept.magnitude = obj.magnitude
            if kept.period is None and obj.period is not None:
                kept.period = obj.period
            if kept.exo_pl_tranmid_jd is None and obj.exo_pl_tranmid_jd is not None:
                kept.exo_pl_tranmid_jd = obj.exo_pl_tranmid_jd
            if kept.exo_pl_trandur_h is None and obj.exo_pl_trandur_h is not None:
                kept.exo_pl_trandur_h = obj.exo_pl_trandur_h
            if (
                kept.exo_transitdepthcalc_pct is None
                and obj.exo_transitdepthcalc_pct is not None
            ):
                kept.exo_transitdepthcalc_pct = obj.exo_transitdepthcalc_pct

        with_mag = [o for o in deduped if o.magnitude is not None]
        self.last_exoplanet_provider_counts = {
            **counts,
            "total_before_dedup": len(all_objects),
            "total_after_dedup": len(deduped),
            "total_with_magnitude": len(with_mag),
            "dropped_missing_magnitude": len(deduped) - len(with_mag),
        }
        return with_mag

    def fetch_mpc_objects(
        self,
        obs_date: datetime,
        want_asteroids: bool,
        want_comets: bool,
        progress: Optional[Callable[[str], None]] = None,
    ) -> List[EphemerisObject]:
        objects: List[EphemerisObject] = []
        nea = self.mpc_dir / "NEA.txt"
        comet = self.mpc_dir / "AllCometEls.txt"
        if want_asteroids and nea.exists():
            if progress:
                progress("Analyse NEA (MPC)…")
            objects.extend(
                parse_mpc_orbital_elements(
                    nea, obs_date, self.location, "asteroid", progress
                )
            )
        if want_comets and comet.exists():
            if progress:
                progress("Analyse comètes (MPC)…")
            objects.extend(
                parse_mpc_orbital_elements(
                    comet, obs_date, self.location, "comet", progress
                )
            )
        return objects

    def fetch_colibri_transients(
        self, uid: str, date_start: str, date_end: str
    ) -> List[dict]:
        if not ASTRO_COLIBRI_AVAILABLE or AstroColibriClient is None:
            raise RuntimeError("Module Astro-COLIBRI indisponible")
        client = AstroColibriClient(uid=uid)
        return (
            client.latest_transients(
                time_min=f"{date_start}T00:00:00",
                time_max=f"{date_end}T23:59:59",
            )
            or []
        )

    def collect_objects(
        self,
        obs_date: datetime,
        date_end: Optional[datetime],
        *,
        asteroids: bool,
        comets: bool,
        exoplanets: bool,
        eclipsing_binaries: bool,
        progress: Optional[Callable[[str], None]] = None,
    ) -> List[EphemerisObject]:
        objects: List[EphemerisObject] = []
        self.etd_authenticated = probe_etd_authentication()
        if eclipsing_binaries:
            if progress:
                progress("Chargement AAVSO…")
            objects.extend(load_aavso_objects(self.aavso_index_path()))
        if exoplanets:
            if progress:
                progress("Chargement exoplanètes (NASA / ExoClock / ETD)…")
            objects.extend(self.load_exoplanet_objects(obs_date, date_end))
        if asteroids or comets:
            objects.extend(
                self.fetch_mpc_objects(obs_date, asteroids, comets, progress)
            )
        return objects

    def download_nasa_exoplanet_csv(
        self, obs_date: datetime, date_end: Optional[datetime] = None
    ) -> Tuple[Path, int]:
        """TAP NASA + filtre nuit → ``nasa_exoplanet_transits.csv`` (miroir Tk)."""
        lat_deg = float(self.location.lat.deg)
        dec_min, dec_max = declination_bounds_for_latitude(lat_deg)
        segments = self.utc_astronomical_night_segments(obs_date, date_end)
        rows = fetch_nasa_exoplanet_tap_rows(dec_min, dec_max)
        fieldnames = [
            "pl_name",
            "ra",
            "dec",
            "sy_vmag",
            "sy_gaiamag",
            "sy_jmag",
            "sy_kmag",
            "pl_orbper",
            "pl_tranmid",
            "pl_trandur",
            "transitdepthcalc",
        ]
        kept: List[dict] = []
        for row in rows:
            try:
                ra = float(row["ra"])
                dec = float(row["dec"])
                p_orb = (
                    float(row["pl_orbper"])
                    if row.get("pl_orbper") not in (None, "")
                    else None
                )
                tmid = (
                    float(row["pl_tranmid"])
                    if row.get("pl_tranmid") not in (None, "")
                    else None
                )
                tdur = (
                    float(row["pl_trandur"])
                    if row.get("pl_trandur") not in (None, "")
                    else None
                )
            except (KeyError, TypeError, ValueError):
                continue
            if not self.exo_observable_from_site_during_nights(
                ra, dec, segments, p_orb, tmid, tdur
            ):
                continue
            rec = {k: row.get(k, "") for k in fieldnames if k != "transitdepthcalc"}
            rec["transitdepthcalc"] = str(transitdepthcalc_percent_from_row(row))
            kept.append(rec)
        out_path = self.nasa_csv_path()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            w.writeheader()
            w.writerows(kept)
        return out_path, len(kept)
