# -*- coding: utf-8 -*-
"""
Fit d'éphéméride de transit : linéaire vs quadratique (dérive de période).

Forme standard (époques entières n) :
  linéaire   : T(n) = T0 + P · n
  quadratique: T(n) = T0 + P · n + 0.5 · q · n²
               q = dP/dN  (jours / cycle)

Conversion pratique :
  Ṗ [ms/an] ≈ q / P · 365.25 · 86400 · 1000
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

try:
    from scipy.optimize import curve_fit
except ImportError:  # pragma: no cover
    curve_fit = None  # type: ignore

try:
    import emcee
except ImportError:  # pragma: no cover
    emcee = None  # type: ignore


ArrayLike = Union[Sequence[float], np.ndarray]

# ms dans une année julienne moyenne (comme PdotQuest)
_MS_PER_YEAR = 24.0 * 60.0 * 60.0 * 1000.0 * 365.25


def epochs_from_times(times: ArrayLike, period_d: float, t_ref: Optional[float] = None) -> np.ndarray:
    """Numéros d'orbite entiers relatifs au premier (ou à ``t_ref``)."""
    t = np.asarray(times, dtype=float)
    if t.size == 0:
        return np.empty(0, dtype=int)
    if period_d <= 0:
        raise ValueError("period_d doit être > 0")
    t0 = float(t[0] if t_ref is None else t_ref)
    return np.rint((t - t0) / period_d).astype(int)


def pdot_ms_per_yr_from_dP_dN(q_days_per_cycle: float, period_d: float) -> float:
    """Convertit q = dP/dN (jours/cycle) en Ṗ (ms/an)."""
    if period_d <= 0:
        raise ValueError("period_d doit être > 0")
    # dP/dt [jours / jour] = q / P  ;  × jours/an × ms/jour
    return float(q_days_per_cycle / period_d * 365.25 * 86400.0 * 1000.0)


def dP_dN_from_pdot_ms_per_yr(pdot_ms_yr: float, period_d: float) -> float:
    """Inverse de ``pdot_ms_per_yr_from_dP_dN``."""
    if period_d <= 0:
        raise ValueError("period_d doit être > 0")
    return float(pdot_ms_yr * period_d / (365.25 * 86400.0 * 1000.0))


def _as_1d(*arrays: ArrayLike) -> Tuple[np.ndarray, ...]:
    out = [np.asarray(a, dtype=float).ravel() for a in arrays]
    n = out[0].size
    for a in out[1:]:
        if a.size != n:
            raise ValueError("Tous les tableaux doivent avoir la même longueur.")
    if n < 3:
        raise ValueError("Au moins 3 mid-times sont requis.")
    return tuple(out)


def _chi2(y: np.ndarray, model: np.ndarray, yerr: np.ndarray) -> float:
    return float(np.sum(((y - model) / yerr) ** 2))


def _bic(chi2: float, n_data: int, n_params: int) -> float:
    """BIC = χ² + k · ln(N)  (corrigé vs PdotQuest linéaire qui utilisait 2·ln N)."""
    return float(chi2 + n_params * math.log(max(n_data, 2)))


@dataclass
class EphemerisFit:
    """Résultat d'un fit d'éphéméride."""

    model: str  # "linear" | "quadratic"
    t0_bjd: float
    period_d: float
    # q = dP/dN (jours/cycle) ; 0 pour linéaire
    dP_dN: float = 0.0
    pdot_ms_per_yr: float = 0.0
    # incertitudes 1σ (None si non estimées)
    t0_err: Optional[float] = None
    period_err: Optional[float] = None
    dP_dN_err: Optional[float] = None
    pdot_err_ms_per_yr: Optional[float] = None
    chi2: float = 0.0
    chi2_red: float = 0.0
    bic: float = 0.0
    rms_minutes: float = 0.0
    epochs: np.ndarray = field(default_factory=lambda: np.empty(0, dtype=int))
    times: np.ndarray = field(default_factory=lambda: np.empty(0))
    errors: np.ndarray = field(default_factory=lambda: np.empty(0))
    model_times: np.ndarray = field(default_factory=lambda: np.empty(0))
    o_minus_c_d: np.ndarray = field(default_factory=lambda: np.empty(0))
    method: str = "leastsq"  # leastsq | emcee

    def predict(self, epochs: ArrayLike) -> np.ndarray:
        n = np.asarray(epochs, dtype=float)
        return self.t0_bjd + self.period_d * n + 0.5 * self.dP_dN * n * n

    def as_dict(self) -> Dict[str, Any]:
        return {
            "model": self.model,
            "t0_bjd": self.t0_bjd,
            "period_d": self.period_d,
            "dP_dN": self.dP_dN,
            "pdot_ms_per_yr": self.pdot_ms_per_yr,
            "t0_err": self.t0_err,
            "period_err": self.period_err,
            "dP_dN_err": self.dP_dN_err,
            "pdot_err_ms_per_yr": self.pdot_err_ms_per_yr,
            "chi2": self.chi2,
            "chi2_red": self.chi2_red,
            "bic": self.bic,
            "rms_minutes": self.rms_minutes,
            "method": self.method,
            "epochs": self.epochs.tolist(),
            "o_minus_c_d": self.o_minus_c_d.tolist(),
        }


