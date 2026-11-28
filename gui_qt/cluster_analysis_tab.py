# -*- coding: utf-8 -*-
"""Analyse d'amas (phase 2) — port Qt de gui.cluster_analysis_tab, logique métier inchangée."""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_open_file_name, get_save_file_name
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import (
    accent_brush,
    muted_brush,
    muted_label_qss,
    secondary_brush,
    style_plot_widget,
)

logger = logging.getLogger(__name__)

try:
    from astropy.io import fits
    from astropy.table import Table
    from astropy.coordinates import SkyCoord
    from astropy.wcs import WCS
    import astropy.units as u
    from astropy.stats import sigma_clipped_stats

    ASTROPY_AVAILABLE = True
except ImportError:
    ASTROPY_AVAILABLE = False
    fits = None  # type: ignore[assignment]
    Table = None  # type: ignore[assignment]
    SkyCoord = None  # type: ignore[assignment]
    WCS = None  # type: ignore[assignment]
    u = None  # type: ignore[assignment]
    sigma_clipped_stats = None  # type: ignore[assignment]

try:
    from astroquery.gaia import Gaia
    from astroquery.vizier import Vizier

    ASTROQUERY_AVAILABLE = True
except ImportError:
    ASTROQUERY_AVAILABLE = False
    Gaia = None  # type: ignore[assignment]
    Vizier = None  # type: ignore[assignment]

try:
    from photutils.detection import DAOStarFinder
    from photutils.aperture import CircularAperture, CircularAnnulus, aperture_photometry

    PHOTUTILS_AVAILABLE = True
except ImportError:
    PHOTUTILS_AVAILABLE = False
    DAOStarFinder = None  # type: ignore[assignment]
    CircularAperture = None  # type: ignore[assignment]
    CircularAnnulus = None  # type: ignore[assignment]
    aperture_photometry = None  # type: ignore[assignment]

try:
    from core.parsec_isochrones import PARSEC_AVAILABLE, fetch_parsec_turnoff_grid
except ImportError:
    PARSEC_AVAILABLE = False
    fetch_parsec_turnoff_grid = None

# Amas de référence (nom, rayon approx. deg, distance pc) — miroir Tk
REFERENCE_CLUSTERS = [
    ("Hyades", 5.0, 46.3),
    ("Pleiades (M45)", 2.0, 136.2),
    ("Praesepe (M44)", 1.5, 187.0),
    ("M67", 0.5, 908.0),
    ("IC 2602 (hem. sud)", 1.5, 147.0),
    ("IC 2391 (hem. sud)", 1.2, 153.0),
    ("NGC 2516 (hem. sud)", 1.0, 409.0),
    ("NGC 3532 (hem. sud)", 1.0, 485.0),
    ("Blanco 1 (hem. sud)", 1.0, 265.0),
]


def _resolve_query_to_radec(query: str) -> tuple[float, float]:
    """Résout un nom Simbad ou « RA,Dec » en degrés."""
    try:
        from astroquery.simbad import Simbad

        result = Simbad.query_object(query)
        if result is not None and len(result) > 0:
            ra = str(result["RA"][0]).replace(" ", ":")
            dec = str(result["DEC"][0]).replace(" ", ":")
            c = SkyCoord(ra, dec, unit=(u.hourangle, u.deg))
            return float(c.ra.deg), float(c.dec.deg)
    except Exception:
        pass
    parts = query.split(",")
    if len(parts) != 2:
        raise ValueError(
            "Impossible de résoudre la position. Utilisez 'RA,Dec' en degrés (ex: 66.5, 15.9)."
        )
    return float(parts[0].strip()), float(parts[1].strip())


def _fetch_gaia_cone(ra_deg: float, dec_deg: float, radius_deg: float):
    job = Gaia.launch_job_async(
        f"""
        SELECT source_id, ra, dec, phot_g_mean_mag, phot_bp_mean_mag, phot_rp_mean_mag
        FROM gaiadr3.gaia_source
        WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {ra_deg}, {dec_deg}, {radius_deg})) = 1
        AND phot_g_mean_mag IS NOT NULL AND phot_bp_mean_mag IS NOT NULL AND phot_rp_mean_mag IS NOT NULL
        AND phot_g_mean_mag < 21
        """
    )
    return job.get_results()


