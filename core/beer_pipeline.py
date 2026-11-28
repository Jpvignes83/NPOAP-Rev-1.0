# -*- coding: utf-8 -*-
"""
Pipeline BEER (Beaming + Ellipsoidal + Reflection) pour courbes de phase.

Modèle Fourier ordre 1 (Faigler & Mazeh 2011 ; convention φ=0 au mid-transit) :

    F(φ) = 1
         + A_b * sin(2πφ)
         − A_e * cos(4πφ)
         − A_r * cos(2πφ − δ)

Livrables : A_b / A_e / A_r, Ag effectif, Tb (bande), test Mp (beam vs ellip vs RV),
scores / probabilités de détection des trois composantes.

Entrée : CSV ``time, flux[, flux_err]`` (BJD) ou arrays ; option lightkurve Kepler/TESS.
"""

from __future__ import annotations

import concurrent.futures
import logging
import re
import threading
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence, Tuple, Union

import numpy as np

logger = logging.getLogger(__name__)

# Timeouts MAST / lightkurve (Windows : search par nom peut rester bloqué sans limite).
DEFAULT_LK_RESOLVE_TIMEOUT_S = 30
DEFAULT_LK_SEARCH_TIMEOUT_S = 120
DEFAULT_LK_DOWNLOAD_TIMEOUT_S = 600
DEFAULT_LK_PER_FILE_TIMEOUT_S = 120


class LightkurveCancelled(Exception):
    """Annulation utilisateur pendant search/download lightkurve."""


class LightkurveTimeout(TimeoutError):
    """Timeout explicite sur une étape lightkurve / MAST."""

# Constantes astrophysiques (SI / unités usuelles)
C_MS = 299_792_458.0
G_M3_KG_S2 = 6.67430e-11
M_SUN_KG = 1.98847e30
M_JUP_KG = 1.89813e27
R_SUN_M = 6.957e8
R_JUP_M = 7.1492e7
AU_M = 1.495978707e11
DAY_S = 86400.0

# Facteurs BEER par défaut (optique Kepler/TESS-ish)
DEFAULT_ALPHA_BEAM = -1.3  # d ln Fν / d ln ν → (3−α) ≈ 4.3
DEFAULT_F_ELL = 1.5  # facteur marée / gravity-darkening ordre 1
DEFAULT_LAMBDA_NM = 600.0  # bande effective Kepler ~600 nm ; TESS ~800 nm

# Offsets lightkurve / MAST : TIME relatif → BJD_TDB
KEPLER_BKJD_OFFSET = 2_454_833.0  # BKJD = BJD − 2454833
TESS_BTJD_OFFSET = 2_457_000.0  # BTJD = BJD − 2457000


@dataclass
class BeerEphemeris:
    """Éphémérides / géométrie pour le fit."""

    period_d: float
    t0_bjd: float
    a_over_rs: float = 4.15
    rp_over_rs: float = 0.077
    inclination_deg: float = 83.1
    mstar_msun: float = 1.47
    rstar_rsun: float = 1.84
    teff_k: float = 6350.0
    transit_half_phase: float = 0.04
    occultation_half_phase: float = 0.04
    k_rv_ms: Optional[float] = None  # K RV si disponible (m/s)
    mp_rv_mjup: Optional[float] = None
    alpha_beam: float = DEFAULT_ALPHA_BEAM
    f_ell: float = DEFAULT_F_ELL
    lambda_nm: float = DEFAULT_LAMBDA_NM
    phase_offset_deg_max: float = 30.0