@dataclass
class CompareResult:
    """Comparaison linéaire vs quadratique."""

    linear: EphemerisFit
    quadratic: EphemerisFit
    delta_bic: float  # BIC_lin - BIC_quad (>0 favorise le quadratique)
    preferred: str

    def summary(self) -> str:
        q = self.quadratic
        lines = [
            f"Linéaire   : P={self.linear.period_d:.10f} d, T0={self.linear.t0_bjd:.8f}, "
            f"BIC={self.linear.bic:.2f}, χ²ν={self.linear.chi2_red:.3f}",
            f"Quadratique: P={q.period_d:.10f} d, T0={q.t0_bjd:.8f}, "
            f"dP/dN={q.dP_dN:.3e} d/cycle, Ṗ={q.pdot_ms_per_yr:.3f} ms/an, "
            f"BIC={q.bic:.2f}, χ²ν={q.chi2_red:.3f}",
            f"ΔBIC (lin−quad) = {self.delta_bic:.2f} → préféré : {self.preferred}",
        ]
        return "\n".join(lines)


def _weighted_linear(n: np.ndarray, t: np.ndarray, yerr: np.ndarray) -> Tuple[float, float]:
    w = 1.0 / np.maximum(yerr, 1e-12) ** 2
    S = w.sum()
    Sx = (w * n).sum()
    Sy = (w * t).sum()
    Sxx = (w * n * n).sum()
    Sxy = (w * n * t).sum()
    det = S * Sxx - Sx * Sx
    if abs(det) < 1e-30:
        raise ValueError("Régression linéaire singulière (époques trop peu distinctes).")
    P = (S * Sxy - Sx * Sy) / det
    T0 = (Sxx * Sy - Sx * Sxy) / det
    return float(T0), float(P)


def _pack_fit(
    model: str,
    t0: float,
    p: float,
    q: float,
    n: np.ndarray,
    t: np.ndarray,
    yerr: np.ndarray,
    n_params: int,
    method: str,
    errs: Optional[Tuple[Optional[float], Optional[float], Optional[float]]] = None,
) -> EphemerisFit:
    pred = t0 + p * n + 0.5 * q * n * n
    oc = t - pred
    chi2 = _chi2(t, pred, yerr)
    ndof = max(len(t) - n_params, 1)
    pdot = pdot_ms_per_yr_from_dP_dN(q, p) if model == "quadratic" else 0.0
    t0e = pe = qe = pde = None
    if errs is not None:
        t0e, pe, qe = errs
        if qe is not None and p > 0:
            pde = abs(pdot_ms_per_yr_from_dP_dN(qe, p))
    return EphemerisFit(
        model=model,
        t0_bjd=t0,
        period_d=p,
        dP_dN=q,
        pdot_ms_per_yr=pdot,
        t0_err=t0e,
        period_err=pe,
        dP_dN_err=qe,
        pdot_err_ms_per_yr=pde,
        chi2=chi2,
        chi2_red=chi2 / ndof,
        bic=_bic(chi2, len(t), n_params),
        rms_minutes=float(np.sqrt(np.mean(oc**2)) * 24.0 * 60.0),
        epochs=n.astype(int),
        times=t.copy(),
        errors=yerr.copy(),
        model_times=pred,
        o_minus_c_d=oc,
        method=method,
    )


def fit_linear(
    times_bjd: ArrayLike,
    errors_d: ArrayLike,
    period0_d: float,
    epochs: Optional[ArrayLike] = None,
) -> EphemerisFit:
    """Fit T(n) = T0 + P·n (moindres carrés pondérés)."""
    t, yerr = _as_1d(times_bjd, errors_d)
    n = np.asarray(epochs, dtype=float) if epochs is not None else epochs_from_times(t, period0_d).astype(float)
    if n.size != t.size:
        raise ValueError("epochs et times : longueurs différentes.")
    t0, p = _weighted_linear(n, t, yerr)
    return _pack_fit("linear", t0, p, 0.0, n, t, yerr, 2, "leastsq")


