# -*- coding: utf-8 -*-
"""Helpers Gaia / WCS purs pour TargetSelector Qt (sans Tk / matplotlib)."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales
import astropy.units as u

try:
    from astroquery.vizier import Vizier
    Vizier.VIZIER_SERVER = 'vizier.cfa.harvard.edu'
    Vizier.ROW_LIMIT = 5000
except ImportError:  # pragma: no cover
    Vizier = None  # type: ignore[misc, assignment]

def _pixel_to_sky(wcs: WCS, x: float, y: float) -> SkyCoord:
    """Ciel depuis pixel — même convention que vizier_fov_query (overlays VSX)."""
    return wcs.pixel_to_world(x, y)


def _sky_to_pixel(wcs: WCS, coord: SkyCoord) -> tuple[float, float]:
    px, py = wcs.world_to_pixel(coord)
    return float(px), float(py)


def _coerce_radec_deg(ra_col, dec_col) -> tuple[np.ndarray, np.ndarray]:
    """Extrait RA/Dec en degrés (float) depuis une table VizieR/Gaia."""
    ra = ra_col
    dec = dec_col
    if hasattr(ra, "to") and hasattr(dec, "to"):
        ra_d = np.asarray(ra.to(u.deg).value, dtype=float)
        dec_d = np.asarray(dec.to(u.deg).value, dtype=float)
    else:
        ra_d = np.asarray(ra, dtype=float)
        dec_d = np.asarray(dec, dtype=float)
    return ra_d, dec_d


def _gaia_table_skycoord(tab) -> SkyCoord:
    ra_d, dec_d = _coerce_radec_deg(tab["RA_ICRS"], tab["DE_ICRS"])
    return SkyCoord(ra=ra_d * u.deg, dec=dec_d * u.deg, frame="icrs")


def _table_to_pixel_arrays(wcs: WCS, tab) -> tuple[np.ndarray, np.ndarray]:
    """Projette une table VizieR/Gaia — même logique que les overlays VSX."""
    from core.vizier_fov_query import _guess_radec_columns, _row_radec_deg

    n = len(tab)
    xp = np.full(n, np.nan, dtype=float)
    yp = np.full(n, np.nan, dtype=float)
    rd = _guess_radec_columns(tab)
    if rd is None:
        return xp, yp
    ra_col, dec_col = rd
    for i in range(n):
        rdg = _row_radec_deg(tab, i, ra_col, dec_col)
        if rdg is None:
            continue
        ra, dec = rdg
        if not (np.isfinite(ra) and np.isfinite(dec)):
            continue
        try:
            coord = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame="icrs")
            px, py = wcs.world_to_pixel(coord)
            xp[i] = float(px)
            yp[i] = float(py)
        except Exception:
            continue
    return xp, yp


def _world_to_pixel_arrays(wcs: WCS, ra_deg, dec_deg):
    """Projette des RA/Dec (deg) en pixels (convention identique aux overlays VSX)."""
    ra, dec = _coerce_radec_deg(ra_deg, dec_deg)
    xp = np.full(ra.shape, np.nan, dtype=float)
    yp = np.full(ra.shape, np.nan, dtype=float)
    ok = np.isfinite(ra) & np.isfinite(dec)
    if not np.any(ok):
        return xp, yp
    try:
        coords = SkyCoord(ra=ra[ok] * u.deg, dec=dec[ok] * u.deg, frame="icrs")
        x_ok, y_ok = wcs.world_to_pixel(coords)
        xp[ok] = np.asarray(x_ok, dtype=float)
        yp[ok] = np.asarray(y_ok, dtype=float)
    except Exception as e:
        logging.debug("Projection WCS lot : %s — ligne à ligne", e)
        idxs = np.flatnonzero(ok)
        for k in idxs:
            try:
                c = SkyCoord(ra=ra[k] * u.deg, dec=dec[k] * u.deg, frame="icrs")
                xp[k], yp[k] = _sky_to_pixel(wcs, c)
            except Exception:
                pass
    return xp, yp


def _pixel_on_chip_mask(
    xp, yp, ny: int, nx: int, *, chip_margin_frac: float = 0.01
) -> np.ndarray:
    """Masque booléen : pixels dans le détecteur (même tolérance que vizier_fov_query)."""
    xp = np.asarray(xp, dtype=float)
    yp = np.asarray(yp, dtype=float)
    finite = np.isfinite(xp) & np.isfinite(yp)
    m = max(0.0, float(chip_margin_frac))
    on = (
        (xp >= -nx * m)
        & (xp <= nx * (1.0 + m))
        & (yp >= -ny * m)
        & (yp <= ny * (1.0 + m))
    )
    return finite & on


def _pixel_in_image(cx, cy, ny: int, nx: int, chip_margin_frac: float = 0.01) -> bool:
    return bool(
        _pixel_on_chip_mask(np.asarray([cx]), np.asarray([cy]), ny, nx, chip_margin_frac=chip_margin_frac)[0]
    )


def _angular_radius_pixels(
    wcs: WCS,
    x_pix: float,
    y_pix: float,
    radius_arcmin: float,
    *,
    axes_swapped: bool = False,
) -> float:
    """Convertit un rayon angulaire (arcmin) en rayon d'affichage (pixels) autour de (x_pix, y_pix)."""
    try:
        center = _pixel_to_sky(wcs, x_pix, y_pix)
        edge = center.directional_offset_by(0 * u.deg, float(radius_arcmin) * u.arcmin)
        xe, ye = _sky_to_pixel(wcs, edge)
        if axes_swapped:
            xe, ye = ye, xe
        r_px = float(np.hypot(xe - x_pix, ye - y_pix))
        if np.isfinite(r_px) and r_px > 1.0:
            return r_px
    except Exception:
        pass
    try:
        scales = proj_plane_pixel_scales(wcs)
        scale_deg = float(np.mean(scales))
        if scale_deg > 0:
            return float(radius_arcmin) / 60.0 / scale_deg
    except Exception:
        pass
    return max(30.0, float(radius_arcmin) * 2.0)