@dataclass
class BeerFitResult:
    """Sorties du fit BEER + dérivés."""

    a_b_ppm: float
    a_e_ppm: float
    a_r_ppm: float
    delta_deg: float
    a_b_err_ppm: float
    a_e_err_ppm: float
    a_r_err_ppm: float
    delta_err_deg: float
    baseline: float
    chi2: float
    chi2_red: float
    n_points: int
    snr_b: float
    snr_e: float
    snr_r: float
    prob_b: float
    prob_e: float
    prob_r: float
    ag_eff: float
    ag_err: float
    tb_day_k: float
    tb_night_k: float
    mp_beam_mjup: float
    mp_ellip_mjup: float
    mp_rv_mjup: Optional[float]
    mp_test: Dict[str, Any] = field(default_factory=dict)
    phase: Optional[np.ndarray] = None
    flux_oot: Optional[np.ndarray] = None
    flux_err_oot: Optional[np.ndarray] = None
    model_phase: Optional[np.ndarray] = None
    model_flux: Optional[np.ndarray] = None
    components: Optional[Dict[str, np.ndarray]] = None
    messages: list[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        for key in ("phase", "flux_oot", "flux_err_oot", "model_phase", "model_flux"):
            val = d.get(key)
            if isinstance(val, np.ndarray):
                d[key] = val.tolist()
        comps = d.get("components")
        if isinstance(comps, dict):
            d["components"] = {
                k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in comps.items()
            }
        return d


# ---------------------------------------------------------------------------
# I/O
# ---------------------------------------------------------------------------


def read_lc_csv(path: Union[str, Path]) -> Dict[str, np.ndarray]:
    """Lit un CSV/TXT ``time, flux[, flux_err]`` (commentaire #, virgule/tab/espace)."""
    path = Path(path)
    rows: list[list[float]] = []
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        if "," in s:
            parts = [p.strip() for p in s.split(",")]
        elif "\t" in s:
            parts = [p.strip() for p in s.split("\t")]
        else:
            parts = s.split()
        try:
            vals = [float(p) for p in parts[:3] if p]
        except ValueError:
            continue
        if len(vals) >= 2:
            if len(vals) == 2:
                vals.append(float("nan"))
            rows.append(vals[:3])
    if not rows:
        raise ValueError(f"Aucune donnée numérique trouvée dans {path}.")
    arr = np.asarray(rows, dtype=float)
    return {"time": arr[:, 0], "flux": arr[:, 1], "flux_err": arr[:, 2]}


def lightkurve_time_to_bjd(
    time_values: np.ndarray,
    *,
    time_format: Optional[str] = None,
    mission: Optional[str] = None,
) -> Tuple[np.ndarray, str]:
    """
    Convertit un axe temporel lightkurve (BKJD / BTJD / JD) en BJD_TDB.

    lightkurve expose ``lc.time.value`` en BKJD (Kepler/K2) ou BTJD (TESS), alors
    que les catalogues (ExoClock / NASA / exoplanet.eu) donnent Tc en BJD ~2.45e6.
    Sans conversion, le phasage et le masque transit/occultation sont faux.
    """
    t = np.asarray(time_values, dtype=float)
    fmt = (time_format or "").strip().lower()
    mission_l = (mission or "").strip().lower()

    if fmt in ("bkjd", "bkjd_tdb"):
        return t + KEPLER_BKJD_OFFSET, "BKJD→BJD (+2454833)"
    if fmt in ("btjd", "btjd_tdb"):
        return t + TESS_BTJD_OFFSET, "BTJD→BJD (+2457000)"
    if fmt in ("jd", "bjd", "bjd_tdb", "mjd"):
        # Déjà une échelle absolue type JD/BJD (MJD rare mais non BKJD/BTJD).
        return t, f"time.format={fmt or 'jd'} (pas d'offset)"

    # Fallback mission si format absent / inconnu (Time après stitch).
    med = float(np.nanmedian(t)) if np.any(np.isfinite(t)) else float("nan")
    if np.isfinite(med) and med > 1.0e6:
        return t, "déjà BJD/JD-like (médiane > 1e6)"
    if mission_l.startswith("tess"):
        return t + TESS_BTJD_OFFSET, "mission=TESS → BTJD→BJD (+2457000)"
    if mission_l.startswith("kepler") or mission_l == "k2":
        return t + KEPLER_BKJD_OFFSET, "mission=Kepler/K2 → BKJD→BJD (+2454833)"

    # Dernier recours : heuristique sur l'amplitude typique BKJD (~100–2000) vs BTJD.
    if np.isfinite(med) and med < 4000.0:
        # Kepler Q1–Q17 ≈ BKJD 130–1600 ; TESS sectors ≈ BTJD 1300–3500+
        # Sans mission on préfère BKJD si médiane < 2000 (Kepler-like), sinon BTJD.
        if med < 2000.0:
            return t + KEPLER_BKJD_OFFSET, "heuristique médiane→BKJD→BJD (+2454833)"
        return t + TESS_BTJD_OFFSET, "heuristique médiane→BTJD→BJD (+2457000)"
    return t, "aucun offset appliqué"


def align_lc_time_to_ephemeris_bjd(
    time: np.ndarray,
    t0_bjd: float,
) -> Tuple[np.ndarray, Optional[str]]:
    """
    Garde-fou : si T0 catalogue est en BJD (~2.45e6) et TIME en BKJD/BTJD (~1e2–1e4),
    applique l'offset Kepler ou TESS le plus cohérent avec T0.
    """
    t = np.asarray(time, dtype=float)
    t0 = float(t0_bjd)
    if not np.isfinite(t0) or t0 < 1.0e6:
        return t, None
    med = float(np.nanmedian(t[np.isfinite(t)])) if np.any(np.isfinite(t)) else float("nan")
    if not np.isfinite(med) or med > 1.0e6:
        return t, None

    candidates = (
        (KEPLER_BKJD_OFFSET, "alignement auto BKJD→BJD (+2454833)"),
        (TESS_BTJD_OFFSET, "alignement auto BTJD→BJD (+2457000)"),
    )
    # Choisir l'offset qui place la médiane LC le plus près de T0 (même mission).
    best_off, best_msg, best_dist = None, None, float("inf")
    for off, msg in candidates:
        dist = abs((med + off) - t0)
        if dist < best_dist:
            best_dist, best_off, best_msg = dist, off, msg
    if best_off is None:
        return t, None
    return t + float(best_off), best_msg


def call_with_timeout(
    func: Callable[..., Any],
    timeout_s: float,
    step_name: str,
    *args: Any,
    **kwargs: Any,
) -> Any:
    """Exécute ``func`` avec délai max ; lève ``LightkurveTimeout`` si dépassé."""
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = executor.submit(func, *args, **kwargs)
    try:
        return future.result(timeout=float(timeout_s))
    except concurrent.futures.TimeoutError as exc:
        future.cancel()
        executor.shutdown(wait=False, cancel_futures=True)
        raise LightkurveTimeout(
            f"Timeout sur '{step_name}' après {timeout_s:.0f}s "
            "(MAST/lightkurve ne répond pas — réessayez ou utilisez un KIC/TIC)."
        ) from exc
    finally:
        if not future.cancelled():
            executor.shutdown(wait=False, cancel_futures=True)


def _check_lk_cancel(cancel_event: Optional[threading.Event], where: str) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise LightkurveCancelled(f"Téléchargement annulé ({where}).")


def looks_like_catalog_id(target: str) -> bool:
    """True si la cible est déjà un identifiant MAST (KIC/TIC/EPIC/kplr…)."""
    t = re.sub(r"\s+", "", (target or "").strip().lower())
    if not t:
        return False
    if t.isdigit():
        return True
    return bool(
        re.match(
            r"^(kic|tic|epic|kplr|ktwo|gaiadr\d?)\d",
            t,
        )
    )


def default_lightkurve_author(mission: str) -> Optional[str]:
    m = (mission or "").strip().lower()
    if m.startswith("tess"):
        return "SPOC"
    if m.startswith("kepler") or m == "k2":
        return "Kepler" if m.startswith("kepler") else "K2"
    return None


def filter_search_single_target(search: Any, target: str) -> Any:
    """
    Conserve une seule étoile quand lightkurve renvoie plusieurs KIC/TIC voisins.

    Ex. Kepler-76 → kplr004570931 + kplr004570949 (distance 0) : on garde
    le nom le plus fréquent, puis le plus élevé en cas d'égalité (→ 4570949).
    """
    try:
        tnames = [str(x) for x in search.target_name]
        counts = Counter(tnames)
        if len(counts) <= 1:
            return search
        primary = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]))[-1][0]
        filtered = search[np.asarray(tnames) == primary]
        logger.warning(
            "Plusieurs target_name lightkurve pour %r : %s → conservation de %s.",
            target,
            sorted(counts.keys()),
            primary,
        )
        return filtered
    except Exception as exc:  # noqa: BLE001
        logger.debug("Filtre multi-cible lightkurve ignoré : %s", exc)
        return search


