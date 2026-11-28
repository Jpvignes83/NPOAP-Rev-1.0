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

import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

logger = logging.getLogger(__name__)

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


def download_lightkurve_lc(
    target: str,
    mission: str = "Kepler",
    author: Optional[str] = None,
    quarter_or_sector: Optional[int] = None,
    cadence: str = "long",
) -> Dict[str, np.ndarray]:
    """Télécharge une LC Kepler/TESS via lightkurve (PDCSAP si dispo)."""
    try:
        import lightkurve as lk
    except ImportError as exc:
        raise ImportError(
            "lightkurve est requis pour le téléchargement MAST. "
            "Installez-le dans astroenv ou chargez un CSV."
        ) from exc

    mission_l = mission.strip().lower()
    kwargs: Dict[str, Any] = {"mission": mission}
    if author:
        kwargs["author"] = author
    if mission_l.startswith("tess") and quarter_or_sector is not None:
        kwargs["sector"] = int(quarter_or_sector)
    elif mission_l.startswith("kepler") and quarter_or_sector is not None:
        kwargs["quarter"] = int(quarter_or_sector)
    if cadence:
        kwargs["exptime"] = "short" if str(cadence).lower().startswith("s") else "long"

    search = lk.search_lightcurve(target, **{k: v for k, v in kwargs.items() if k != "exptime"})
    if len(search) == 0:
        # retry without exptime filter via cadence keyword for older lightkurve
        search = lk.search_lightcurve(target, mission=mission, author=author)
    if len(search) == 0:
        raise ValueError(f"Aucune LC lightkurve pour {target!r} ({mission}).")

    # Préférer PDCSAP / SPOC
    try:
        lc = search.download_all()
        if lc is None:
            raise ValueError("download_all a renvoyé None.")
        stitched = lc.stitch()
    except Exception:
        lc1 = search[0].download()
        if lc1 is None:
            raise ValueError("Échec du téléchargement lightkurve.")
        stitched = lc1

    stitched = stitched.remove_nans()
    if hasattr(stitched, "normalize"):
        stitched = stitched.normalize()
    time = np.asarray(stitched.time.value, dtype=float)
    flux = np.asarray(stitched.flux.value, dtype=float)
    if hasattr(stitched, "flux_err") and stitched.flux_err is not None:
        ferr = np.asarray(stitched.flux_err.value, dtype=float)
    else:
        ferr = np.full_like(flux, np.nan)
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
        # rescale by χ²_red
        dof = max(int(len(y) - 4), 1)
        chi2_red = best_chi2 / dof
        cov = cov * max(chi2_red, 1.0)
        err = np.sqrt(np.clip(np.diag(cov), 0, None))
    except np.linalg.LinAlgError:
        chi2_red = best_chi2 / max(int(len(y) - 4), 1)
        err = np.array([0.0, ab * 0.2, ae * 0.2, ar * 0.2])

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


# ---------------------------------------------------------------------------
# Catalogues (ExoClock / NASA) → champs UI BEER
# ---------------------------------------------------------------------------


def _canonicalize_mission_stem(stem: str) -> str:
    """Normalise les préfixes mission courants (KEPLER → Kepler, …)."""
    key = stem.strip()
    known = {
        "KEPLER": "Kepler",
        "K2": "K2",
        "TOI": "TOI",
        "TESS": "TESS",
        "COROT": "CoRoT",
        "HAT-P": "HAT-P",
        "HATP": "HAT-P",
        "WASP": "WASP",
        "KELT": "KELT",
        "QATAR": "Qatar",
        "TRAPPIST": "TRAPPIST",
        "KOI": "KOI",
        "KIC": "KIC",
        "EPIC": "EPIC",
        "HD": "HD",
        "GJ": "GJ",
        "XO": "XO",
    }
    return known.get(key.upper(), key)


