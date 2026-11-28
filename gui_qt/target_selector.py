# -*- coding: utf-8 -*-
"""Sélection T1 + comparateurs Gaia — dialog Qt, NpoapImageView.

Réutilise les helpers Gaia purs de ``gui.target_selector`` (pas de fenêtres Tk).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.image_view import NpoapImageView
from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import ACCENT, muted_label_qss

logger = logging.getLogger(__name__)

from gui_qt.helpers.gaia_comps import (
    _angular_radius_pixels,
    _gaia_table_skycoord,
    _load_fits_image_2d,
    _pixel_to_sky,
    _query_gaia_comparators_for_t1,
    _query_gaia_field_table,
    _sky_to_pixel,
    find_comparison_stars,
)

try:
    from astropy.coordinates import SkyCoord
    import astropy.units as u
    from astroquery.vizier import Vizier

    Vizier.VIZIER_SERVER = "vizier.cfa.harvard.edu"
    Vizier.ROW_LIMIT = 5000
except ImportError:  # pragma: no cover
    SkyCoord = None  # type: ignore[misc, assignment]
    u = None  # type: ignore[misc, assignment]
    Vizier = None  # type: ignore[misc, assignment]

try:
    from core.photometry_pipeline import (
        estimate_fwhm_marginal,
        launch_photometry_aperture,
        refine_centroid,
    )
except ImportError:  # pragma: no cover
    estimate_fwhm_marginal = None  # type: ignore[assignment]
    launch_photometry_aperture = None  # type: ignore[assignment]
    refine_centroid = None  # type: ignore[assignment]


class TargetSelectorDialog(QDialog):
    """Fenêtre Qt : clic gauche = T1 + Gaia comps ; clic droit = FWHM diagnostic."""

    def __init__(
        self,
        fits_path: str | Path,
        parent: QWidget | None = None,
        *,
        on_selection_done: Callable | None = None,
        is_asteroid: bool = False,
        ephemeris_data=None,
        header_target_coord=None,
        max_comps: int = 15,
        comps_full_fov: bool = False,
        comp_search_radius_arcmin: float = 45.0,
        comp_mag_delta: float = 2.5,
        wcs=None,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.fits_path = Path(fits_path)
        self.on_selection_done = on_selection_done or launch_photometry_aperture
        self.is_asteroid = bool(is_asteroid)
        self.ephemeris_data = ephemeris_data
        self.header_target_coord = header_target_coord
        self.max_comps = int(max_comps)
        self.comps_full_fov = bool(comps_full_fov)
        self.comp_search_radius_arcmin = float(comp_search_radius_arcmin)
        self.comp_mag_delta = float(comp_mag_delta)

        mode = (
            f"champ complet, {self.max_comps} comps"
            if self.comps_full_fov
            else f"{self.max_comps} comps / {self.comp_search_radius_arcmin:.0f}′"
        )
        self.setWindowTitle(f"Sélection Cibles — {self.fits_path.name} ({mode})")
        self.resize(1450, 850)

        try:
            self.data, self.header, wcs_loaded = _load_fits_image_2d(self.fits_path)
        except Exception as exc:
            QMessageBox.critical(self, "Erreur FITS", f"Impossible d'ouvrir l'image :\n{exc}")
            self._abort_init = True
            return
        self._abort_init = False
        self.wcs = wcs if wcs is not None else wcs_loaded
        self.ny, self.nx = int(self.data.shape[0]), int(self.data.shape[1])

        self.state: dict[str, Any] = {
            "comps": [],
            "comp_enabled": [],
            "mag_t1": None,
            "bp_rp_t1": None,
            "target": None,
            "fwhm_t1": None,
            "t1_xy": None,
        }
        self._overlay_items: list[Any] = []
        self._worker_pair = None

        self._build_ui()
        self.image_view.set_image(self.data, auto_range=True)
        self._draw_header_t1()
        self._proxy = pg.SignalProxy(
            self.image_view.view.getView().scene().sigMouseClicked,
            rateLimit=40,
            slot=self._on_mouse_clicked,
        )

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        left = QWidget()
        left_l = QVBoxLayout(left)
        left_l.addWidget(QLabel("Étoiles sélectionnées (coordonnées Gaia)"))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["", "ID", "Mag", "BP-RP", "RA (deg)", "Dec (deg)"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        left_l.addWidget(self.table, stretch=1)
        btn_ok = QPushButton("Valider la sélection")
        btn_ok.clicked.connect(self._validate)
        left_l.addWidget(btn_ok)
        splitter.addWidget(left)

        right = QWidget()
        right_l = QVBoxLayout(right)
        self.status = QLabel(
            "Mode sélection — clic gauche : T1 · clic droit : diagnostic FWHM"
        )
        self.status.setStyleSheet(muted_label_qss())
        right_l.addWidget(self.status)
        self.image_view = NpoapImageView(self)
        right_l.addWidget(self.image_view, stretch=1)
        splitter.addWidget(right)
        splitter.setSizes([480, 970])

    def _viewbox(self):
        return self.image_view.view.getView()

    def _clear_overlays(self, *, keep_header: bool = True) -> None:
        vb = self._viewbox()
        keep = []
        for item in self._overlay_items:
            label = getattr(item, "_npoap_label", "")
            if keep_header and label == "header_t1":
                keep.append(item)
                continue
            try:
                vb.removeItem(item)
            except Exception:
                pass
        self._overlay_items = keep

    def _add_circle(self, x: float, y: float, r: float, color, *, label: str = "") -> None:
        # EllipseROI centre + taille — ou ScatterPlot ; cercle via CircleROI
        from PySide6.QtGui import QColor, QPen
        from PySide6.QtWidgets import QGraphicsEllipseItem

        ell = QGraphicsEllipseItem(x - r, y - r, 2 * r, 2 * r)
        pen = QPen(QColor(color))
        pen.setWidth(2)
        ell.setPen(pen)
        ell.setBrush(Qt.BrushStyle.NoBrush)
        ell.setZValue(20)
        ell._npoap_label = label  # type: ignore[attr-defined]
        self._viewbox().addItem(ell)
        self._overlay_items.append(ell)

    def _add_rect(self, x: float, y: float, half: float, color, *, label: str = "") -> None:
        from PySide6.QtGui import QColor, QPen
        from PySide6.QtWidgets import QGraphicsRectItem

        rect = QGraphicsRectItem(x - half, y - half, 2 * half, 2 * half)
        pen = QPen(QColor(color))
        pen.setWidth(2)
        rect.setPen(pen)
        rect.setBrush(Qt.BrushStyle.NoBrush)
        rect.setZValue(20)
        rect._npoap_label = label  # type: ignore[attr-defined]
        self._viewbox().addItem(rect)
        self._overlay_items.append(rect)

    def _add_text(self, x: float, y: float, text: str, color) -> None:
        ti = pg.TextItem(text, color=color, anchor=(0, 1))
        ti.setPos(x + 18, y + 18)
        ti.setZValue(21)
        ti._npoap_label = "anno"  # type: ignore[attr-defined]
        self._viewbox().addItem(ti)
        self._overlay_items.append(ti)

    def _draw_header_t1(self) -> None:
        if SkyCoord is None:
            return
        try:
            target = self.header_target_coord
            if target is None:
                ra_h = self.header.get("OBJCTRA") or self.header.get("RA")
                dec_h = self.header.get("OBJCTDEC") or self.header.get("DEC")
                if not ra_h or not dec_h:
                    return
                try:
                    ra_val = float(ra_h)
                    dec_val = float(dec_h)
                    if ra_val > 24.0:
                        target = SkyCoord(ra_val, dec_val, unit=(u.deg, u.deg))
                    else:
                        target = SkyCoord(ra_h, dec_h, unit=(u.hourangle, u.deg))
                except Exception:
                    target = SkyCoord(float(ra_h), float(dec_h), unit=(u.deg, u.deg))
            tx, ty = _sky_to_pixel(self.wcs, target)
            if np.isfinite(tx) and np.isfinite(ty):
                self._add_circle(float(tx), float(ty), 30, "#E0A03A", label="header_t1")
        except Exception as exc:
            logger.warning("T1 header : %s", exc)

    def _on_mouse_clicked(self, event_tuple) -> None:
        if getattr(self, "_abort_init", False):
            return
        ev = event_tuple[0] if isinstance(event_tuple, tuple) else event_tuple
        if not hasattr(ev, "scenePos"):
            return
        pos = self._viewbox().mapSceneToView(ev.scenePos())
        x_raw, y_raw = float(pos.x()), float(pos.y())
        if not np.isfinite(x_raw) or not np.isfinite(y_raw):
            return
        if refine_centroid is None or estimate_fwhm_marginal is None:
            QMessageBox.warning(self, "Photométrie", "core.photometry_pipeline indisponible.")
            return
        try:
            x_c, y_c = refine_centroid(self.data, x_raw, y_raw)
            if not np.isfinite(x_c) or not np.isfinite(y_c):
                raise ValueError("Centroidage échoué")
            fwhm_info = estimate_fwhm_marginal(self.data, x_c, y_c)
            coord = _pixel_to_sky(self.wcs, x_c, y_c)
        except Exception as exc:
            logger.error("Centroidage : %s", exc)
            return

        btn = ev.button()
        if btn == Qt.MouseButton.RightButton:
            self._on_right_click(x_c, y_c, fwhm_info)
        elif btn == Qt.MouseButton.LeftButton:
            self._on_left_click(x_c, y_c, coord)

    def _on_right_click(self, x_c, y_c, fwhm_info) -> None:
        fwhm_val = fwhm_info[0] if fwhm_info and fwhm_info[0] else None
        if self.state["target"] is not None and fwhm_val is not None:
            try:
                tx, ty = _sky_to_pixel(self.wcs, self.state["target"])
                if np.hypot(x_c - tx, y_c - ty) < 50:
                    self.state["fwhm_t1"] = float(fwhm_val)
            except Exception:
                pass
        msg = (
            f"Position ({x_c:.1f}, {y_c:.1f})\n"
            f"FWHM ≈ {fwhm_val:.2f} px" if fwhm_val is not None else
            f"Position ({x_c:.1f}, {y_c:.1f})\nFWHM indisponible"
        )
        self.status.setText(f"Diagnostic @ {x_c:.1f},{y_c:.1f}")
        QMessageBox.information(self, "Diagnostic FWHM", msg)

    def _on_left_click(self, x_c, y_c, coord) -> None:
        self.status.setText("Interrogation Gaia…")
        self._clear_overlays(keep_header=True)
        self.state.update(
            {
                "comps": [],
                "comp_enabled": [],
                "mag_t1": None,
                "bp_rp_t1": None,
                "target": coord,
                "t1_xy": (x_c, y_c),
            }
        )
        self._add_circle(x_c, y_c, 20, "#C45C5C", label="t1")
        self._add_text(x_c, y_c, "T1", ACCENT)
        if not self.comps_full_fov:
            r_px = _angular_radius_pixels(
                self.wcs, x_c, y_c, self.comp_search_radius_arcmin
            )
            self._add_circle(x_c, y_c, r_px, "#5AA88C", label="comp_fov")
        self._refresh_table()

        target_click = coord
        axes_swapped = {"v": False}
        is_asteroid = self.is_asteroid
        eph = self.ephemeris_data
        header = self.header
        wcs = self.wcs
        data = self.data
        max_comps = self.max_comps
        mag_delta = self.comp_mag_delta
        radius = self.comp_search_radius_arcmin
        full_fov = self.comps_full_fov
        comp_max_sep = None if full_fov else float(radius) * 60.0

        def task():
            err_msg = None
            warn_msg = None
            cand = []
            t1_mag = None
            bp_rp = None
            try:
                if is_asteroid and eph is not None:
                    from astropy.time import Time

                    date_obs = header.get("DATE-OBS") or header.get("DATE")
                    if date_obs and "datetime_jd" in eph.colnames and "V" in eph.colnames:
                        jd_obs = Time(date_obs, scale="utc").jd
                        t1_mag = float(np.interp(jd_obs, eph["datetime_jd"], eph["V"]))
                elif Vizier is not None:
                    v = Vizier(
                        columns=[
                            "RA_ICRS",
                            "DE_ICRS",
                            "Gmag",
                            "bp_rp",
                            "phot_variable_flag",
                        ],
                        row_limit=5000,
                    )
                    res = v.query_region(
                        target_click, radius=2.5 * u.arcsec, catalog="I/355/gaiadr3"
                    )
                    if res and len(res[0]) > 0:
                        tab = res[0]
                        gaia_coords = _gaia_table_skycoord(tab)
                        idx = int(np.argmin(target_click.separation(gaia_coords)))
                        if "Gmag" in tab.colnames and not np.ma.is_masked(tab["Gmag"][idx]):
                            t1_mag = float(tab["Gmag"][idx])
                        if "bp_rp" in tab.colnames and not np.ma.is_masked(tab["bp_rp"][idx]):
                            bp_rp = float(tab["bp_rp"][idx])
                        if t1_mag is None:
                            err_msg = "Pas de Gmag Gaia pour cette position."
                    else:
                        err_msg = "Aucune étoile Gaia trouvée pour T1."
                else:
                    err_msg = "astroquery.vizier indisponible."

                if err_msg is None and t1_mag is not None:
                    if full_fov:
                        gaia_field = _query_gaia_field_table(wcs, data.shape)
                    else:
                        gaia_field = _query_gaia_comparators_for_t1(
                            wcs,
                            data.shape,
                            target_click,
                            radius,
                            t1_mag=t1_mag,
                            mag_delta=mag_delta,
                        )
                    if gaia_field is not None and len(gaia_field) > 0:
                        cand = find_comparison_stars(
                            gaia_field,
                            wcs,
                            data,
                            target_click,
                            t1_mag,
                            max_comps=max_comps,
                            mag_delta=mag_delta,
                            min_sep_from_t1_arcsec=10.0,
                            max_sep_from_t1_arcsec=comp_max_sep,
                            chip_margin_frac=0.01,
                            spread_on_field=False,
                            axes_swapped=axes_swapped,
                        )
                        if not cand:
                            warn_msg = (
                                f"Aucun comparateur dans {radius:.0f}′ "
                                f"(G ± {mag_delta:.1f} autour de T1={t1_mag:.2f})."
                            )
                    elif not is_asteroid:
                        warn_msg = "Aucune étoile Gaia DR3 sur le champ."
            except Exception as exc:
                logger.exception("Gaia sélection")
                err_msg = str(exc)
            return {
                "err": err_msg,
                "warn": warn_msg,
                "cand": cand,
                "t1_mag": t1_mag,
                "bp_rp": bp_rp,
                "axes_swapped": axes_swapped.get("v", False),
            }

        def done(payload):
            self._worker_pair = None
            if not payload:
                return
            if payload["err"]:
                QMessageBox.critical(self, "Gaia", payload["err"])
                self.status.setText(payload["err"])
                return
            self.state["mag_t1"] = payload["t1_mag"]
            self.state["bp_rp_t1"] = payload["bp_rp"]
            self.state["comps"] = list(payload["cand"])
            self.state["comp_enabled"] = [True] * len(self.state["comps"])
            swapped = payload["axes_swapped"]
            for i, (cc, mm, val_bp) in enumerate(self.state["comps"]):
                cx, cy = _sky_to_pixel(self.wcs, cc)
                if swapped:
                    cx, cy = cy, cx
                self._add_rect(float(cx), float(cy), 15, "#5BC0DE", label=f"C{i+1}")
                self._add_text(float(cx), float(cy), f"C{i+1}", "#5BC0DE")
            self._refresh_table()
            if payload["warn"]:
                QMessageBox.warning(self, "Comparateurs", payload["warn"])
            self.status.setText(
                f"T1 (Mag: {self.state['mag_t1'] or '?'}). "
                f"{len(self.state['comps'])} comparateurs."
            )

        def err(msg: str):
            self._worker_pair = None
            QMessageBox.critical(self, "Gaia", msg)
            self.status.setText(msg)

        self._worker_pair = run_in_thread(
            task, on_finished=done, on_error=err, parent=self
        )

    def _refresh_table(self) -> None:
        rows = (1 if self.state["target"] is not None else 0) + len(self.state["comps"])
        self.table.setRowCount(rows)
        r = 0
        if self.state["target"] is not None:
            t = self.state["target"]
            mag = self.state.get("mag_t1")
            bprp = self.state.get("bp_rp_t1")
            chk = QTableWidgetItem("")
            chk.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(r, 0, chk)
            self.table.setCellWidget(r, 0, QCheckBox())
            self.table.cellWidget(r, 0).setChecked(True)
            self.table.cellWidget(r, 0).setEnabled(False)
            self.table.setItem(r, 1, QTableWidgetItem("T1"))
            self.table.setItem(r, 2, QTableWidgetItem(f"{mag:.2f}" if mag else "?"))
            self.table.setItem(
                r, 3, QTableWidgetItem(f"{bprp:.2f}" if bprp is not None else "-")
            )
            self.table.setItem(r, 4, QTableWidgetItem(f"{t.ra.deg:.5f}"))
            self.table.setItem(r, 5, QTableWidgetItem(f"{t.dec.deg:.5f}"))
            r += 1
        for i, comp in enumerate(self.state["comps"]):
            if isinstance(comp, dict):
                coord, mag, bp_rp = comp["coord"], comp["mag"], comp.get("bp_rp")
            else:
                coord, mag, bp_rp = comp[0], comp[1], comp[2] if len(comp) > 2 else None
            cb = QCheckBox()
            cb.setChecked(
                self.state["comp_enabled"][i]
                if i < len(self.state["comp_enabled"])
                else True
            )
            cb.stateChanged.connect(
                lambda state, idx=i: self._set_comp_enabled(idx, state)
            )
            self.table.setCellWidget(r, 0, cb)
            self.table.setItem(r, 1, QTableWidgetItem(f"C{i+1}"))
            self.table.setItem(r, 2, QTableWidgetItem(f"{mag:.2f}" if mag else "?"))
            self.table.setItem(
                r, 3, QTableWidgetItem(f"{bp_rp:.2f}" if bp_rp is not None else "-")
            )
            self.table.setItem(r, 4, QTableWidgetItem(f"{coord.ra.deg:.5f}"))
            self.table.setItem(r, 5, QTableWidgetItem(f"{coord.dec.deg:.5f}"))
            r += 1

    def _set_comp_enabled(self, idx: int, state: int) -> None:
        if 0 <= idx < len(self.state["comp_enabled"]):
            self.state["comp_enabled"][idx] = state == Qt.CheckState.Checked.value or bool(
                state
            )

    def _validate(self) -> None:
        if self.state["target"] is None:
            QMessageBox.warning(self, "Stop", "Définissez T1 avant de valider.")
            return
        final_comps = []
        for i, comp in enumerate(self.state["comps"]):
            enabled = (
                self.state["comp_enabled"][i]
                if i < len(self.state["comp_enabled"])
                else True
            )
            if not enabled:
                continue
            if isinstance(comp, dict):
                final_comps.append(comp["coord"])
            else:
                final_comps.append(comp[0])
        target_data = {"coord": self.state["target"]}
        if self.state["fwhm_t1"] is not None:
            target_data["fwhm"] = self.state["fwhm_t1"]
        if self.state.get("mag_t1") is not None:
            target_data["mag"] = self.state["mag_t1"]
        if callable(self.on_selection_done):
            self.on_selection_done(self.fits_path, target_data, final_comps)
        self.accept()


def launch_target_selection(
    fits_path,
    on_selection_done=None,
    parent: QWidget | None = None,
    **kwargs,
) -> TargetSelectorDialog | None:
    """Ouvre le dialog Qt de sélection (équivalent de gui.target_selector.launch_*)."""
    dlg = TargetSelectorDialog(
        fits_path,
        parent=parent,
        on_selection_done=on_selection_done or launch_photometry_aperture,
        **kwargs,
    )
    if getattr(dlg, "_abort_init", False):
        dlg.deleteLater()
        return None
    dlg.show()
    return dlg


class TargetSelector:
    def __init__(self, fits_path=None, on_selection_done=None):
        self.fits_path = fits_path
        self.on_selection_done = on_selection_done or launch_photometry_aperture

    def run(self, fits_path=None, on_selection_done=None, parent=None):
        return launch_target_selection(
            fits_path or self.fits_path,
            on_selection_done or self.on_selection_done,
            parent=parent,
        )

    @staticmethod
    def open(fits_path, on_selection_done=None, parent=None, **kwargs):
        return launch_target_selection(
            fits_path, on_selection_done, parent=parent, **kwargs
        )