def _fetch_reference_cluster_table(name: str):
    Vizier.ROW_LIMIT = 5000
    v = Vizier(columns=["*"], catalog="I/355/gaiadr3")
    if "Hyades" in name:
        result = v.query_object("Hyades")
    elif "Pleiades" in name or "M45" in name:
        result = v.query_object("M45")
    elif "Praesepe" in name or "M44" in name:
        result = v.query_object("M44")
    elif "M67" in name:
        result = v.query_object("M67")
    elif "IC 2602" in name:
        result = v.query_object("IC 2602")
    elif "IC 2391" in name:
        result = v.query_object("IC 2391")
    elif "NGC 2516" in name:
        result = v.query_object("NGC 2516")
    elif "NGC 3532" in name:
        result = v.query_object("NGC 3532")
    elif "Blanco 1" in name:
        result = v.query_object("Blanco 1")
    else:
        result = v.query_object(name)
    if not result or len(result) == 0:
        raise ValueError(f"Aucune donnée pour {name}.")
    t = result[0]
    if "Gmag" not in t.colnames or "BPmag" not in t.colnames or "RPmag" not in t.colnames:
        raise ValueError(f"Colonnes G/BP/RP non trouvées pour {name}.")
    return Table(
        {
            "phot_g_mean_mag": t["Gmag"],
            "phot_bp_mean_mag": t["BPmag"],
            "phot_rp_mean_mag": t["RPmag"],
        }
    )