def beer_target_name_candidates(target: str) -> List[str]:
    """
    Variantes de nom pour résoudre une cible MAST / étoile vers une planète catalogue.

    Ex. ``HAT-P-7`` → ``HAT-P-7``, ``HAT-P-7 b``, ``HAT-P-7b`` ;
    ``KEPLER 76 b`` → ``Kepler-76 b``, ``Kepler-76b``.
    Réutilise aussi les variantes NASA (TOI-xxx.01 → TOI-xxx b) via ExoPlanetPie.
    """
    raw = " ".join(str(target or "").strip().split())
    out: List[str] = []

    def _add(s: str) -> None:
        s = " ".join(str(s).strip().split())
        if s and s not in out:
            out.append(s)

    if not raw:
        return out

    _add(raw)
    # Désignation planète déjà présente (… b / ….01) : ne pas forcer « b »
    has_letter = bool(re.search(r"(?i)\b[b-i]\s*$", raw))
    has_toi_idx = bool(re.search(r"\.\d+\s*$", raw))
    if not has_letter and not has_toi_idx:
        _add(f"{raw} b")
        _add(f"{raw}b")

    # Mission + numéro (+ lettre) : espaces → tiret catalogue
    # KEPLER 76 b / Kepler-76b / kepler 76 → Kepler-76 b / Kepler-76b
    m = re.match(
        r"(?i)^\s*([A-Za-z][A-Za-z0-9\-]*)[-\s]+(\d+)\s*([b-i])?\s*$",
        raw,
    )
    if m:
        stem = _canonicalize_mission_stem(m.group(1))
        num = m.group(2)
        letter = (m.group(3) or "").lower()
        hyphen = f"{stem}-{num}"
        _add(hyphen)
        if letter:
            _add(f"{hyphen} {letter}")
            _add(f"{hyphen}{letter}")
            _add(f"{stem} {num} {letter}")
            _add(f"{stem}{num}{letter}")
        else:
            _add(f"{hyphen} b")
            _add(f"{hyphen}b")
            _add(f"{stem} {num} b")

    # Forme collée Kepler76b
    m2 = re.match(r"(?i)^\s*([A-Za-z]+)(\d+)([b-i])\s*$", raw)
    if m2:
        stem = _canonicalize_mission_stem(m2.group(1))
        num, letter = m2.group(2), m2.group(3).lower()
        _add(f"{stem}-{num} {letter}")
        _add(f"{stem}-{num}{letter}")

    try:
        from core.exoplanetpie_pipeline import _nasa_name_variants

        for base in list(out):
            for v in _nasa_name_variants(base):
                _add(v)
        if not has_letter and not has_toi_idx:
            for v in _nasa_name_variants(f"{raw} b"):
                _add(v)
    except Exception:  # noqa: BLE001
        pass
    return out


def _finite_pos(val: Any, *, allow_zero: bool = False) -> Optional[float]:
    try:
        v = float(val)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(v):
        return None
    if allow_zero:
        return v
    return v if v > 0 else None


def beer_fields_from_planet_params(
    pl: Any,
    *,
    mp_mjup: Optional[float] = None,
    k_rv_ms: Optional[float] = None,
) -> Dict[str, float]:
    """Convertit un ``PlanetParams`` ExoPlanetPie vers les spins de l’onglet Analyse LC."""
    period = _finite_pos(getattr(pl, "period_d", None))
    duration_d = _finite_pos(getattr(pl, "duration_d", None))
    half = 0.04
    if period and duration_d:
        half = float(np.clip(0.5 * duration_d / period, 0.005, 0.15))

    fields: Dict[str, float] = {}
    mapping = (
        ("period_d", period),
        ("t0_bjd", _finite_pos(getattr(pl, "t0_bjd", None))),
        ("a_over_rs", _finite_pos(getattr(pl, "sma_over_rs", None))),
        ("rp_over_rs", _finite_pos(getattr(pl, "rp_over_rs", None))),
        ("inclination_deg", _finite_pos(getattr(pl, "inclination_deg", None))),
        ("mstar_msun", _finite_pos(getattr(pl, "mstar_msun", None))),
        ("rstar_rsun", _finite_pos(getattr(pl, "rstar_rsun", None))),
        ("teff_k", _finite_pos(getattr(pl, "teff", None))),
    )
    for key, val in mapping:
        if val is not None:
            fields[key] = float(val)
    fields["transit_half_phase"] = half
    fields["occultation_half_phase"] = half

    mp = _finite_pos(mp_mjup)
    if mp is not None:
        fields["mp_rv_mjup"] = mp
    k = _finite_pos(k_rv_ms)
    if k is not None:
        fields["k_rv_ms"] = k
    return fields