def _load_fits_image_2d(fits_path: Path):
    """Charge une image 2D et le WCS (même logique que VSX / vizier_fov_query)."""
    from core.vizier_fov_query import wcs_from_image_hdu

    with fits.open(fits_path) as hdul:
        data = np.asarray(hdul[0].data, dtype=float)
        header = hdul[0].header
    if data.ndim > 2:
        data = np.squeeze(data)
    if data.ndim != 2:
        raise ValueError(f"Image FITS non 2D après squeeze : shape={data.shape}")
    wcs = wcs_from_image_hdu(header)
    if wcs is None:
        wcs = WCS(header)
        try:
            wcs = wcs.celestial
        except Exception:
            wcs = WCS(header, naxis=2)
    return data, header, wcs



def _query_gaia_field_table(wcs: WCS, data_shape, row_limit: int = 5000):
    """Interroge Gaia DR3 sur tout le champ (boîte englobant le détecteur)."""
    from core.vizier_fov_query import fov_center_and_radius_deg

    ny, nx = int(data_shape[0]), int(data_shape[1])
    center, r_deg = fov_center_and_radius_deg(wcs, nx, ny, margin=1.02)
    width = height = 2.0 * r_deg
    v = Vizier(
        columns=["RA_ICRS", "DE_ICRS", "Gmag", "bp_rp", "phot_variable_flag"],
        row_limit=int(row_limit),
    )
    tab = None
    try:
        res = v.query_region(
            center,
            width=width * u.deg,
            height=height * u.deg,
            catalog="I/355/gaiadr3",
        )
        if res and len(res[0]) > 0:
            tab = res[0]
    except Exception as e:
        logging.warning("Gaia boîte champ : %s — repli cône", e)
    if tab is None:
        try:
            res = v.query_region(center, radius=r_deg * u.deg, catalog="I/355/gaiadr3")
            if res and len(res[0]) > 0:
                tab = res[0]
        except Exception as e:
            logging.error("Gaia champ complet : %s", e)
            return None
    if tab is not None and len(tab) > 0:
        xp, yp = _table_to_pixel_arrays(wcs, tab)
        on_chip = _pixel_on_chip_mask(xp, yp, ny, nx, chip_margin_frac=0.01)
        n_chip = int(np.sum(on_chip))
        logging.info(
            "Gaia champ complet : %d étoile(s), boîte ≈ %.3f°, %d projetée(s) sur le capteur",
            len(tab),
            width,
            n_chip,
        )
        if n_chip > 0:
            return tab[on_chip]
        on_sw = _pixel_on_chip_mask(yp, xp, ny, nx, chip_margin_frac=0.01)
        n_sw = int(np.sum(on_sw))
        if n_sw > 0:
            logging.warning(
                "Gaia champ : correction projection x/y (%d / %d sur capteur)",
                n_sw,
                len(tab),
            )
            return tab[on_sw]
        if np.any(np.isfinite(xp)):
            logging.warning(
                "Gaia champ : aucune source sur capteur — xp [%.0f, %.0f], yp [%.0f, %.0f] "
                "pour image %dx%d (échantillon VizieR ignoré)",
                float(np.nanmin(xp)),
                float(np.nanmax(xp)),
                float(np.nanmin(yp)),
                float(np.nanmax(yp)),
                nx,
                ny,
            )
        return None
    return None