class ClusterAnalysisTab(QWidget):
    """Diagramme CMD Gaia + estimation distance / âge (pyqtgraph)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.data_table = None
        self.ref_table = None
        self._data_from_images = False
        self._wcs = None
        self._distance_pc: float | None = None
        self._distance_modulus: float | None = None
        self._age_gyr: float | None = None
        self._age_model: str | None = None
        self._busy_threads: list[tuple[Any, Any]] = []

        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "analyse-amas-open-clusters", self)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setMinimumWidth(320)
        left_host = QWidget()
        left = QVBoxLayout(left_host)
        left_scroll.setWidget(left_host)
        splitter.addWidget(left_scroll)

        src_box = QGroupBox("Données et paramètres")
        src_layout = QVBoxLayout(src_box)
        src_layout.addWidget(QLabel("Source des données"))

        self.radio_catalog = QRadioButton("Catalogue Gaia (nom ou coordonnées)")
        self.radio_images = QRadioButton("3 images FITS (G, G_BP, G_RP)")
        self.radio_catalog.setChecked(True)
        mode_group = QButtonGroup(self)
        mode_group.addButton(self.radio_catalog)
        mode_group.addButton(self.radio_images)
        self.radio_catalog.toggled.connect(self._on_mode_change)
        src_layout.addWidget(self.radio_catalog)
        src_layout.addWidget(self.radio_images)

        self.frm_catalog = QWidget()
        cat_form = QFormLayout(self.frm_catalog)
        cat_form.setContentsMargins(0, 4, 0, 4)
        self.entry_query = QLineEdit("Hyades")
        self.entry_radius = QLineEdit("3.0")
        cat_form.addRow("Nom amas ou RA,Dec (deg):", self.entry_query)
        cat_form.addRow("Rayon (deg):", self.entry_radius)
        btn_gaia = QPushButton("Charger depuis Gaia")
        btn_gaia.clicked.connect(self._load_from_gaia)
        cat_form.addRow(btn_gaia)
        src_layout.addWidget(self.frm_catalog)

        self.frm_images = QWidget()
        img_layout = QVBoxLayout(self.frm_images)
        img_layout.setContentsMargins(0, 4, 0, 4)
        self.entry_g = QLineEdit()
        self.entry_gbp = QLineEdit()
        self.entry_grp = QLineEdit()
        for label, entry, band in (
            ("FITS G:", self.entry_g, "G"),
            ("FITS G_BP:", self.entry_gbp, "G_BP"),
            ("FITS G_RP:", self.entry_grp, "G_RP"),
        ):
            row = QHBoxLayout()
            row.addWidget(QLabel(label))
            row.addWidget(entry, 1)
            browse = QPushButton("…")
            browse.setFixedWidth(28)
            browse.clicked.connect(lambda _=False, b=band: self._browse_fits(b))
            row.addWidget(browse)
            img_layout.addLayout(row)
        btn_phot = QPushButton("Photométrie et associer")
        btn_phot.clicked.connect(self._load_from_images)
        img_layout.addWidget(btn_phot)
        btn_calib = QPushButton("Calibrer avec étoiles de réf. Gaia")
        btn_calib.clicked.connect(self._calibrate_with_gaia_reference)
        img_layout.addWidget(btn_calib)
        self.label_calib_status = QLabel("")
        self.label_calib_status.setStyleSheet(muted_label_qss())
        self.label_calib_status.setWordWrap(True)
        img_layout.addWidget(self.label_calib_status)
        src_layout.addWidget(self.frm_images)
        left.addWidget(src_box)

        ref_box = QGroupBox("Amas de référence (distance connue)")
        ref_layout = QVBoxLayout(ref_box)
        self.combo_ref = QComboBox()
        self.combo_ref.addItems([r[0] for r in REFERENCE_CLUSTERS])
        self.combo_ref.setCurrentIndex(0)
        ref_layout.addWidget(self.combo_ref)
        btn_ref = QPushButton("Charger amas de référence")
        btn_ref.clicked.connect(self._load_reference_cluster)
        ref_layout.addWidget(btn_ref)
        left.addWidget(ref_box)

        actions = QVBoxLayout()
        for text, slot, primary in (
            ("Tracer diagramme CMD", self._plot_cmd, True),
            ("Estimer distance (ajustement MS)", self._estimate_distance, False),
            ("Estimer âge (tour de courbe)", self._estimate_age, False),
            ("Exporter tableau CSV", self._export_csv, False),
        ):
            btn = QPushButton(text)
            if primary:
                btn.setProperty("primary", True)
            btn.clicked.connect(slot)
            actions.addWidget(btn)
        left.addLayout(actions)
        left.addStretch(1)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.plot = pg.PlotWidget(title="CMD")
        style_plot_widget(self.plot)
        self.plot.setLabel("bottom", "(G_BP - G_RP)", units="mag")
        self.plot.setLabel("left", "G", units="mag")
        self.plot.invertY(True)
        self.plot.addLegend()
        right_layout.addWidget(self.plot, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

        results = QGroupBox("Résultats (distance / âge)")
        res_layout = QVBoxLayout(results)
        self.label_results = QLabel("Chargez des données puis estimez la distance.")
        self.label_results.setWordWrap(True)
        res_layout.addWidget(self.label_results)
        root.addWidget(results)

        self._on_mode_change()

    def _on_mode_change(self) -> None:
        catalog = self.radio_catalog.isChecked()
        self.frm_catalog.setVisible(catalog)
        self.frm_images.setVisible(not catalog)

    def _keep_thread(self, pair: tuple[Any, Any]) -> None:
        self._busy_threads = [p for p in self._busy_threads if p[0] is not None]
        self._busy_threads.append(pair)

    # -------------------------------------------------------------- I/O
    def _browse_fits(self, band: str) -> None:
        path = get_open_file_name(
            self,
            f"Image FITS {band}",
            filter="FITS (*.fits *.fit);;Tous (*.*)",
        )
        if not path:
            return
        if band == "G":
            self.entry_g.setText(path)
        elif band == "G_BP":
            self.entry_gbp.setText(path)
        else:
            self.entry_grp.setText(path)

    def _load_from_gaia(self) -> None:
        if not ASTROQUERY_AVAILABLE or not ASTROPY_AVAILABLE:
            QMessageBox.critical(self, "Erreur", "astroquery / astropy requis.")
            return
        query = self.entry_query.text().strip()
        if not query:
            QMessageBox.warning(self, "Attention", "Saisissez un nom d'amas ou RA,Dec.")
            return
        try:
            radius_deg = float(self.entry_radius.text().strip().replace(",", "."))
        except ValueError:
            radius_deg = 3.0

        self.label_results.setText("Requête Gaia en cours…")

        def work():
            ra_deg, dec_deg = _resolve_query_to_radec(query)
            return _fetch_gaia_cone(ra_deg, dec_deg, radius_deg)

        pair = run_in_thread(
            work,
            on_finished=self._on_gaia_loaded,
            on_error=lambda msg: self._on_async_error("Gaia", msg),
            parent=self,
        )
        self._keep_thread(pair)

    def _on_gaia_loaded(self, table) -> None:
        self.data_table = table
        self._data_from_images = False
        self._wcs = None
        self.label_calib_status.setText("")
        n = len(table) if table is not None else 0
        self.label_results.setText(f"Amas chargé: {n} étoiles (Gaia).")
        QMessageBox.information(self, "OK", f"{n} étoiles chargées depuis Gaia.")

    def _load_from_images(self) -> None:
        if not PHOTUTILS_AVAILABLE or not ASTROPY_AVAILABLE:
            QMessageBox.critical(
                self, "Erreur", "photutils et astropy requis pour la photométrie sur images."
            )
            return
        path_g = self.entry_g.text().strip()
        path_gbp = self.entry_gbp.text().strip()
        path_grp = self.entry_grp.text().strip()
        if not path_g or not path_gbp or not path_grp:
            QMessageBox.warning(self, "Attention", "Indiquez les 3 fichiers FITS (G, G_BP, G_RP).")
            return
        self.label_results.setText("Photométrie FITS en cours…")

        def work():
            data_g, _, wcs_g = self._load_fits_and_photometry(path_g)
            data_gbp, _, _ = self._load_fits_and_photometry(path_gbp)
            data_grp, _, _ = self._load_fits_and_photometry(path_grp)
            if len(data_g) == 0:
                raise ValueError("Aucune source détectée dans l'image G.")
            from scipy.spatial import cKDTree

            def match_xy(pos_ref, pos_other, mag_other, max_sep=5.0):
                tree = cKDTree(pos_other)
                dists, idx = tree.query(pos_ref, k=1, distance_upper_bound=max_sep)
                out = np.full(len(pos_ref), np.nan)
                valid = np.isfinite(dists)
                out[valid] = mag_other[idx[valid]]
                return out

            pos_g = np.column_stack((data_g["x"], data_g["y"]))
            pos_gbp = (
                np.column_stack((data_gbp["x"], data_gbp["y"]))
                if len(data_gbp) > 0
                else np.zeros((0, 2))
            )
            pos_grp = (
                np.column_stack((data_grp["x"], data_grp["y"]))
                if len(data_grp) > 0
                else np.zeros((0, 2))
            )
            mag_g = (
                data_g["mag"]
                if "mag" in data_g.dtype.names
                else -2.5 * np.log10(data_g["flux"] + 1e-30)
            )
            if len(data_gbp) and "mag" in data_gbp.dtype.names:
                mag_gbp = data_gbp["mag"]
            else:
                mag_gbp = (
                    -2.5 * np.log10(data_gbp["flux"] + 1e-30)
                    if len(data_gbp)
                    else np.full(0, np.nan)
                )
            if len(data_grp) and "mag" in data_grp.dtype.names:
                mag_grp = data_grp["mag"]
            else:
                mag_grp = (
                    -2.5 * np.log10(data_grp["flux"] + 1e-30)
                    if len(data_grp)
                    else np.full(0, np.nan)
                )
            gbp_matched = match_xy(pos_g, pos_gbp, mag_gbp)
            grp_matched = match_xy(pos_g, pos_grp, mag_grp)
            table = Table(
                {
                    "x_pix": pos_g[:, 0],
                    "y_pix": pos_g[:, 1],
                    "phot_g_mean_mag": mag_g,
                    "phot_bp_mean_mag": gbp_matched,
                    "phot_rp_mean_mag": grp_matched,
                }
            )
            n_ok = int(np.sum(np.isfinite(gbp_matched) & np.isfinite(grp_matched)))
            return {
                "table": table,
                "wcs": wcs_g,
                "n": len(data_g),
                "n_ok": n_ok,
            }

        pair = run_in_thread(
            work,
            on_finished=self._on_images_loaded,
            on_error=lambda msg: self._on_async_error("Images", msg),
            parent=self,
        )
        self._keep_thread(pair)

    def _on_images_loaded(self, result: dict) -> None:
        self.data_table = result["table"]
        self._wcs = result["wcs"]
        self._data_from_images = True
        n, n_ok = result["n"], result["n_ok"]
        calib_hint = (
            " WCS présent: calibration Gaia possible."
            if self._wcs is not None
            else " Pas de WCS: ajoutez-en pour calibrer."
        )
        self.label_calib_status.setText(calib_hint)
        self.label_results.setText(f"Images: {n} sources ({n_ok} avec 3 bandes).{calib_hint}")
        QMessageBox.information(self, "OK", f"{n} sources; {n_ok} avec G, G_BP, G_RP.{calib_hint}")

    @staticmethod
    def _load_fits_and_photometry(path: str):
        with fits.open(path) as hdul:
            data = hdul[0].data
            header = hdul[0].header
        wcs = None
        if ASTROPY_AVAILABLE and WCS is not None:
            try:
                wcs = WCS(header)
                if not wcs.has_celestial:
                    wcs = None
            except Exception:
                wcs = None
        mean, median, std = sigma_clipped_stats(data, sigma=3.0)
        finder = DAOStarFinder(fwhm=3.0, threshold=5.0 * std)
        sources = finder(data - median)
        if sources is None or len(sources) == 0:
            return np.array([]), data, wcs
        positions = np.transpose((sources["xcentroid"], sources["ycentroid"]))
        apertures = CircularAperture(positions, r=4.0)
        annuli = CircularAnnulus(positions, r_in=8.0, r_out=12.0)
        ap_flux = aperture_photometry(data - median, apertures)
        bkg_flux = aperture_photometry(data - median, annuli)
        n_pix_ap = np.pi * 4.0**2
        n_pix_ann = np.pi * (12.0**2 - 8.0**2)
        bkg_mean = bkg_flux["aperture_sum"] / n_pix_ann
        flux = ap_flux["aperture_sum"] - bkg_mean * n_pix_ap
        mag = -2.5 * np.log10(flux + 1e-30)
        out = np.array(
            list(zip(positions[:, 0], positions[:, 1], flux, mag)),
            dtype=[("x", float), ("y", float), ("flux", float), ("mag", float)],
        )
        return out, data, wcs

    def _calibrate_with_gaia_reference(self) -> None:
        if not self._data_from_images or self.data_table is None:
            QMessageBox.warning(
                self,
                "Attention",
                "Calibration possible uniquement pour des données chargées depuis des images.",
            )
            return
        if self._wcs is None:
            QMessageBox.warning(
                self,
                "Attention",
                "Les en-têtes FITS doivent contenir un WCS pour associer aux étoiles Gaia.",
            )
            return
        if "x_pix" not in self.data_table.colnames or "y_pix" not in self.data_table.colnames:
            QMessageBox.warning(self, "Attention", "Données images sans positions pixel.")
            return
        if not ASTROQUERY_AVAILABLE:
            QMessageBox.critical(self, "Erreur", "astroquery requis pour interroger Gaia.")
            return

        table = self.data_table
        wcs = self._wcs
        self.label_results.setText("Calibration Gaia en cours…")

        def work():
            x = table["x_pix"]
            y = table["y_pix"]
            coords = wcs.pixel_to_world(x, y)
            if hasattr(coords, "ra"):
                ra_deg = coords.ra.deg
                dec_deg = coords.dec.deg
            else:
                ra_deg = np.array([c.ra.deg for c in coords])
                dec_deg = np.array([c.dec.deg for c in coords])
            center_ra = float(np.mean(ra_deg))
            center_dec = float(np.mean(dec_deg))
            radius_deg = max(
                0.05,
                1.5
                * np.max([np.ptp(ra_deg), np.ptp(dec_deg)])
                * np.cos(np.radians(center_dec)),
            )
            job = Gaia.launch_job_async(
                f"""
                SELECT source_id, ra, dec, phot_g_mean_mag, phot_bp_mean_mag, phot_rp_mean_mag
                FROM gaiadr3.gaia_source
                WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {center_ra}, {center_dec}, {radius_deg})) = 1
                AND phot_g_mean_mag IS NOT NULL AND phot_bp_mean_mag IS NOT NULL AND phot_rp_mean_mag IS NOT NULL
                AND phot_g_mean_mag < 21 AND phot_g_mean_mag > 10
                """
            )
            gaia_t = job.get_results()
            gaia_coords = SkyCoord(ra=gaia_t["ra"] * u.deg, dec=gaia_t["dec"] * u.deg)
            our_coords = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg)
            idx_gaia, sep2d, _ = our_coords.match_to_catalog_sky(gaia_coords)
            matched = sep2d.arcsec <= 2.0
            n_matched = int(np.sum(matched))
            if n_matched < 5:
                raise ValueError(
                    f"Seulement {n_matched} associations (< 5). Vérifiez le WCS ou le champ."
                )
            g_inst = np.asarray(table["phot_g_mean_mag"], dtype=float)
            bp_inst = np.asarray(table["phot_bp_mean_mag"], dtype=float)
            rp_inst = np.asarray(table["phot_rp_mean_mag"], dtype=float)
            g_gaia = np.asarray(gaia_t["phot_g_mean_mag"][idx_gaia], dtype=float)
            bp_gaia = np.asarray(gaia_t["phot_bp_mean_mag"][idx_gaia], dtype=float)
            rp_gaia = np.asarray(gaia_t["phot_rp_mean_mag"][idx_gaia], dtype=float)
            valid = matched & np.isfinite(g_inst) & np.isfinite(bp_inst) & np.isfinite(rp_inst)
            valid = valid & np.isfinite(g_gaia) & np.isfinite(bp_gaia) & np.isfinite(rp_gaia)
            zp_g = float(np.median(g_inst[valid] - g_gaia[valid]))
            zp_bp = float(np.median(bp_inst[valid] - bp_gaia[valid]))
            zp_rp = float(np.median(rp_inst[valid] - rp_gaia[valid]))
            return {
                "zp_g": zp_g,
                "zp_bp": zp_bp,
                "zp_rp": zp_rp,
                "n_matched": n_matched,
                "g": g_inst - zp_g,
                "bp": np.where(np.isfinite(bp_inst), bp_inst - zp_bp, np.nan),
                "rp": np.where(np.isfinite(rp_inst), rp_inst - zp_rp, np.nan),
            }

        pair = run_in_thread(
            work,
            on_finished=self._on_calib_done,
            on_error=lambda msg: self._on_async_error("Calibration", msg),
            parent=self,
        )
        self._keep_thread(pair)

    def _on_calib_done(self, result: dict) -> None:
        if self.data_table is None:
            return
        self.data_table["phot_g_mean_mag"] = result["g"]
        self.data_table["phot_bp_mean_mag"] = result["bp"]
        self.data_table["phot_rp_mean_mag"] = result["rp"]
        n_matched = result["n_matched"]
        zp_g = result["zp_g"]
        self.label_calib_status.setText(f"Calibré (ZP_G={zp_g:.2f}, {n_matched} réf.)")
        self.label_results.setText(
            f"Calibration Gaia appliquée ({n_matched} étoiles de réf., ZP_G={zp_g:.2f})."
        )
        QMessageBox.information(
            self,
            "OK",
            f"Calibration appliquée avec {n_matched} étoiles Gaia.\n"
            f"ZP_G={zp_g:.2f}, ZP_BP={result['zp_bp']:.2f}, ZP_RP={result['zp_rp']:.2f}",
        )

    def _load_reference_cluster(self) -> None:
        if not ASTROQUERY_AVAILABLE or not ASTROPY_AVAILABLE:
            QMessageBox.critical(self, "Erreur", "astroquery / astropy requis.")
            return
        idx = self.combo_ref.currentIndex()
        name, _radius, dist_pc = REFERENCE_CLUSTERS[idx]
        self.label_results.setText(f"Chargement référence {name}…")

        pair = run_in_thread(
            lambda: _fetch_reference_cluster_table(name),
            on_finished=lambda table: self._on_ref_loaded(table, name, dist_pc),
            on_error=lambda msg: self._on_async_error("Référence", msg),
            parent=self,
        )
        self._keep_thread(pair)

    def _on_ref_loaded(self, table, name: str, dist_pc: float) -> None:
        self.ref_table = table
        self.label_results.setText(
            f"Référence: {name} ({len(self.ref_table)} étoiles), distance {dist_pc} pc."
        )

    def _on_async_error(self, title: str, msg: str) -> None:
        logger.error("%s: %s", title, msg)
        self.label_results.setText(f"Erreur {title}: {msg}")
        QMessageBox.critical(self, "Erreur", f"{title}: {msg}")

    # -------------------------------------------------------------- plots / analyse
    def _plot_cmd(self) -> None:
        if self.data_table is None or len(self.data_table) == 0:
            QMessageBox.warning(self, "Attention", "Chargez d'abord les données de l'amas.")
            return
        self.plot.clear()
        self.plot.addLegend()
        g = np.asarray(self.data_table["phot_g_mean_mag"], dtype=float)
        bp = np.asarray(self.data_table["phot_bp_mean_mag"], dtype=float)
        rp = np.asarray(self.data_table["phot_rp_mean_mag"], dtype=float)
        color = bp - rp
        valid = np.isfinite(g) & np.isfinite(color)
        self.plot.plot(
            color[valid],
            g[valid],
            pen=None,
            symbol="o",
            symbolSize=5,
            symbolBrush=accent_brush(180),
            name="Amas",
        )
        if self.ref_table is not None and len(self.ref_table) > 0:
            gr = np.asarray(self.ref_table["phot_g_mean_mag"], dtype=float)
            br = np.asarray(self.ref_table["phot_bp_mean_mag"], dtype=float)
            rr = np.asarray(self.ref_table["phot_rp_mean_mag"], dtype=float)
            cr = br - rr
            valid_r = np.isfinite(gr) & np.isfinite(cr)
            if self._distance_modulus is not None and self.combo_ref.currentIndex() >= 0:
                _, _, d_ref_pc = REFERENCE_CLUSTERS[self.combo_ref.currentIndex()]
                d_ref_mod = 5.0 * np.log10(d_ref_pc) - 5.0
                shift = self._distance_modulus - d_ref_mod
                self.plot.plot(
                    cr[valid_r],
                    gr[valid_r] + shift,
                    pen=None,
                    symbol="o",
                    symbolSize=4,
                    symbolBrush=secondary_brush(140),
                    name="Réf. (ajustée)",
                )
            else:
                self.plot.plot(
                    cr[valid_r],
                    gr[valid_r],
                    pen=None,
                    symbol="o",
                    symbolSize=4,
                    symbolBrush=muted_brush(120),
                    name="Référence",
                )
        title = "CMD"
        if self._distance_pc is not None:
            title += f"  |  d = {self._distance_pc:.0f} pc"
        if self._age_gyr is not None:
            title += f"  |  âge = {self._age_gyr:.2f} Gyr"
        if self._age_model is not None:
            title += f"  ({self._age_model})"
        self.plot.setTitle(title)
        self.plot.setLabel("bottom", "(G_BP - G_RP)", units="mag")
        self.plot.setLabel("left", "G", units="mag")
        self.plot.invertY(True)

    def _estimate_distance(self) -> None:
        if self.data_table is None or self.ref_table is None:
            QMessageBox.warning(self, "Attention", "Chargez l'amas et un amas de référence.")
            return
        idx = self.combo_ref.currentIndex()
        _, _, d_ref_pc = REFERENCE_CLUSTERS[idx]
        g = np.asarray(self.data_table["phot_g_mean_mag"], dtype=float)
        color = np.asarray(self.data_table["phot_bp_mean_mag"], dtype=float) - np.asarray(
            self.data_table["phot_rp_mean_mag"], dtype=float
        )
        gr = np.asarray(self.ref_table["phot_g_mean_mag"], dtype=float)
        cr = np.asarray(self.ref_table["phot_bp_mean_mag"], dtype=float) - np.asarray(
            self.ref_table["phot_rp_mean_mag"], dtype=float
        )
        valid = (
            np.isfinite(g)
            & np.isfinite(color)
            & (color > 0.2)
            & (color < 2.5)
            & (g > 10)
            & (g < 18)
        )
        valid_r = (
            np.isfinite(gr)
            & np.isfinite(cr)
            & (cr > 0.2)
            & (cr < 2.5)
            & (gr > 10)
            & (gr < 18)
        )
        if np.sum(valid) < 5 or np.sum(valid_r) < 5:
            QMessageBox.warning(
                self, "Attention", "Pas assez de points en séquence principale pour l'ajustement."
            )
            return
        from scipy.stats import binned_statistic

        bins_c = np.linspace(0.3, 2.2, 15)
        ms_obs, _, _ = binned_statistic(color[valid], g[valid], statistic="median", bins=bins_c)
        ms_ref, be, _ = binned_statistic(cr[valid_r], gr[valid_r], statistic="median", bins=bins_c)
        ok = np.isfinite(ms_obs) & np.isfinite(ms_ref)
        if np.sum(ok) < 3:
            QMessageBox.warning(self, "Attention", "Ajustement impossible (bins vides).")
            return
        dm = float(np.median(ms_obs[ok] - ms_ref[ok]))
        d_ref_mod = 5.0 * np.log10(d_ref_pc) - 5.0
        d_amas_mod = d_ref_mod + dm
        d_amas_pc = 10.0 ** ((d_amas_mod + 5.0) / 5.0)
        self._distance_pc = float(d_amas_pc)
        self._distance_modulus = float(d_amas_mod)
        txt = f"Distance: {d_amas_pc:.1f} pc (module {d_amas_mod:.2f})."
        if self._age_gyr is not None:
            txt += f" Âge: {self._age_gyr:.2f} Gyr."
        self.label_results.setText(txt)
        self._plot_cmd()
        QMessageBox.information(
            self,
            "Distance",
            f"Distance estimée: {d_amas_pc:.1f} pc\n"
            f"(module de distance m-M = {d_amas_mod:.2f} mag)\n\n"
            "Vous pouvez maintenant estimer l'âge.",
        )

    def _estimate_age(self) -> None:
        if self.data_table is None or len(self.data_table) == 0:
            QMessageBox.warning(self, "Attention", "Chargez d'abord les données de l'amas.")
            return
        if self._distance_modulus is None:
            QMessageBox.warning(
                self,
                "Attention",
                "Estimez d'abord la distance (nécessaire pour passer en magnitude absolue).",
            )
            return
        g = np.asarray(self.data_table["phot_g_mean_mag"], dtype=float)
        bp = np.asarray(self.data_table["phot_bp_mean_mag"], dtype=float)
        rp = np.asarray(self.data_table["phot_rp_mean_mag"], dtype=float)
        color = bp - rp
        valid = np.isfinite(g) & np.isfinite(color) & (color >= 0.2) & (color <= 2.2) & (g <= 18)
        if np.sum(valid) < 10:
            QMessageBox.warning(self, "Attention", "Pas assez de points valides pour estimer l'âge.")
            return
        M_G = g[valid] - self._distance_modulus
        color_v = color[valid]
        from scipy.stats import binned_statistic
        from scipy.interpolate import interp1d

        bins_c = np.linspace(0.3, 2.0, 18)
        ms_bright, be, _ = binned_statistic(
            color_v, M_G, statistic=lambda x: np.percentile(x, 10), bins=bins_c
        )
        bc = (be[:-1] + be[1:]) / 2
        ok = np.isfinite(ms_bright)
        if np.sum(ok) < 3:
            QMessageBox.warning(self, "Attention", "Impossible de déterminer le tour de courbe.")
            return
        idx_min = int(np.nanargmin(ms_bright))
        color_to = float(bc[idx_min])
        M_G_to = float(ms_bright[idx_min])

        if PARSEC_AVAILABLE and fetch_parsec_turnoff_grid is not None:
            grid = fetch_parsec_turnoff_grid(
                logage_min=8.0, logage_max=10.2, step=0.2, MH=0.0
            )
            if grid and len(grid) >= 3:
                log_age_yr = np.array([row[0] for row in grid])
                color_iso = np.array([row[1] for row in grid])
                M_G_iso = np.array([row[2] for row in grid])
                ok_iso = np.isfinite(color_iso) & np.isfinite(M_G_iso)
                if np.sum(ok_iso) >= 3:
                    log_age_yr = log_age_yr[ok_iso]
                    color_iso = color_iso[ok_iso]
                    M_G_iso = M_G_iso[ok_iso]
                    d2 = (color_to - color_iso) ** 2 + (M_G_to - M_G_iso) ** 2
                    idx_best = int(np.argmin(d2))
                    if idx_best == 0 or idx_best == len(log_age_yr) - 1:
                        log_age_est = float(log_age_yr[idx_best])
                    else:
                        f_log = interp1d(
                            color_iso, log_age_yr, kind="linear", fill_value="extrapolate"
                        )
                        log_age_est = float(f_log(color_to))
                    age_gyr = 10.0 ** (log_age_est - 9.0)
                    self._age_gyr = age_gyr
                    self._age_model = "PARSEC"
                    self.label_results.setText(
                        f"Distance: {self._distance_pc:.1f} pc. Âge: {age_gyr:.2f} Gyr (PARSEC)."
                    )
                    self._plot_cmd()
                    QMessageBox.information(
                        self,
                        "Âge",
                        f"Âge estimé: {age_gyr:.2f} Gyr\n(log(age/an) ~ {log_age_est:.1f})\n\n"
                        "Modèle: PARSEC (ezpadova), métallicité solaire.",
                    )
                    return

        log_age_yr = np.array([8.0, 8.5, 9.0, 9.3, 9.5, 9.7, 10.0, 10.2])
        color_iso = np.array([0.25, 0.45, 0.62, 0.78, 0.88, 0.98, 1.08, 1.15])
        M_G_iso = np.array([1.8, 2.6, 3.2, 3.7, 4.0, 4.25, 4.5, 4.7])
        d2 = (color_to - color_iso) ** 2 + (M_G_to - M_G_iso) ** 2
        idx_best = int(np.argmin(d2))
        if idx_best == 0 or idx_best == len(log_age_yr) - 1:
            log_age_est = float(log_age_yr[idx_best])
        else:
            f_log = interp1d(color_iso, log_age_yr, kind="linear", fill_value="extrapolate")
            log_age_est = float(f_log(color_to))
        age_gyr = 10.0 ** (log_age_est - 9.0)
        self._age_gyr = age_gyr
        self._age_model = "grille empirique"
        model_name = "grille empirique (PARSEC: pip install ezpadova)"
        self.label_results.setText(
            f"Distance: {self._distance_pc:.1f} pc. Âge: {age_gyr:.2f} Gyr ({model_name})."
        )
        self._plot_cmd()
        QMessageBox.information(
            self,
            "Âge",
            f"Âge estimé: {age_gyr:.2f} Gyr\n(log(age/an) ~ {log_age_est:.1f})\n\nModèle: {model_name}",
        )

    def _export_csv(self) -> None:
        if self.data_table is None or len(self.data_table) == 0:
            QMessageBox.warning(self, "Attention", "Aucune donnée à exporter.")
            return
        path = get_save_file_name(
            self, "Exporter CSV", filter="CSV (*.csv);;Tous (*.*)"
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            self.data_table.write(path, format="csv", overwrite=True)
            QMessageBox.information(self, "OK", f"Tableau exporté vers {path}")
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", str(exc))