def fetch_planet_from_exoplanet_eu(
    planet_name: str,
    *,
    timeout_s: float = 60.0,
) -> Any:
    """
    Interroge exoplanet.eu (TAP Obspm ``exoplanet.epn_core``) et renvoie un ``PlanetParams``.

    Correspondance **exacte** sur ``target_name`` (pas de LIKE flou) pour éviter
    les homonymes (ex. « Kepler 76 b » → mauvaise cible).
    """
    from io import BytesIO
    from urllib.error import HTTPError, URLError
    from urllib.parse import urlencode
    from urllib.request import Request, urlopen

    from astropy.io.votable import parse

    from core.exoplanetpie_pipeline import PlanetParams
    from core.transit_catalog_merge import TAP_OBSPM_SYNC, _adql_escape, _as_float

    last_error: Optional[Exception] = None
    for candidate in beer_target_name_candidates(planet_name):
        safe = _adql_escape(candidate)
        adql = (
            "SELECT TOP 1 target_name, period, tzero_tr, t_conj, radius, mass, "
            "semi_major_axis, inclination, eccentricity, periastron, k, "
            "star_radius, star_mass, star_teff, star_metallicity, ra, dec "
            f"FROM exoplanet.epn_core WHERE target_name = '{safe}'"
        )
        try:
            data = urlencode(
                {
                    "REQUEST": "doQuery",
                    "LANG": "ADQL",
                    "FORMAT": "votable",
                    "QUERY": adql,
                }
            ).encode("ascii")
            req = Request(
                TAP_OBSPM_SYNC,
                data=data,
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            with urlopen(req, timeout=float(timeout_s)) as resp:
                raw = resp.read()
            tab = parse(BytesIO(raw)).get_first_table().to_table()
        except (URLError, HTTPError, TimeoutError, ValueError, OSError) as exc:
            last_error = exc
            logger.debug("exoplanet.eu TAP « %s » : %s", candidate, exc)
            continue
        if len(tab) == 0:
            continue

        row = tab[0]

        def _col(name: str) -> Optional[float]:
            if name not in tab.colnames:
                return None
            return _as_float(row[name])

        period = _col("period")
        t0 = _col("tzero_tr") or _col("t_conj")
        if period is None or t0 is None:
            last_error = ValueError(f"exoplanet.eu « {candidate} » sans P/T0")
            continue

        rstar = _col("star_radius") or 1.0
        rp_rj = _col("radius")
        sma_au = _col("semi_major_axis")
        rp_over_rs = 0.1
        if rp_rj is not None and rstar > 0:
            rp_over_rs = (float(rp_rj) * R_JUP_M) / (float(rstar) * R_SUN_M)
        sma_over_rs = 10.0
        if sma_au is not None and rstar > 0:
            sma_over_rs = (float(sma_au) * AU_M) / (float(rstar) * R_SUN_M)

        name = str(row["target_name"]) if "target_name" in tab.colnames else candidate
        pl = PlanetParams(
            name=name,
            ra_deg=float(_col("ra") or 0.0),
            dec_deg=float(_col("dec") or 0.0),
            teff=float(_col("star_teff") or 5800.0),
            logg=4.5,
            feh=float(_col("star_metallicity") or 0.0),
            rstar_rsun=float(rstar),
            mstar_msun=float(_col("star_mass") or 1.0),
            period_d=float(period),
            t0_bjd=float(t0),
            rp_over_rs=float(rp_over_rs),
            sma_over_rs=float(sma_over_rs),
            inclination_deg=float(_col("inclination") or 89.0),
            eccentricity=float(_col("eccentricity") or 0.0),
            arg_periastron_deg=float(_col("periastron") or 90.0),
            duration_d=0.1,
            source="exoplanet.eu",
        )
        # Attache Mp / K pour enrichissement (hors PlanetParams)
        setattr(pl, "_eu_mp_mjup", _col("mass"))
        setattr(pl, "_eu_k_rv_ms", _col("k"))
        return pl

    if last_error is not None:
        raise KeyError(
            f"Planète « {planet_name} » introuvable sur exoplanet.eu ({last_error})."
        ) from last_error
    raise KeyError(f"Planète « {planet_name} » introuvable sur exoplanet.eu.")


def _fetch_nasa_mass_rv(planet_name: str) -> Tuple[Optional[float], Optional[float], List[str]]:
    """
    Complète Mp (MJup) et K RV (m/s) via NASA ``pscomppars`` (pl_bmassj, pl_rvamp).

    Retourne ``(mp_mjup, k_rv_ms, messages)``.
    """
    from urllib.parse import urlencode

    from core.exoplanetpie_pipeline import (
        NASA_TAP_SYNC,
        _http_get_json,
        _nasa_name_variants,
    )

    messages: List[str] = []
    last_error: Optional[Exception] = None
    for candidate in _nasa_name_variants(planet_name):
        pl_name = candidate.replace("'", "''")
        adql = (
            "select pl_name,pl_bmassj,pl_bmasse,pl_rvamp "
            "from pscomppars "
            f"where lower(pl_name)=lower('{pl_name}')"
        )
        url = NASA_TAP_SYNC + "?" + urlencode({"query": adql, "format": "json"})
        try:
            rows = _http_get_json(url)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            logger.debug("NASA masse/RV échoué pour « %s » : %s", candidate, exc)
            continue
        if not rows:
            continue
        r = rows[0]

        def _f(key: str) -> Optional[float]:
            return _finite_pos(r.get(key), allow_zero=False)

        mp = _f("pl_bmassj")
        if mp is None:
            me = _f("pl_bmasse")
            if me is not None:
                # M⊕ → MJup
                mp = me / 317.828
        k = _f("pl_rvamp")
        if mp is None and k is None:
            messages.append(f"NASA : {r.get('pl_name') or candidate} sans Mp/K.")
        return mp, k, messages

    if last_error is not None:
        messages.append(f"NASA masse/RV : {last_error}")
    return None, None, messages


def fetch_beer_catalog_params(
    target: str,
    prefer: str = "auto",
) -> Dict[str, Any]:
    """
    Interroge ExoClock, NASA Exoplanet Archive et/ou exoplanet.eu pour remplir
    les éphémérides BEER.

    Parameters
    ----------
    target :
        Nom saisi (étoile MAST ou planète).
    prefer :
        ``auto`` (ExoClock → NASA → exoplanet.eu), ``exoclock``, ``nasa``,
        ou ``exoplanet.eu`` / ``eu``.

    Returns
    -------
    dict
        ``fields`` (clés spins), ``name``, ``source``, ``messages``.
    """
    from core.exoplanetpie_pipeline import (
        fetch_planet_from_exoclock,
        fetch_planet_from_nasa_archive,
    )

    prefer_l = (prefer or "auto").strip().lower()
    if prefer_l in ("nasa_archive", "nasa archive", "archive"):
        prefer_l = "nasa"
    if prefer_l in ("exoplanet.eu", "exoplanet_eu", "eu", "obspm"):
        prefer_l = "eu"
    if prefer_l not in ("auto", "exoclock", "nasa", "eu"):
        prefer_l = "auto"

    candidates = beer_target_name_candidates(target)
    if not candidates:
        raise ValueError("Indiquez un nom de cible / planète.")

    messages: List[str] = []
    pl = None
    source_used = ""

    all_sources = ["exoclock", "nasa", "eu"]
    if prefer_l == "auto":
        order = list(all_sources)
    else:
        order = [prefer_l] + [s for s in all_sources if s != prefer_l]

    errors: List[str] = []
    for src in order:
        if src == "eu":
            # Une seule passe : fetch_planet_from_exoplanet_eu gère les variantes.
            try:
                pl = fetch_planet_from_exoplanet_eu(target)
                source_used = getattr(pl, "source", None) or "exoplanet.eu"
                messages.append(f"Résolu « {target} » → {pl.name} ({source_used}).")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"eu/{target}: {exc}")
                logger.debug("Catalogue eu « %s » : %s", target, exc)
            if pl is not None:
                break
            continue
        for name in candidates:
            try:
                if src == "exoclock":
                    pl = fetch_planet_from_exoclock(name)
                else:
                    pl = fetch_planet_from_nasa_archive(name)
                source_used = getattr(pl, "source", None) or src
                messages.append(f"Résolu « {name} » → {pl.name} ({source_used}).")
                break
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{src}/{name}: {exc}")
                logger.debug("Catalogue %s « %s » : %s", src, name, exc)
        if pl is not None:
            break

    if pl is None:
        detail = "; ".join(errors[-6:]) if errors else "aucune variante"
        raise KeyError(
            f"Paramètres introuvables pour « {target} » "
            f"(ExoClock / NASA / exoplanet.eu). Détail : {detail}"
        )

    mp_mjup: Optional[float] = _finite_pos(getattr(pl, "_eu_mp_mjup", None))
    k_rv_ms: Optional[float] = _finite_pos(getattr(pl, "_eu_k_rv_ms", None))
    if mp_mjup is not None:
        messages.append(f"Mp exoplanet.eu ≈ {mp_mjup:.3f} MJup")
    if k_rv_ms is not None:
        messages.append(f"K RV exoplanet.eu ≈ {k_rv_ms:.1f} m/s")

    resolved_name = str(getattr(pl, "name", "") or candidates[0])
    if mp_mjup is None or k_rv_ms is None:
        try:
            nasa_mp, nasa_k, mass_msgs = _fetch_nasa_mass_rv(resolved_name)
            messages.extend(mass_msgs)
            if mp_mjup is None and nasa_mp is not None:
                mp_mjup = nasa_mp
                messages.append(f"Mp NASA ≈ {mp_mjup:.3f} MJup")
            if k_rv_ms is None and nasa_k is not None:
                k_rv_ms = nasa_k
                messages.append(f"K RV NASA ≈ {k_rv_ms:.1f} m/s")
        except Exception as exc:  # noqa: BLE001
            messages.append(f"Enrichissement Mp/K NASA ignoré : {exc}")

    fields = beer_fields_from_planet_params(pl, mp_mjup=mp_mjup, k_rv_ms=k_rv_ms)
    if "period_d" not in fields or "t0_bjd" not in fields:
        raise ValueError(
            f"Catalogue incomplet pour « {resolved_name} » (P ou T0 manquant)."
        )

    return {
        "fields": fields,
        "name": resolved_name,
        "source": source_used,
        "messages": messages,
        "planet": pl,
    }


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