def fit_quadratic(
    times_bjd: ArrayLike,
    errors_d: ArrayLike,
    period0_d: float,
    epochs: Optional[ArrayLike] = None,
    use_mcmc: bool = False,
    mcmc_steps: int = 800,
    mcmc_burn: int = 300,
    mcmc_walkers: int = 32,
) -> EphemerisFit:
    """
    Fit T(n) = T0 + P·n + 0.5·q·n².

    Par défaut : ``curve_fit`` (rapide). Si ``use_mcmc=True`` et emcee installé,
    affine les incertitudes (médiane + 16/84 %).
    """
    t, yerr = _as_1d(times_bjd, errors_d)
    n = np.asarray(epochs, dtype=float) if epochs is not None else epochs_from_times(t, period0_d).astype(float)
    if n.size != t.size:
        raise ValueError("epochs et times : longueurs différentes.")

    t0_lin, p_lin = _weighted_linear(n, t, yerr)

    if curve_fit is None:
        raise RuntimeError("scipy est requis pour fit_quadratic")

    def f_quad(nn, T0_, P_, q_):
        return T0_ + P_ * nn + 0.5 * q_ * nn * nn

    popt, pcov = curve_fit(
        f_quad,
        n,
        t,
        p0=[t0_lin, p_lin, 0.0],
        sigma=np.maximum(yerr, 1e-12),
        absolute_sigma=True,
        maxfev=20000,
    )
    perr = np.sqrt(np.maximum(np.diag(pcov), 0.0))
    t0, p, q = map(float, popt)
    fit = _pack_fit(
        "quadratic",
        t0,
        p,
        q,
        n,
        t,
        yerr,
        3,
        "leastsq",
        errs=(float(perr[0]), float(perr[1]), float(perr[2])),
    )

    if use_mcmc:
        if emcee is None:
            raise RuntimeError("emcee non installé (pip install emcee) pour use_mcmc=True")
        fit = _fit_quadratic_emcee(
            n, t, yerr, p0=(t0, p, q), steps=mcmc_steps, burn=mcmc_burn, walkers=mcmc_walkers
        )
    return fit


def _fit_quadratic_emcee(
    n: np.ndarray,
    t: np.ndarray,
    yerr: np.ndarray,
    p0: Tuple[float, float, float],
    steps: int,
    burn: int,
    walkers: int,
) -> EphemerisFit:
    t0_0, p_0, q_0 = p0
    # Priors larges autour de la solution LS
    bounds = (
        (t0_0 - 0.2, t0_0 + 0.2),
        (p_0 * 0.998, p_0 * 1.002) if p_0 > 0 else (p_0 - 1e-3, p_0 + 1e-3),
        (q_0 - 5e-7 - abs(q_0) * 5, q_0 + 5e-7 + abs(q_0) * 5),
    )

    def log_prior(theta):
        T0, P, q = theta
        if not (bounds[0][0] < T0 < bounds[0][1]):
            return -np.inf
        if not (bounds[1][0] < P < bounds[1][1]):
            return -np.inf
        if not (bounds[2][0] < q < bounds[2][1]):
            return -np.inf
        return 0.0

    def log_like(theta):
        T0, P, q = theta
        model = T0 + P * n + 0.5 * q * n * n
        return -0.5 * np.sum(((t - model) / yerr) ** 2)

    def log_prob(theta):
        lp = log_prior(theta)
        if not np.isfinite(lp):
            return -np.inf
        return lp + log_like(theta)

    rng = np.random.default_rng(42)
    pos = np.column_stack(
        [
            rng.uniform(bounds[0][0], bounds[0][1], walkers),
            rng.uniform(bounds[1][0], bounds[1][1], walkers),
            rng.uniform(bounds[2][0], bounds[2][1], walkers),
        ]
    )
    # Ancrer un walker sur la solution LS
    pos[0] = np.array([t0_0, p_0, q_0])

    sampler = emcee.EnsembleSampler(walkers, 3, log_prob)
    sampler.run_mcmc(pos, steps, progress=False)
    samples = sampler.get_chain(discard=burn, flat=True)

    def pct(col):
        lo, mid, hi = np.percentile(col, [16, 50, 84])
        return float(mid), float(mid - lo), float(hi - mid)

    t0, t0m, t0p = pct(samples[:, 0])
    p, pm, pp = pct(samples[:, 1])
    q, qm, qp = pct(samples[:, 2])
    return _pack_fit(
        "quadratic",
        t0,
        p,
        q,
        n,
        t,
        yerr,
        3,
        "emcee",
        errs=(max(t0m, t0p), max(pm, pp), max(qm, qp)),
    )