def _query_gaia_cone_table(
    center: SkyCoord,
    radius,
    row_limit: int = 5000,
    *,
    gmag_range: tuple[float, float] | None = None,
):
    """Cône VizieR Gaia DR3 autour d'un point."""
    v = Vizier(
        columns=["RA_ICRS", "DE_ICRS", "Gmag", "bp_rp", "phot_variable_flag"],
        row_limit=int(row_limit),
    )
    if gmag_range is not None:
        lo, hi = gmag_range
        v.column_filters = {"Gmag": f"{lo:.1f}..{hi:.1f}"}
    res = v.query_region(center, radius=radius, catalog="I/355/gaiadr3")
    if res and len(res[0]) > 0:
        return res[0]
    return None


def _query_gaia_comparators_for_t1(
    wcs: WCS,
    data_shape,
    target_coord: SkyCoord,
    radius_arcmin: float,
    *,
    t1_mag: float | None = None,
    mag_delta: float = 2.5,
    row_limit: int = 5000,
):
    """Cône Gaia autour de T1 (45′ par défaut) — pool filtré ensuite sur le capteur."""
    radius = float(radius_arcmin) * u.arcmin
    gmag_range = None
    if t1_mag is not None and np.isfinite(t1_mag):
        gmag_range = (float(t1_mag) - mag_delta, float(t1_mag) + mag_delta)
    tab = _query_gaia_cone_table(
        target_coord, radius, row_limit, gmag_range=gmag_range
    )
    if tab is None and gmag_range is not None:
        logging.warning(
            "Gaia comparateurs : filtre Gmag %.1f..%.1f vide — repli sans filtre magnitude",
            gmag_range[0],
            gmag_range[1],
        )
        tab = _query_gaia_cone_table(target_coord, radius, row_limit)
    if tab is not None and len(tab) > 0:
        note = f", G {gmag_range[0]:.1f}..{gmag_range[1]:.1f}" if gmag_range else ""
        logging.info(
            "Gaia comparateurs : cône %.0f′ → %d source(s) VizieR%s",
            radius_arcmin,
            len(tab),
            note,
        )
        return tab
    logging.warning("Gaia comparateurs : cône %.0f′ vide autour de T1", radius_arcmin)
    return None


def _gaia_table_row_is_variable(tab, i: int) -> bool:
    if "phot_variable_flag" not in tab.colnames:
        return False
    var_flag = tab["phot_variable_flag"][i]
    try:
        if var_flag is None or (hasattr(var_flag, "mask") and np.ma.is_masked(var_flag)):
            return False
    except Exception:
        return False
    return str(var_flag).strip().upper() in ("VARIABLE", "TRUE", "1", "Y", "YES")


def _pick_comparators_spread(candidates, n: int, min_sep_arcsec: float = 35.0):
    """
    Choisit n comparateurs répartis sur le champ en privilégiant |G - G_T1| croissant.
    candidates : liste (SkyCoord, Gmag, bp_rp) triée par proximité de magnitude.
    """
    if len(candidates) <= n:
        return candidates
    pool = list(candidates[: min(len(candidates), max(n * 8, 40))])
    selected = [pool.pop(0)]
    while len(selected) < n and pool:
        best_j = None
        best_sep = -1.0
        for j, cand in enumerate(pool):
            min_sep = min(cand[0].separation(s[0]).arcsec for s in selected)
            if min_sep < min_sep_arcsec:
                continue
            if min_sep > best_sep:
                best_sep = min_sep
                best_j = j
        if best_j is None:
            selected.append(pool.pop(0))
        else:
            selected.append(pool.pop(best_j))
    return selected