def resolve_target_skycoord(
    target: str,
    *,
    timeout_s: float = DEFAULT_LK_RESOLVE_TIMEOUT_S,
    progress: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Any:
    """Résout un nom planète/étoile via Sesame (rapide) → SkyCoord."""
    _check_lk_cancel(cancel_event, "résolution")
    if progress:
        progress(f"Résolution Sesame de « {target} »…")

    def _do():
        from astropy.coordinates import SkyCoord

        return SkyCoord.from_name(target.strip())

    return call_with_timeout(_do, timeout_s, f"sesame:{target}")


def download_lightkurve_lc(
    target: str,
    mission: str = "Kepler",
    author: Optional[str] = None,
    quarter_or_sector: Optional[int] = None,
    cadence: str = "long",
    *,
    progress: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    resolve_timeout_s: float = DEFAULT_LK_RESOLVE_TIMEOUT_S,
    search_timeout_s: float = DEFAULT_LK_SEARCH_TIMEOUT_S,
    download_timeout_s: float = DEFAULT_LK_DOWNLOAD_TIMEOUT_S,
    per_file_timeout_s: float = DEFAULT_LK_PER_FILE_TIMEOUT_S,
    max_products: Optional[int] = None,
) -> Dict[str, np.ndarray]:
    """
    Télécharge une LC Kepler/TESS via lightkurve (PDCSAP si dispo), temps en BJD_TDB.

    Sous Windows, ``search_lightcurve(nom_planète)`` peut rester bloqué indéfiniment
    sur MAST. Stratégie :
    1. identifiant KIC/TIC → search direct ;
    2. sinon Sesame → search par coordonnées (rayon serré) + auteur pipeline ;
    3. repli search par nom avec timeout ;
    4. filtre multi-KIC ; téléchargement fichier par fichier avec progress / cancel.
    """
    try:
        import lightkurve as lk
    except ImportError as exc:
        raise ImportError(
            "lightkurve est requis pour le téléchargement MAST. "
            "Installez-le dans astroenv ou chargez un CSV."
        ) from exc

    def _prog(msg: str) -> None:
        logger.info("%s", msg)
        if progress:
            progress(msg)

    target = (target or "").strip()
    if not target:
        raise ValueError("Cible lightkurve vide.")

    _check_lk_cancel(cancel_event, "début")
    mission_l = mission.strip().lower()
    if author is None:
        author = default_lightkurve_author(mission)

    base_kw: Dict[str, Any] = {"mission": mission}
    if author:
        base_kw["author"] = author
    if mission_l.startswith("tess") and quarter_or_sector is not None:
        base_kw["sector"] = int(quarter_or_sector)
    elif mission_l.startswith("kepler") and quarter_or_sector is not None:
        base_kw["quarter"] = int(quarter_or_sector)

    search = None

    # --- 1) Identifiant catalogue -------------------------------------------------
    if looks_like_catalog_id(target):
        _prog(f"Recherche lightkurve {mission}/{author or 'auto'} : {target}…")
        _check_lk_cancel(cancel_event, "search id")
        search = call_with_timeout(
            lambda: lk.search_lightcurve(target, **base_kw),
            search_timeout_s,
            f"lightkurve_search:{target}",
        )

    # --- 2) Nom → Sesame → coordonnées (évite le hang MAST sur le nom) ------------
    if search is None or len(search) == 0:
        try:
            coord = resolve_target_skycoord(
                target,
                timeout_s=resolve_timeout_s,
                progress=progress,
                cancel_event=cancel_event,
            )
            _prog(
                f"Recherche lightkurve par coordonnées "
                f"(α={coord.ra.deg:.5f}°, δ={coord.dec.deg:.5f}°)…"
            )
            _check_lk_cancel(cancel_event, "search coord")
            # ~2″ : isole l'étoile sans ramasser le voisin Kepler-76 parasite trop large
            search = call_with_timeout(
                lambda: lk.search_lightcurve(coord, radius=0.0005, **base_kw),
                search_timeout_s,
                f"lightkurve_search_coord:{target}",
            )
        except LightkurveCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Résolution/search coord échoué pour %r : %s", target, exc)
            search = None

    # --- 3) Repli search par nom (souvent lent / bloquant → timeout strict) -------
    if search is None or len(search) == 0:
        _prog(f"Repli search par nom « {target} » (timeout {search_timeout_s:.0f}s)…")
        _check_lk_cancel(cancel_event, "search name")
        try:
            search = call_with_timeout(
                lambda: lk.search_lightcurve(target, **base_kw),
                min(float(search_timeout_s), 90.0),
                f"lightkurve_search_name:{target}",
            )
        except LightkurveTimeout:
            raise LightkurveTimeout(
                f"Timeout search lightkurve pour « {target} » ({mission}). "
                "Astuce : utilisez un identifiant KIC/TIC (ex. KIC 4570949 pour Kepler-76b)."
            ) from None

    if search is None or len(search) == 0:
        # Dernier essai sans filtre auteur
        _prog("Aucun produit avec auteur pipeline — nouvel essai sans filtre auteur…")
        search = call_with_timeout(
            lambda: lk.search_lightcurve(target, mission=mission),
            min(float(search_timeout_s), 90.0),
            f"lightkurve_search_any:{target}",
        )
    if search is None or len(search) == 0:
        raise ValueError(f"Aucune LC lightkurve pour {target!r} ({mission}).")

    search = filter_search_single_target(search, target)
    n = len(search)
    if max_products is not None and max_products > 0 and n > max_products:
        search = search[: int(max_products)]
        n = len(search)
    _prog(f"{n} produit(s) lightkurve — téléchargement…")

    # --- Download itératif (progress + cancel + timeout par fichier) --------------
    lcs = []
    failed = 0

    def _download_one(i: int):
        return search[i].download()

    for i in range(n):
        _check_lk_cancel(cancel_event, f"download {i + 1}/{n}")
        _prog(f"Téléchargement {i + 1}/{n}…")
        try:
            one = call_with_timeout(
                lambda idx=i: _download_one(idx),
                per_file_timeout_s,
                f"lightkurve_download[{i + 1}/{n}]",
            )
            if one is not None:
                lcs.append(one)
            else:
                failed += 1
        except LightkurveTimeout:
            failed += 1
            logger.warning("Timeout fichier lightkurve %s/%s — ignoré.", i + 1, n)
        except LightkurveCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning("Échec fichier lightkurve %s/%s : %s", i + 1, n, exc)

        # Garde-fou durée totale approx. (n × per_file déjà borné ; plafond global)
        if download_timeout_s and (i + 1) * float(per_file_timeout_s) > float(
            download_timeout_s
        ) * 1.5:
            # ne coupe pas si fichiers déjà en cache (rapides) — seulement signal
            pass

    if not lcs:
        raise ValueError(
            f"Échec du téléchargement lightkurve pour {target!r} "
            f"({failed} échec(s) sur {n})."
        )

    _prog(f"Assemblage de {len(lcs)} LC (échecs ignorés={failed})…")
    try:
        from lightkurve import LightCurveCollection

        stitched = LightCurveCollection(lcs).stitch()
    except Exception:
        stitched = lcs[0]
        for extra in lcs[1:]:
            try:
                stitched = stitched.append(extra)
            except Exception:  # noqa: BLE001
                break

    stitched = stitched.remove_nans()
    if hasattr(stitched, "normalize"):
        stitched = stitched.normalize()
    raw_time = np.asarray(stitched.time.value, dtype=float)
    fmt = getattr(stitched.time, "format", None)
    time, tmsg = lightkurve_time_to_bjd(raw_time, time_format=fmt, mission=mission)
    logger.info("lightkurve temps : %s (format=%s)", tmsg, fmt)
    flux = np.asarray(stitched.flux.value, dtype=float)
    if hasattr(stitched, "flux_err") and stitched.flux_err is not None:
        ferr = np.asarray(stitched.flux_err.value, dtype=float)
    else:
        ferr = np.full_like(flux, np.nan)
    _prog(f"LC prête : {len(time)} points.")
    return {"time": time, "flux": flux, "flux_err": ferr}


# ---------------------------------------------------------------------------
# Phase / masques / detrend
# ---------------------------------------------------------------------------


def orbital_phase(time: np.ndarray, t0_bjd: float, period_d: float) -> np.ndarray:
    if period_d <= 0:
        raise ValueError("period_d doit être > 0")
    return np.mod((np.asarray(time, dtype=float) - float(t0_bjd)) / float(period_d), 1.0)


def eclipse_mask(
    phase: np.ndarray,
    transit_half: float = 0.04,
    occultation_half: float = 0.04,
) -> np.ndarray:
    """True = dans transit (φ≈0) ou occultation (φ≈0.5)."""
    phi = np.asarray(phase, dtype=float)
    d0 = np.abs(np.mod(phi + 0.5, 1.0) - 0.5)
    d05 = np.abs(np.mod(phi - 0.5 + 0.5, 1.0) - 0.5)
    return (d0 <= float(transit_half)) | (d05 <= float(occultation_half))


def soft_detrend_masked(
    time: np.ndarray,
    flux: np.ndarray,
    mask_eclipse: np.ndarray,
    period_d: float,
    method: str = "auto",
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Detrend doux hors éclipses (ne pas tuer P et P/2).

    Returns
    -------
    flux_flat, trend
    """
    t = np.asarray(time, dtype=float)
    f = np.asarray(flux, dtype=float)
    m_ecl = np.asarray(mask_eclipse, dtype=bool)
    ok = np.isfinite(t) & np.isfinite(f)
    out = f.copy()
    trend = np.ones_like(f)

    use_wotan = method in ("auto", "wotan")
    if use_wotan:
        try:
            import wotan

            # Fenêtre ≫ P pour préserver BEER
            span = float(np.ptp(t[ok])) if np.any(ok) else float(period_d)
            wl = max(3.0 * float(period_d), 0.3 * span)
            wl = min(wl, max(span * 0.9, float(period_d)))
            flat, tr = wotan.flatten(
                t,
                f,
                method="biweight",
                window_length=wl,
                return_trend=True,
                mask=m_ecl,  # True = masquer (dans éclipse)
            )
            flat = np.asarray(flat, dtype=float)
            tr = np.asarray(tr, dtype=float)
            # Renormaliser médiane OOT
            oot = ok & (~m_ecl) & np.isfinite(flat)
            med = float(np.nanmedian(flat[oot])) if np.any(oot) else 1.0
            if med == 0 or not np.isfinite(med):
                med = 1.0
            return flat / med, tr
        except Exception:
            if method == "wotan":
                raise

    # Repli : médiane glissante / polynôme par chunks hors éclipse
    oot = ok & (~m_ecl)
    if np.count_nonzero(oot) < 10:
        med = float(np.nanmedian(f[ok])) if np.any(ok) else 1.0
        if med == 0 or not np.isfinite(med):
            med = 1.0
        return f / med, np.full_like(f, med)

    # Polynôme faible degré sur OOT, interpolé
    deg = 2 if np.count_nonzero(oot) > 50 else 1
    coef = np.polyfit(t[oot], f[oot], deg=deg)
    tr = np.polyval(coef, t)
    tr = np.where(np.isfinite(tr) & (tr != 0), tr, 1.0)
    flat = f / tr
    med = float(np.nanmedian(flat[oot]))
    if med == 0 or not np.isfinite(med):
        med = 1.0
    return flat / med, tr


def beer_model(
    phase: np.ndarray,
    a_b: float,
    a_e: float,
    a_r: float,
    delta_rad: float,
    baseline: float = 1.0,
) -> np.ndarray:
    """Flux relatif BEER (amplitudes en fraction de flux, pas ppm)."""
    phi = np.asarray(phase, dtype=float)
    twopi = 2.0 * np.pi
    return (
        float(baseline)
        + float(a_b) * np.sin(twopi * phi)
        - float(a_e) * np.cos(2.0 * twopi * phi)
        - float(a_r) * np.cos(twopi * phi - float(delta_rad))
    )


def beer_components(
    phase: np.ndarray,
    a_b: float,
    a_e: float,
    a_r: float,
    delta_rad: float,
) -> Dict[str, np.ndarray]:
    phi = np.asarray(phase, dtype=float)
    twopi = 2.0 * np.pi
    return {
        "beaming": float(a_b) * np.sin(twopi * phi),
        "ellipsoidal": -float(a_e) * np.cos(2.0 * twopi * phi),
        "reflection": -float(a_r) * np.cos(twopi * phi - float(delta_rad)),
    }


# ---------------------------------------------------------------------------
# Fit + dérivés physiques
# ---------------------------------------------------------------------------


def _snr_to_prob(snr: float, threshold: float = 3.0) -> float:
    """Score 0–1 (probabilité de présence / détection indicative)."""
    from math import erf, sqrt

    x = (float(snr) - float(threshold)) / (sqrt(2.0) * 1.2)
    return float(0.5 * (1.0 + erf(x)))


def _safe_div(a: float, b: float, default: float = float("nan")) -> float:
    if b == 0 or not np.isfinite(b) or not np.isfinite(a):
        return default
    return float(a / b)


def mp_from_beaming_ppm(
    a_b_ppm: float,
    period_d: float,
    mstar_msun: float,
    inclination_deg: float,
    alpha_beam: float = DEFAULT_ALPHA_BEAM,
) -> Tuple[float, float]:
    """
    Inverse A_b → K → Mp (MJup).

    Returns (mp_mjup, k_ms).
    """
    a_b = float(a_b_ppm) * 1e-6
    factor = 3.0 - float(alpha_beam)
    if factor <= 0:
        return float("nan"), float("nan")
    k_ms = a_b * C_MS / factor
    # K ≈ 28.4329 P^{-1/3} (Mp/MJup) sin i / (M★/M☉)^{2/3}  m/s
    sini = float(np.sin(np.deg2rad(inclination_deg)))
    if sini <= 1e-6 or period_d <= 0 or mstar_msun <= 0:
        return float("nan"), float(k_ms)
    coef = 28.4329 * (float(period_d) ** (-1.0 / 3.0)) / (float(mstar_msun) ** (2.0 / 3.0))
    mp = k_ms / (coef * sini)
    return float(mp), float(k_ms)


def mp_from_ellipsoidal_ppm(
    a_e_ppm: float,
    a_over_rs: float,
    mstar_msun: float,
    inclination_deg: float,
    f_ell: float = DEFAULT_F_ELL,
) -> float:
    """Inverse A_e ≈ f_ell (Mp/M★) (R★/a)³ sin² i → Mp (MJup)."""
    a_e = float(a_e_ppm) * 1e-6
    sini2 = float(np.sin(np.deg2rad(inclination_deg))) ** 2
    rs_over_a = 1.0 / float(a_over_rs) if a_over_rs > 0 else float("nan")
    denom = float(f_ell) * (rs_over_a**3) * sini2
    if not np.isfinite(denom) or denom <= 0 or mstar_msun <= 0:
        return float("nan")
    mp_msun = a_e / denom * float(mstar_msun)
    return float(mp_msun * M_SUN_KG / M_JUP_KG)


def ag_from_reflection_ppm(a_r_ppm: float, rp_over_rs: float, a_over_rs: float) -> float:
    """Ag effectif ≈ A_r / (Rp/a)²."""
    rp_over_a = _safe_div(float(rp_over_rs), float(a_over_rs))
    if not np.isfinite(rp_over_a) or rp_over_a <= 0:
        return float("nan")
    return float(a_r_ppm) * 1e-6 / (rp_over_a**2)


def brightness_temps_from_ar(
    a_r_ppm: float,
    rp_over_rs: float,
    teff_k: float,
    lambda_nm: float = DEFAULT_LAMBDA_NM,
    night_fraction: float = 0.25,
) -> Tuple[float, float]:
    """
    Approximation Tb jour / nuit (corps noir bande) depuis l'amplitude réflexion/heating.

    Hypothèse simplifiée : contraste max ≈ A_r ≈ (Rp/R★)² Bλ(Tb)/Bλ(T★) (thermique).
    Si A_r trop grand pour un ratio Planck plausible → clip + Tb indicative.
    """
    h = 6.62607015e-34
    kb = 1.380649e-23
    c = C_MS
    lam = float(lambda_nm) * 1e-9
    if lam <= 0 or teff_k <= 0 or rp_over_rs <= 0:
        return float("nan"), float("nan")

    depth = float(a_r_ppm) * 1e-6
    area = float(rp_over_rs) ** 2
    if area <= 0:
        return float("nan"), float("nan")
    ratio = depth / area  # B_p / B_star approx

    def planck(t: float) -> float:
        x = h * c / (lam * kb * max(t, 1.0))
        # éviter overflow
        if x > 700:
            return 0.0
        return 1.0 / (np.exp(x) - 1.0)

    bstar = planck(float(teff_k))
    if bstar <= 0:
        return float("nan"), float("nan")

    # Recherche Tb telle que B(Tb)/B(T★) ≈ ratio
    target = max(ratio, 0.0) * bstar
    lo, hi = 200.0, max(float(teff_k) * 2.5, 500.0)
    tb = float("nan")
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        bm = planck(mid)
        if bm < target:
            lo = mid
        else:
            hi = mid
        tb = mid
    tb_day = float(tb)
    tb_night = float(max(200.0, tb_day * float(np.clip(night_fraction, 0.0, 1.0)) ** 0.25))
    return tb_day, tb_night


def fit_beer_oot(
    time: np.ndarray,
    flux: np.ndarray,
    flux_err: Optional[np.ndarray],
    eph: BeerEphemeris,
    detrend: bool = True,
    detrend_method: str = "auto",
) -> BeerFitResult:
    """
    Fit BEER hors transit/occultation (moindres carrés + covariance).

    Amplitudes A_* forcées ≥ 0 après fit (valeur absolue + message si signe inversé).
    """
    t = np.asarray(time, dtype=float)
    f = np.asarray(flux, dtype=float)
    if flux_err is None:
        e = np.full_like(f, np.nan)
    else:
        e = np.asarray(flux_err, dtype=float)

    messages: list[str] = []
    t, align_msg = align_lc_time_to_ephemeris_bjd(t, eph.t0_bjd)
    if align_msg:
        messages.append(
            align_msg
            + " — TIME lightkurve/CSV était en échelle relative, T0 catalogue en BJD."
        )
    phi_all = orbital_phase(t, eph.t0_bjd, eph.period_d)
    m_ecl = eclipse_mask(phi_all, eph.transit_half_phase, eph.occultation_half_phase)

    if detrend:
        f, _trend = soft_detrend_masked(t, f, m_ecl, eph.period_d, method=detrend_method)
        messages.append(f"Detrend doux ({detrend_method}) avec masque transit+occultation.")

    ok = np.isfinite(t) & np.isfinite(f) & (~m_ecl)
    if np.count_nonzero(ok) < 20:
        raise ValueError(
            "Trop peu de points hors transit/occultation pour un fit BEER "
            f"(n={int(np.count_nonzero(ok))})."
        )

    phi = phi_all[ok]
    y = f[ok]
    ey = e[ok]
    if not np.any(np.isfinite(ey) & (ey > 0)):
        # σ robuste OOT
        mad = float(np.nanmedian(np.abs(y - np.nanmedian(y))))
        sigma = 1.4826 * mad if mad > 0 else float(np.nanstd(y))
        if not np.isfinite(sigma) or sigma <= 0:
            sigma = 1e-4
        ey = np.full_like(y, sigma)
        messages.append(f"σ estimé par MAD OOT ≈ {sigma * 1e6:.1f} ppm.")
    else:
        ey = np.where(np.isfinite(ey) & (ey > 0), ey, np.nanmedian(ey[np.isfinite(ey) & (ey > 0)]))

    # Design matrix : [1, sin(2πφ), −cos(4πφ), −cos(2πφ), −sin(2πφ)]
    # avec A_r cos(2πφ−δ) = A_r [cos(2πφ)cosδ + sin(2πφ)sinδ]
    # → F = c0 + c1 sin + c2 (−cos4) + c3 (−cos2) + c4 (−sin2)
    # A_b = c1 − c4?  Better: fit A_b, A_e, A_r cosδ, A_r sinδ
    twopi = 2.0 * np.pi
    s1 = np.sin(twopi * phi)
    c2 = np.cos(2.0 * twopi * phi)  # cos(4πφ)
    c1 = np.cos(twopi * phi)
    # F = b0 + Ab*s1 - Ae*c2 - Ar*(c1*cosδ + s1*sinδ)
    #   = b0 + (Ab - Ar sinδ) s1 - Ae c2 - (Ar cosδ) c1
    # Linear in: b0, u=Ab - Ar sinδ, Ae, v=Ar cosδ  — still nonlinear in δ.
    # → grid δ then linear LS for each δ.
    delta_max = np.deg2rad(float(eph.phase_offset_deg_max))
    deltas = np.linspace(-delta_max, delta_max, 61)
    best = None
    best_chi2 = np.inf
    w = 1.0 / np.maximum(ey, 1e-12)
    wy = w * y

    for dlt in deltas:
        # F = b0 + Ab s1 - Ae c2 - Ar cos(2πφ - δ)
        refl = np.cos(twopi * phi - dlt)
        X = np.column_stack([np.ones_like(phi), s1, -c2, -refl])
        # weighted LS
        Xw = X * w[:, None]
        try:
            coef, *_ = np.linalg.lstsq(Xw, wy, rcond=None)
        except np.linalg.LinAlgError:
            continue
        model = X @ coef
        resid = (y - model) * w
        chi2 = float(np.sum(resid**2))
        if chi2 < best_chi2:
            best_chi2 = chi2
            # Enforce A_b, A_e, A_r ≥ 0 by absolute value if needed
            b0, ab, ae, ar = [float(c) for c in coef]
            sign_note = []
            if ab < 0:
                sign_note.append("A_b")
                ab = abs(ab)
            if ae < 0:
                sign_note.append("A_e")
                ae = abs(ae)
            if ar < 0:
                sign_note.append("A_r")
                ar = abs(ar)
            best = (b0, ab, ae, ar, float(dlt), X, coef, sign_note)

    if best is None:
        raise RuntimeError("Échec du fit BEER (matrice singulière).")

    b0, ab, ae, ar, dlt, X, coef_raw, sign_note = best
    if sign_note:
        messages.append(
            "Amplitudes prises en valeur absolue (signe inversé pour : "
            + ", ".join(sign_note)
            + ")."
        )

    # Covariance approx from weighted LS at best δ (4 params)
    refl = np.cos(twopi * phi - dlt)
    X = np.column_stack([np.ones_like(phi), s1, -c2, -refl])
    Xw = X * w[:, None]
    try:
        cov = np.linalg.inv(Xw.T @ Xw)
        # rescale by χ²_red (élargit les σ des paramètres ; ne renormalise pas ey)
        dof = max(int(len(y) - 4), 1)
        chi2_red = best_chi2 / dof
        cov = cov * max(chi2_red, 1.0)
        err = np.sqrt(np.clip(np.diag(cov), 0, None))
    except np.linalg.LinAlgError:
        chi2_red = best_chi2 / max(int(len(y) - 4), 1)
        err = np.array([0.0, ab * 0.2, ae * 0.2, ar * 0.2])

    if chi2_red > 50.0:
        messages.append(
            f"χ²_red={chi2_red:.1f} très élevé : vérifier échelle de temps (BJD vs BKJD/BTJD), "
            "masque transit/occultation, ou sous-estimation des σ PDCSAP (rescale non appliqué aux ey)."
        )

    ab_err, ae_err, ar_err = float(err[1]), float(err[2]), float(err[3])
    # δ uncertainty rough from grid curvature
    dlt_err = np.deg2rad(1.0)

    ab_ppm = ab * 1e6
    ae_ppm = ae * 1e6
    ar_ppm = ar * 1e6
    ab_err_ppm = ab_err * 1e6
    ae_err_ppm = ae_err * 1e6
    ar_err_ppm = ar_err * 1e6

    snr_b = _safe_div(ab_ppm, ab_err_ppm, 0.0)
    snr_e = _safe_div(ae_ppm, ae_err_ppm, 0.0)
    snr_r = _safe_div(ar_ppm, ar_err_ppm, 0.0)
    # Si erreur nulle, SNR depuis amplitude / σ_flux
    sigma_ppm = float(np.nanmedian(ey) * 1e6)
    if snr_b == 0 and ab_ppm > 0:
        snr_b = ab_ppm / max(sigma_ppm / np.sqrt(len(y)), 1e-6)
    if snr_e == 0 and ae_ppm > 0:
        snr_e = ae_ppm / max(sigma_ppm / np.sqrt(len(y)), 1e-6)
    if snr_r == 0 and ar_ppm > 0:
        snr_r = ar_ppm / max(sigma_ppm / np.sqrt(len(y)), 1e-6)

    prob_b = _snr_to_prob(snr_b)
    prob_e = _snr_to_prob(snr_e)
    prob_r = _snr_to_prob(snr_r)

    ag = ag_from_reflection_ppm(ar_ppm, eph.rp_over_rs, eph.a_over_rs)
    ag_err = ag_from_reflection_ppm(ar_err_ppm, eph.rp_over_rs, eph.a_over_rs)
    if not np.isfinite(ag_err):
        ag_err = float("nan")

    tb_day, tb_night = brightness_temps_from_ar(
        ar_ppm, eph.rp_over_rs, eph.teff_k, eph.lambda_nm
    )

    mp_beam, k_from_b = mp_from_beaming_ppm(
        ab_ppm, eph.period_d, eph.mstar_msun, eph.inclination_deg, eph.alpha_beam
    )
    mp_ell = mp_from_ellipsoidal_ppm(
        ae_ppm, eph.a_over_rs, eph.mstar_msun, eph.inclination_deg, eph.f_ell
    )

    mp_rv = eph.mp_rv_mjup
    if mp_rv is None and eph.k_rv_ms is not None:
        # invert K → Mp
        sini = float(np.sin(np.deg2rad(eph.inclination_deg)))
        coef = 28.4329 * (eph.period_d ** (-1.0 / 3.0)) / (eph.mstar_msun ** (2.0 / 3.0))
        if coef * sini > 0:
            mp_rv = float(eph.k_rv_ms) / (coef * sini)

    mp_test: Dict[str, Any] = {
        "mp_beam_mjup": mp_beam,
        "mp_ellip_mjup": mp_ell,
        "mp_rv_mjup": mp_rv,
        "k_from_beaming_ms": k_from_b,
        "k_rv_ms": eph.k_rv_ms,
        "ratio_ellip_over_beam": _safe_div(mp_ell, mp_beam),
        "consistent": None,
        "notes": [],
    }
    refs = [v for v in (mp_beam, mp_ell, mp_rv) if v is not None and np.isfinite(v) and v > 0]
    if len(refs) >= 2:
        med = float(np.median(refs))
        spreads = [abs(v - med) / med for v in refs]
        ok_cons = all(s < 0.5 for s in spreads)  # <50 % → cohérent à ~ordre 1
        mp_test["consistent"] = bool(ok_cons)
        if ok_cons:
            mp_test["notes"].append("Cohérence Mp (beam / ellip / RV) à mieux que 50 %.")
        else:
            mp_test["notes"].append(
                "Tension Mp : vérifier α_beam, f_ell, dilution, ou activité stellaire."
            )
    else:
        mp_test["notes"].append("Pas assez d'estimateurs Mp pour un test de cohérence.")

    # Courbes modèle
    phi_grid = np.linspace(0.0, 1.0, 400)
    model = beer_model(phi_grid, ab, ae, ar, dlt, baseline=b0)
    comps = beer_components(phi_grid, ab, ae, ar, dlt)

    return BeerFitResult(
        a_b_ppm=float(ab_ppm),
        a_e_ppm=float(ae_ppm),
        a_r_ppm=float(ar_ppm),
        delta_deg=float(np.rad2deg(dlt)),
        a_b_err_ppm=float(ab_err_ppm),
        a_e_err_ppm=float(ae_err_ppm),
        a_r_err_ppm=float(ar_err_ppm),
        delta_err_deg=float(np.rad2deg(dlt_err)),
        baseline=float(b0),
        chi2=float(best_chi2),
        chi2_red=float(chi2_red),
        n_points=int(len(y)),
        snr_b=float(snr_b),
        snr_e=float(snr_e),
        snr_r=float(snr_r),
        prob_b=float(prob_b),
        prob_e=float(prob_e),
        prob_r=float(prob_r),
        ag_eff=float(ag) if np.isfinite(ag) else float("nan"),
        ag_err=float(ag_err) if np.isfinite(ag_err) else float("nan"),
        tb_day_k=float(tb_day) if np.isfinite(tb_day) else float("nan"),
        tb_night_k=float(tb_night) if np.isfinite(tb_night) else float("nan"),
        mp_beam_mjup=float(mp_beam) if np.isfinite(mp_beam) else float("nan"),
        mp_ellip_mjup=float(mp_ell) if np.isfinite(mp_ell) else float("nan"),
        mp_rv_mjup=float(mp_rv) if mp_rv is not None and np.isfinite(mp_rv) else None,
        mp_test=mp_test,
        phase=phi,
        flux_oot=y,
        flux_err_oot=ey,
        model_phase=phi_grid,
        model_flux=model,
        components=comps,
        messages=messages,
    )


def synthesize_beer_lc(
    n: int = 2000,
    period_d: float = 2.2047354,
    t0: float = 2455000.0,
    a_b_ppm: float = 5.0,
    a_e_ppm: float = 37.0,
    a_r_ppm: float = 60.0,
    delta_deg: float = 0.0,
    noise_ppm: float = 80.0,
    seed: int = 42,
) -> Dict[str, np.ndarray]:
    """LC synthétique pour tests (HAT-P-7-like)."""
    rng = np.random.default_rng(seed)
    t = t0 + np.linspace(0.0, 8.0 * period_d, n)
    phi = orbital_phase(t, t0, period_d)
    f = beer_model(
        phi,
        a_b_ppm * 1e-6,
        a_e_ppm * 1e-6,
        a_r_ppm * 1e-6,
        np.deg2rad(delta_deg),
        baseline=1.0,
    )
    # dips transit / occultation simples (masqués au fit)
    half = 0.035
    d0 = np.abs(np.mod(phi + 0.5, 1.0) - 0.5)
    d05 = np.abs(np.mod(phi - 0.5 + 0.5, 1.0) - 0.5)
    f = f - 0.006 * (d0 < half).astype(float)
    f = f - 0.00009 * (d05 < half).astype(float)
    noise = rng.normal(0.0, noise_ppm * 1e-6, size=n)
    ferr = np.full(n, noise_ppm * 1e-6)
    return {"time": t, "flux": f + noise, "flux_err": ferr}


# Préset HAT-P-7 b (ordres de grandeur littérature)
HAT_P_7_BEER_PRESET: Dict[str, Any] = {
    "name": "HAT-P-7 b",
    "period_d": 2.2047354,
    "t0_bjd": 2454954.35867,
    "a_over_rs": 4.15,
    "rp_over_rs": 0.0776,
    "inclination_deg": 83.1,
    "mstar_msun": 1.47,
    "rstar_rsun": 1.84,
    "teff_k": 6350.0,
    "k_rv_ms": 212.0,
    "mp_rv_mjup": 1.78,
    "transit_half_phase": 0.04,
    "occultation_half_phase": 0.04,
    "lambda_nm": 600.0,
}


def ephemeris_from_preset(preset: Optional[Dict[str, Any]] = None) -> BeerEphemeris:
    p = dict(HAT_P_7_BEER_PRESET if preset is None else preset)
    return BeerEphemeris(
        period_d=float(p["period_d"]),
        t0_bjd=float(p["t0_bjd"]),
        a_over_rs=float(p.get("a_over_rs", 4.15)),
        rp_over_rs=float(p.get("rp_over_rs", 0.08)),
        inclination_deg=float(p.get("inclination_deg", 85.0)),
        mstar_msun=float(p.get("mstar_msun", 1.0)),
        rstar_rsun=float(p.get("rstar_rsun", 1.0)),
        teff_k=float(p.get("teff_k", 5800.0)),
        transit_half_phase=float(p.get("transit_half_phase", 0.04)),
        occultation_half_phase=float(p.get("occultation_half_phase", 0.04)),
        k_rv_ms=p.get("k_rv_ms"),
        mp_rv_mjup=p.get("mp_rv_mjup"),
        lambda_nm=float(p.get("lambda_nm", DEFAULT_LAMBDA_NM)),
    )


def run_beer_analysis(
    time: np.ndarray,
    flux: np.ndarray,
    flux_err: Optional[np.ndarray] = None,
    eph: Optional[BeerEphemeris] = None,
    **kwargs: Any,
) -> BeerFitResult:
    """Point d'entrée pipeline."""
    if eph is None:
        eph = ephemeris_from_preset()
    return fit_beer_oot(time, flux, flux_err, eph, **kwargs)