def compare_ephemerides(
    times_bjd: ArrayLike,
    errors_d: ArrayLike,
    period0_d: float,
    epochs: Optional[ArrayLike] = None,
    use_mcmc: bool = False,
) -> CompareResult:
    """
    Fit linéaire + quadratique et compare via BIC.

    ``preferred`` = ``\"quadratic\"`` si ΔBIC = BIC_lin − BIC_quad > 2,
    sinon ``\"linear\"`` (seuil empirique modéré).
    """
    lin = fit_linear(times_bjd, errors_d, period0_d, epochs=epochs)
    # Réutiliser les mêmes époques que le linéaire
    n = lin.epochs.astype(float)
    quad = fit_quadratic(
        times_bjd, errors_d, period0_d, epochs=n, use_mcmc=use_mcmc
    )
    delta = lin.bic - quad.bic
    preferred = "quadratic" if delta > 2.0 else "linear"
    return CompareResult(linear=lin, quadratic=quad, delta_bic=delta, preferred=preferred)


def from_midtimes_rows(
    rows: Sequence[Dict[str, Any]],
    period0_d: float,
    require_ok: bool = True,
) -> Tuple[np.ndarray, np.ndarray, float]:
    """
    Convertit des lignes mid-times NPOAP / ExoPlanetPie.

    Colonnes attendues (souples) :
      - ``transit_midtime`` (BJD)
      - ``transit_midtime_min`` / ``transit_midtime_plus`` (optionnel)
      - ou ``Uncertainty (days)`` / ``error`` / ``err``
      - ``ok`` (optionnel, filtré si require_ok)
    """
    selected = []
    for r in rows:
        if require_ok and not r.get("ok", 1):
            continue
        selected.append(r)
    if len(selected) < 3:
        raise ValueError("Moins de 3 mid-times valides.")

    times = []
    errs = []
    for r in selected:
        tm = r.get("transit_midtime", r.get("T_mid", r.get("tmid")))
        if tm is None:
            raise ValueError("Colonne transit_midtime / T_mid manquante.")
        times.append(float(tm))
        emin = float(r.get("transit_midtime_min", r.get("Uncertainty (days)", r.get("error", r.get("err", 0.001)))))
        eplus = float(r.get("transit_midtime_plus", emin))
        # si une seule incertitude classique
        if "Uncertainty (days)" in r or "error" in r or "err" in r:
            if "transit_midtime_min" not in r and "transit_midtime_plus" not in r:
                emin = eplus = float(
                    r.get("Uncertainty (days)", r.get("error", r.get("err", 0.001)))
                )
        errs.append(max(0.5 * (abs(emin) + abs(eplus)), 1e-6))

    return np.asarray(times, float), np.asarray(errs, float), float(period0_d)


def load_midtimes_csv(
    path: Union[str, Path],
    period0_d: float,
    time_col: Optional[str] = None,
    err_col: Optional[str] = None,
) -> Tuple[np.ndarray, np.ndarray, float]:
    """
    Charge un CSV de mid-times.

    Détection auto des colonnes courantes NPOAP / PdotQuest / littératures.
    """
    path = Path(path)
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError(f"CSV sans en-tête : {path}")
        fields = {f.strip(): f for f in reader.fieldnames}
        lower = {f.lower().strip(): f for f in reader.fieldnames}

        def pick(*cands: str) -> Optional[str]:
            for c in cands:
                if c in fields:
                    return fields[c]
                if c.lower() in lower:
                    return lower[c.lower()]
            return None

        tcol = time_col or pick(
            "transit_midtime", "T_mid", "tmid", "midtime", "bjd", "jd", "time"
        )
        ecol = err_col or pick(
            "Uncertainty (days)",
            "transit_midtime_min",
            "error",
            "err",
            "sigma",
            "uncertainty",
        )
        if tcol is None:
            raise ValueError(f"Colonne temps introuvable dans {path.name}")

        rows: List[Dict[str, Any]] = []
        for row in reader:
            item: Dict[str, Any] = {
                "transit_midtime": float(row[tcol]),
                "ok": 1,
            }
            if ecol and row.get(ecol, "") != "":
                item["error"] = float(row[ecol])
            else:
                # demi-intervalle min/plus si présents
                cmin = pick("transit_midtime_min")
                cplus = pick("transit_midtime_plus")
                if cmin and cplus and row.get(cmin) and row.get(cplus):
                    item["transit_midtime_min"] = float(row[cmin])
                    item["transit_midtime_plus"] = float(row[cplus])
                else:
                    item["error"] = 0.001
            rows.append(item)

    return from_midtimes_rows(rows, period0_d)