def find_comparison_stars(
    gaia_table,
    wcs: WCS,
    data: np.ndarray,
    target_coord: SkyCoord,
    t1_mag: float,
    *,
    max_comps: int = 10,
    mag_delta: float = 2.5,
    min_sep_from_t1_arcsec: float = 10.0,
    max_sep_from_t1_arcsec=None,
    chip_margin_frac: float = 0.01,
    spread_on_field: bool = True,
    axes_swapped: dict | None = None,
):
    """
    Sélectionne jusqu'à max_comps comparateurs Gaia dans l'image.

    max_sep_from_t1_arcsec=None : pas de limite angulaire haute (tout le champ).
    """
    if gaia_table is None or len(gaia_table) == 0:
        return []

    ny, nx = int(data.shape[0]), int(data.shape[1])
    cand = []
    colnames = gaia_table.colnames
    if "Gmag" not in colnames or "RA_ICRS" not in colnames or "DE_ICRS" not in colnames:
        logging.error("Table Gaia : colonnes manquantes (%s)", colnames)
        return []

    xp, yp = _table_to_pixel_arrays(wcs, gaia_table)
    on_chip = _pixel_on_chip_mask(xp, yp, ny, nx, chip_margin_frac=chip_margin_frac)
    if len(gaia_table) > 0 and not np.any(on_chip):
        on_chip_sw = _pixel_on_chip_mask(yp, xp, ny, nx, chip_margin_frac=chip_margin_frac)
        if np.sum(on_chip_sw) > 0:
            logging.warning("Comparateurs : projection x/y inversée — correction automatique")
            xp, yp = yp, xp
            on_chip = on_chip_sw
            if axes_swapped is not None:
                axes_swapped["v"] = True
    n_on_chip = int(np.sum(on_chip))
    if n_on_chip == 0 and len(gaia_table) > 0:
        try:
            t1_x, t1_y = wcs.world_to_pixel(target_coord)
            fin = np.isfinite(xp) & np.isfinite(yp)
            logging.warning(
                "Comparateurs : 0 sur capteur — T1 @ (%.0f, %.0f), "
                "Gaia xp [%.0f, %.0f] yp [%.0f, %.0f] (%d/%d finies), image %dx%d",
                float(t1_x),
                float(t1_y),
                float(np.nanmin(xp)) if np.any(fin) else float("nan"),
                float(np.nanmax(xp)) if np.any(fin) else float("nan"),
                float(np.nanmin(yp)) if np.any(fin) else float("nan"),
                float(np.nanmax(yp)) if np.any(fin) else float("nan"),
                int(np.sum(fin)),
                len(gaia_table),
                nx,
                ny,
            )
        except Exception as e:
            logging.warning("Comparateurs : diagnostic projection impossible : %s", e)

    n_mag_ok = 0
    chip_idx = np.flatnonzero(on_chip)

    ra_d, dec_d = _coerce_radec_deg(gaia_table["RA_ICRS"], gaia_table["DE_ICRS"])

    for i in chip_idx:
        try:
            gmag_val = gaia_table["Gmag"][i]
            if np.ma.is_masked(gmag_val):
                continue
            m = float(gmag_val)
            if not np.isfinite(m):
                continue
            if abs(m - t1_mag) > mag_delta:
                continue
            n_mag_ok += 1
            if _gaia_table_row_is_variable(gaia_table, i):
                continue

            c_sky = SkyCoord(ra=float(ra_d[i]) * u.deg, dec=float(dec_d[i]) * u.deg, frame="icrs")

            sep = c_sky.separation(target_coord).arcsec
            if sep <= min_sep_from_t1_arcsec:
                continue
            if max_sep_from_t1_arcsec is not None and sep > max_sep_from_t1_arcsec:
                continue

            bprp = None
            if "bp_rp" in colnames and not np.ma.is_masked(gaia_table["bp_rp"][i]):
                bprp = float(gaia_table["bp_rp"][i])
            elif "BP-RP" in colnames and not np.ma.is_masked(gaia_table["BP-RP"][i]):
                bprp = float(gaia_table["BP-RP"][i])

            cand.append((c_sky, m, bprp))
        except Exception as e:
            logging.debug("Comparateur Gaia ligne %d ignorée : %s", i, e)
            continue

    cand.sort(
        key=lambda x: (
            abs(x[1] - t1_mag),
            x[0].separation(target_coord).arcsec,
        )
    )
    if spread_on_field and len(cand) > max_comps:
        cand = _pick_comparators_spread(cand, max_comps)
    else:
        cand = cand[:max_comps]
    cone_note = ""
    if max_sep_from_t1_arcsec is not None:
        cone_note = f", cône ≤{max_sep_from_t1_arcsec / 60.0:.0f}′"
    logging.info(
        "Comparateurs : %d retenus (mag ±%.1f, T1 G=%.2f%s) — %d mag OK sur %d sur capteur / %d Gaia",
        len(cand),
        mag_delta,
        float(t1_mag),
        cone_note,
        n_mag_ok,
        n_on_chip,
        len(gaia_table),
    )
    return cand


