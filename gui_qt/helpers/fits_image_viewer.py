# -*- coding: utf-8 -*-
"""Fenêtre Qt de visualisation FITS (navigation + stretch + overlays).

Surcouches catalogue via ``core.vizier_fov_query`` (VizieR / IMCCE SkyBoT).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.image_view import NpoapImageView
from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

try:
    from astropy.io import fits
except ImportError:  # pragma: no cover
    fits = None  # type: ignore[assignment]

try:
    from core.vizier_fov_query import (
        ASTROQUERY_VIZIER,
        CDSCLIENT_AVAILABLE,
        EOD_AVAILABLE,
        IMCCE_SKYBOT_AVAILABLE,
        FovOverlayObject,
        observation_time_from_header,
        overlay_contains_pixel,
        query_fov_overlays,
        wcs_from_image_hdu,
    )
except ImportError:  # pragma: no cover
    ASTROQUERY_VIZIER = False
    CDSCLIENT_AVAILABLE = False
    EOD_AVAILABLE = False
    IMCCE_SKYBOT_AVAILABLE = False
    FovOverlayObject = Any  # type: ignore[misc, assignment]
    observation_time_from_header = None  # type: ignore[assignment]
    overlay_contains_pixel = None  # type: ignore[assignment]
    query_fov_overlays = None  # type: ignore[assignment]
    wcs_from_image_hdu = None  # type: ignore[assignment]


def list_fits_files(directory: Path) -> list[Path]:
    patterns = ("*.fits", "*.fit", "*.fts", "*.FITS", "*.FIT", "*.FTS")
    seen: set[Path] = set()
    out: list[Path] = []
    for pat in patterns:
        for p in sorted(directory.glob(pat)):
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                out.append(p)
    return out


class FitsImageViewerDialog(QDialog):
    """Visualiseur d'un répertoire FITS + surcouches catalogue."""

    def __init__(
        self,
        directory: Path,
        parent: QWidget | None = None,
        *,
        on_current_path: Callable[[Path], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Visualisation des images (Qt)")
        self.resize(1170, 910)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        self.directory = Path(directory)
        self._on_current_path = on_current_path
        self.image_files = list_fits_files(self.directory)
        if not self.image_files:
            QMessageBox.warning(
                self,
                "Aucune image",
                f"Aucun fichier FITS trouvé dans :\n{self.directory}",
            )
            QTimer.singleShot(0, self.reject)
            return

        self.current_index = 0
        self.current_fits_path: Path | None = None
        self.current_header = None
        self.current_wcs = None
        self.current_shape = None
        self.current_data: np.ndarray | None = None
        self._vizier_overlays: list = []
        self._overlay_graphics: list = []
        self._vizier_fetch_gen = 0
        self._worker_pair = None
        self._auto_play = False
        self._play_timer = QTimer(self)
        self._play_timer.timeout.connect(self._auto_next)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        self.info_label = QLabel("")
        root.addWidget(self.info_label)

        stretch_row = QHBoxLayout()
        stretch_row.addWidget(QLabel("Contraste"))
        self.contrast_slider = QSlider(Qt.Orientation.Horizontal)
        self.contrast_slider.setRange(25, 400)
        self.contrast_slider.setValue(100)
        self.contrast_slider.valueChanged.connect(self._on_stretch_changed)
        stretch_row.addWidget(self.contrast_slider, stretch=1)
        self.contrast_value = QLabel("1.00")
        self.contrast_value.setFixedWidth(40)
        stretch_row.addWidget(self.contrast_value)
        btn_c = QPushButton("Défaut")
        btn_c.clicked.connect(self._reset_contrast)
        stretch_row.addWidget(btn_c)
        root.addLayout(stretch_row)

        bright_row = QHBoxLayout()
        bright_row.addWidget(QLabel("Luminosité"))
        self.brightness_slider = QSlider(Qt.Orientation.Horizontal)
        self.brightness_slider.setRange(-100, 100)
        self.brightness_slider.setValue(0)
        self.brightness_slider.valueChanged.connect(self._on_stretch_changed)
        bright_row.addWidget(self.brightness_slider, stretch=1)
        self.brightness_value = QLabel("+0.00")
        self.brightness_value.setFixedWidth(48)
        bright_row.addWidget(self.brightness_value)
        btn_b = QPushButton("Zéro")
        btn_b.clicked.connect(self._reset_brightness)
        bright_row.addWidget(btn_b)
        root.addLayout(bright_row)

        viz_box = QWidget()
        viz_l = QVBoxLayout(viz_box)
        viz_l.setContentsMargins(0, 0, 0, 0)
        viz_title = QLabel("Surcouches catalogue (VizieR / IMCCE)")
        viz_l.addWidget(viz_title)
        hint = QLabel(
            "Exoplanètes : EOD / Vizier V/151 · Galaxies GLADE+ · Variables VSX · "
            "Système solaire : IMCCE SkyBoT."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(muted_label_qss())
        viz_l.addWidget(hint)
        viz_row = QHBoxLayout()
        self.cb_exo = QCheckBox("Exoplanètes (V/151)")
        self.cb_exo.setChecked(True)
        self.cb_gal = QCheckBox("Galaxies GLADE+")
        self.cb_gal.setChecked(True)
        self.cb_var = QCheckBox("Variables VSX")
        self.cb_var.setChecked(True)
        self.cb_ss = QCheckBox("Syst. solaire (IMCCE SkyBoT)")
        for cb in (self.cb_exo, self.cb_gal, self.cb_var, self.cb_ss):
            viz_row.addWidget(cb)
        btn_refresh = QPushButton("Actualiser Vizier")
        btn_refresh.clicked.connect(self._schedule_vizier_fetch)
        viz_row.addWidget(btn_refresh)
        viz_l.addLayout(viz_row)
        self.vizier_status = QLabel("")
        self.vizier_status.setStyleSheet(muted_label_qss())
        viz_l.addWidget(self.vizier_status)
        root.addWidget(viz_box)

        self.image_view = NpoapImageView(self)
        root.addWidget(self.image_view, stretch=1)
        self._click_proxy = pg.SignalProxy(
            self.image_view.view.getView().scene().sigMouseClicked,
            rateLimit=40,
            slot=self._on_scene_click,
        )

        nav = QHBoxLayout()
        nav.addStretch(1)
        for text, slot in (
            ("Première", self._first),
            ("Précédent", self._previous),
            ("Défilement auto", self._toggle_auto_play),
            ("Suivant", self._next),
            ("Dernière", self._last),
        ):
            btn = QPushButton(text)
            if text == "Défilement auto":
                self.play_btn = btn
            btn.clicked.connect(slot)
            nav.addWidget(btn)
        nav.addStretch(1)
        root.addLayout(nav)

        speed = QHBoxLayout()
        speed.addStretch(1)
        speed.addWidget(QLabel("Vitesse défilement (ms) :"))
        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(10, 5000)
        self.delay_spin.setValue(25)
        speed.addWidget(self.delay_spin)
        speed.addStretch(1)
        root.addLayout(speed)

        self._load_image_at(0)

    def _contrast(self) -> float:
        return self.contrast_slider.value() / 100.0

    def _brightness(self) -> float:
        return self.brightness_slider.value() / 100.0

    def _on_stretch_changed(self, *_args) -> None:
        self.contrast_value.setText(f"{self._contrast():.2f}")
        self.brightness_value.setText(f"{self._brightness():+.2f}")
        self.image_view.set_stretch(
            contrast=self._contrast(), brightness=self._brightness()
        )

    def _reset_contrast(self) -> None:
        self.contrast_slider.setValue(100)

    def _reset_brightness(self) -> None:
        self.brightness_slider.setValue(0)

    def _clear_overlay_graphics(self) -> None:
        vb = self.image_view.view.getView()
        for item in self._overlay_graphics:
            try:
                vb.removeItem(item)
            except Exception:
                pass
        self._overlay_graphics = []

    def _draw_overlays(self) -> None:
        self._clear_overlay_graphics()
        vb = self.image_view.view.getView()
        offsets = [(6, 8), (-8, 8), (8, -12), (-10, -12)]
        for idx, obj in enumerate(self._vizier_overlays):
            color = "#5BC0DE" if getattr(obj, "category", "") == "solar_system" else "#E0A03A"
            from PySide6.QtWidgets import QGraphicsEllipseItem

            w = 2.0 * float(obj.semi_major_px)
            h = 2.0 * float(obj.semi_minor_px)
            x = float(obj.x_pix)
            y = float(obj.y_pix)
            ell = QGraphicsEllipseItem(x - w / 2, y - h / 2, w, h)
            pen = QPen(QColor(color))
            pen.setWidth(2)
            ell.setPen(pen)
            ell.setBrush(Qt.BrushStyle.NoBrush)
            ell.setZValue(30)
            ell.setRotation(float(getattr(obj, "theta_mpl_deg", 0.0) or 0.0))
            vb.addItem(ell)
            self._overlay_graphics.append(ell)
            ox, oy = offsets[idx % len(offsets)]
            ti = pg.TextItem(str(obj.label), color=color, anchor=(0, 1))
            ti.setPos(x + ox, y + oy)
            ti.setZValue(31)
            vb.addItem(ti)
            self._overlay_graphics.append(ti)

    def _load_image_at(self, index: int) -> None:
        if not self.image_files:
            return
        index = max(0, min(index, len(self.image_files) - 1))
        self.current_index = index
        path = self.image_files[index]
        self.current_fits_path = path
        self.current_header = None
        self.current_wcs = None
        self.current_shape = None
        self.current_data = None
        self._vizier_overlays = []
        self._clear_overlay_graphics()
        if self._on_current_path is not None:
            try:
                self._on_current_path(path)
            except Exception:
                pass

        if fits is None:
            self.info_label.setText("astropy.io.fits indisponible")
            return

        try:
            with fits.open(path) as hdul:
                hdu = hdul[0]
                hdr = hdu.header.copy()
                data = hdu.data
                self.current_header = hdr
                if data is None:
                    raise ValueError("données absentes")
                d = np.asarray(data, dtype=float)
                if d.ndim > 2:
                    d = np.squeeze(d)
                if d.ndim > 2:
                    d = d[0]
                if d.ndim != 2:
                    raise ValueError(f"ndim={d.ndim}")
                self.current_data = d
                self.current_shape = d.shape
                if wcs_from_image_hdu is not None:
                    self.current_wcs = wcs_from_image_hdu(hdr)
            self.image_view.set_image(
                self.current_data,
                contrast=self._contrast(),
                brightness=self._brightness(),
                auto_range=True,
            )
            self.info_label.setText(
                f"{index + 1}/{len(self.image_files)} — {path.name}  "
                f"({self.current_data.shape[1]}×{self.current_data.shape[0]})"
            )
        except Exception as exc:
            self.image_view.clear()
            self.info_label.setText(f"Erreur lecture {path.name} : {exc}")
            return
        self._schedule_vizier_fetch()

    def _schedule_vizier_fetch(self) -> None:
        if self.current_wcs is None or self.current_shape is None:
            self.vizier_status.setText(
                "Pas de WCS — calibrez / résolvez l'image pour charger VizieR."
            )
            return
        if query_fov_overlays is None:
            self.vizier_status.setText("core.vizier_fov_query indisponible.")
            return
        if not (
            CDSCLIENT_AVAILABLE
            or ASTROQUERY_VIZIER
            or EOD_AVAILABLE
            or IMCCE_SKYBOT_AVAILABLE
        ):
            self.vizier_status.setText(
                "Installez cdsclient et/ou astroquery (EOD, Vizier, IMCCE)."
            )
            return
        exo = self.cb_exo.isChecked()
        gal = self.cb_gal.isChecked()
        var = self.cb_var.isChecked()
        ss = self.cb_ss.isChecked()
        if not (exo or gal or var or ss):
            self.vizier_status.setText("Cochez au moins un type d'objet.")
            self._vizier_overlays = []
            self._draw_overlays()
            return

        self._vizier_fetch_gen += 1
        gen = self._vizier_fetch_gen
        self.vizier_status.setText("Interrogation catalogues…")
        wcs_ref = self.current_wcs
        shape_ref = self.current_shape
        hdr_ref = self.current_header
        obs_time = (
            observation_time_from_header(hdr_ref)
            if observation_time_from_header and hdr_ref is not None
            else None
        )

        def task():
            return query_fov_overlays(
                wcs_ref,
                shape_ref,
                include_exoplanets=exo,
                include_galaxies=gal,
                include_variables=var,
                include_solar_system=ss,
                observation_time=obs_time,
            )

        def done(overlays):
            self._worker_pair = None
            if gen != self._vizier_fetch_gen:
                return
            self._vizier_overlays = overlays or []
            self.vizier_status.setText(
                f"{len(self._vizier_overlays)} objet(s). "
                f"EOD={EOD_AVAILABLE} cdsclient={CDSCLIENT_AVAILABLE} "
                f"IMCCE={IMCCE_SKYBOT_AVAILABLE}"
            )
            self._draw_overlays()

        def err(msg: str):
            self._worker_pair = None
            if gen != self._vizier_fetch_gen:
                return
            self.vizier_status.setText(f"Erreur : {msg}")
            self._vizier_overlays = []
            self._draw_overlays()

        self._worker_pair = run_in_thread(
            task, on_finished=done, on_error=err, parent=self
        )

    def _on_scene_click(self, event_tuple) -> None:
        if overlay_contains_pixel is None or not self._vizier_overlays:
            return
        ev = event_tuple[0] if isinstance(event_tuple, tuple) else event_tuple
        if not hasattr(ev, "scenePos"):
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        pos = self.image_view.view.getView().mapSceneToView(ev.scenePos())
        x, y = float(pos.x()), float(pos.y())
        for obj in reversed(self._vizier_overlays):
            if overlay_contains_pixel(obj, x, y):
                self._show_overlay_detail(obj)
                break

    def _show_overlay_detail(self, obj) -> None:
        cat_fr = {
            "exoplanet": "Exoplanète",
            "galaxy": "Galaxie",
            "variable": "Étoile variable",
            "solar_system": "Objet du système solaire (SkyBoT)",
        }.get(getattr(obj, "category", ""), getattr(obj, "category", ""))
        dlg = QDialog(self)
        dlg.setWindowTitle(f"{cat_fr} — {obj.label}")
        dlg.resize(560, 440)
        lay = QVBoxLayout(dlg)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        lines = [f"Catégorie : {cat_fr}", f"Libellé : {obj.label}", ""]
        for k, v in sorted(getattr(obj, "details", {}).items()):
            lines.append(f"{k}: {v}")
        text.setPlainText("\n".join(lines))
        lay.addWidget(text)
        btn = QPushButton("Fermer")
        btn.clicked.connect(dlg.accept)
        lay.addWidget(btn)
        dlg.exec()

    def _first(self) -> None:
        self._load_image_at(0)

    def _last(self) -> None:
        self._load_image_at(len(self.image_files) - 1)

    def _previous(self) -> None:
        self._load_image_at(self.current_index - 1)

    def _next(self) -> None:
        self._load_image_at(self.current_index + 1)

    def _auto_next(self) -> None:
        if self.current_index >= len(self.image_files) - 1:
            self._load_image_at(0)
        else:
            self._next()

    def _toggle_auto_play(self) -> None:
        if self._auto_play:
            self._auto_play = False
            self._play_timer.stop()
            self.play_btn.setText("Défilement auto")
        else:
            self._auto_play = True
            self._play_timer.start(max(10, int(self.delay_spin.value())))
            self.play_btn.setText("Pause défilement")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._play_timer.stop()
        super().closeEvent(event)
