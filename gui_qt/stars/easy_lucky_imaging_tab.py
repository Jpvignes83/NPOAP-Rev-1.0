# -*- coding: utf-8 -*-
"""Easy Lucky Imaging Qt — BestOf, stack ELI, mesure interactive, binaires Laurent/NINA."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGraphicsEllipseItem,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import (
    get_existing_directory,
    get_open_file_name,
    get_save_file_name,
)
from gui_qt.helpers.image_view import NpoapImageView
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

try:
    from core.binary_star_reduction import BinaryStarReduction

    REDUCER_AVAILABLE = True
except Exception as e:
    BinaryStarReduction = None  # type: ignore[misc, assignment]
    REDUCER_AVAILABLE = False
    logger.warning("BinaryStarReduction indisponible : %s", e)

try:
    from core.linear_separation_calculator import LinearSeparationCalculator

    LAURENT_AVAILABLE = True
except Exception as e:
    LinearSeparationCalculator = None  # type: ignore[misc, assignment]
    LAURENT_AVAILABLE = False
    logger.warning("LinearSeparationCalculator indisponible : %s", e)

try:
    from core.photometry_pipeline import refine_centroid as _pipeline_refine_centroid
except Exception:
    _pipeline_refine_centroid = None  # type: ignore[assignment]

try:
    from astropy.io import fits
except Exception:
    fits = None  # type: ignore[assignment]

try:
    import pandas as pd
except Exception:
    pd = None  # type: ignore[assignment]


def _refine_centroid_simple(
    data: np.ndarray,
    x: float,
    y: float,
    *,
    box_size: int = 25,
    exclude_positions: list[tuple[float, float]] | None = None,
) -> tuple[float, float]:
    """Raffine un centroïde ; repli sur le clic si indisponible."""
    if _pipeline_refine_centroid is not None:
        try:
            rx, ry = _pipeline_refine_centroid(data, x, y, box_size=box_size)
            if np.isfinite(rx) and np.isfinite(ry):
                if exclude_positions:
                    for ex, ey in exclude_positions:
                        if np.hypot(rx - ex, ry - ey) < 2.0:
                            # Trop proche de l'étoile déjà choisie : garder le clic brut.
                            return float(x), float(y)
                return float(rx), float(ry)
        except Exception:
            pass
    return float(x), float(y)


class MeasureStarsDialog(QDialog):
    """Sélection interactive étoile 1 puis étoile 2 sur un FITS (NpoapImageView)."""

    def __init__(
        self,
        fits_path: Path,
        parent: QWidget | None = None,
        *,
        initial_scale: float = 1.0,
    ) -> None:
        super().__init__(parent)
        self.fits_path = Path(fits_path)
        self.setWindowTitle(f"Mesure de séparation — {self.fits_path.name}")
        self.resize(1000, 780)
        self.data: np.ndarray | None = None
        self.pixel_scale = float(initial_scale)
        self.star1: tuple[float, float] | None = None
        self.star2: tuple[float, float] | None = None
        self._overlay_items: list[Any] = []
        self._click_step = 1
        self._load_fits()
        self._build_ui()
        if self.data is not None:
            self.image_view.set_image(self.data, auto_range=True)
            self._proxy = pg.SignalProxy(
                self.image_view.view.getView().scene().sigMouseClicked,
                rateLimit=40,
                slot=self._on_click,
            )

    def _load_fits(self) -> None:
        if fits is None:
            QMessageBox.critical(self, "Mesure", "astropy.io.fits indisponible.")
            return
        try:
            with fits.open(self.fits_path) as hdul:
                hdu = hdul[0]
                for h in hdul:
                    if getattr(h, "data", None) is not None and getattr(h.data, "ndim", 0) >= 2:
                        hdu = h
                        break
                data = np.asarray(hdu.data, dtype=float)
                if data.ndim > 2:
                    data = np.squeeze(data)
                if data.ndim > 2:
                    data = data[0]
                self.data = data
                try:
                    from astropy.wcs import WCS
                    from astropy.wcs.utils import proj_plane_pixel_scales

                    wcs = WCS(hdu.header)
                    if wcs.has_celestial:
                        scales = proj_plane_pixel_scales(wcs)
                        self.pixel_scale = float(np.mean(scales) * 3600.0)
                except Exception:
                    pass
        except Exception as exc:
            logger.exception("Lecture FITS mesure")
            QMessageBox.critical(self, "Mesure", f"Lecture FITS : {exc}")
            self.data = None

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        self.instruction = QLabel("1️⃣ Cliquez sur l'étoile 1 (primaire)")
        self.instruction.setStyleSheet("font-weight: bold;")
        root.addWidget(self.instruction)
        hint = QLabel(
            f"Image : {self.fits_path.name} — contraste / luminosité ci-dessous. "
            "Clic gauche : sélection successive des deux étoiles."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(muted_label_qss())
        root.addWidget(hint)

        stretch = QHBoxLayout()
        stretch.addWidget(QLabel("Contraste"))
        self.contrast_slider = QSlider(Qt.Orientation.Horizontal)
        self.contrast_slider.setRange(25, 400)
        self.contrast_slider.setValue(100)
        self.contrast_slider.valueChanged.connect(self._on_stretch)
        stretch.addWidget(self.contrast_slider, 1)
        stretch.addWidget(QLabel("Luminosité"))
        self.brightness_slider = QSlider(Qt.Orientation.Horizontal)
        self.brightness_slider.setRange(-100, 100)
        self.brightness_slider.setValue(0)
        self.brightness_slider.valueChanged.connect(self._on_stretch)
        stretch.addWidget(self.brightness_slider, 1)
        btn_reset = QPushButton("Défaut")
        btn_reset.clicked.connect(self._reset_stretch)
        stretch.addWidget(btn_reset)
        root.addLayout(stretch)

        self.image_view = NpoapImageView(self)
        root.addWidget(self.image_view, 1)

        info = QHBoxLayout()
        self.pos_label = QLabel("Étoile 1 : —    Étoile 2 : —")
        self.pos_label.setStyleSheet(muted_label_qss())
        info.addWidget(self.pos_label, 1)
        btn_reset_sel = QPushButton("Réinitialiser sélection")
        btn_reset_sel.clicked.connect(self._reset_selection)
        info.addWidget(btn_reset_sel)
        root.addLayout(info)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _on_stretch(self, *_a) -> None:
        self.image_view.set_stretch(
            contrast=self.contrast_slider.value() / 100.0,
            brightness=self.brightness_slider.value() / 100.0,
        )

    def _reset_stretch(self) -> None:
        self.contrast_slider.setValue(100)
        self.brightness_slider.setValue(0)

    def _clear_overlays(self) -> None:
        vb = self.image_view.view.getView()
        for item in self._overlay_items:
            try:
                vb.removeItem(item)
            except Exception:
                pass
        self._overlay_items = []

    def _add_marker(self, x: float, y: float, color: str, label: str) -> None:
        vb = self.image_view.view.getView()
        r = 8.0
        ell = QGraphicsEllipseItem(x - r, y - r, 2 * r, 2 * r)
        pen = QPen(QColor(color))
        pen.setWidth(2)
        ell.setPen(pen)
        ell.setBrush(Qt.BrushStyle.NoBrush)
        ell.setZValue(40)
        vb.addItem(ell)
        self._overlay_items.append(ell)
        ti = pg.TextItem(label, color=color, anchor=(0, 1))
        ti.setPos(x + 10, y + 10)
        ti.setZValue(41)
        vb.addItem(ti)
        self._overlay_items.append(ti)

    def _update_pos_label(self) -> None:
        s1 = f"({self.star1[0]:.2f}, {self.star1[1]:.2f})" if self.star1 else "—"
        s2 = f"({self.star2[0]:.2f}, {self.star2[1]:.2f})" if self.star2 else "—"
        self.pos_label.setText(f"Étoile 1 : {s1}    Étoile 2 : {s2}")

    def _reset_selection(self) -> None:
        self.star1 = None
        self.star2 = None
        self._click_step = 1
        self._clear_overlays()
        self.instruction.setText("1️⃣ Cliquez sur l'étoile 1 (primaire)")
        self._update_pos_label()

    def _on_click(self, event_tuple) -> None:
        if self.data is None:
            return
        ev = event_tuple[0] if isinstance(event_tuple, tuple) else event_tuple
        if not hasattr(ev, "scenePos"):
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        pos = self.image_view.view.getView().mapSceneToView(ev.scenePos())
        x_raw, y_raw = float(pos.x()), float(pos.y())
        if not np.isfinite(x_raw) or not np.isfinite(y_raw):
            return
        exclude = [self.star1] if self.star1 is not None else None
        rx, ry = _refine_centroid_simple(
            self.data, x_raw, y_raw, exclude_positions=exclude
        )
        if self._click_step == 1:
            self.star1 = (rx, ry)
            self.star2 = None
            self._click_step = 2
            self.instruction.setText("2️⃣ Cliquez sur l'étoile 2 (secondaire)")
        else:
            self.star2 = (rx, ry)
            self._click_step = 1
            self.instruction.setText("✅ Deux étoiles sélectionnées — Valider ou recliquer (étoile 1)")
        self._clear_overlays()
        if self.star1:
            self._add_marker(self.star1[0], self.star1[1], "#E0A03A", "1")
        if self.star2:
            self._add_marker(self.star2[0], self.star2[1], "#5BC0DE", "2")
        self._update_pos_label()

    def _accept(self) -> None:
        if self.star1 is None or self.star2 is None:
            QMessageBox.warning(
                self,
                "Mesure",
                "Sélectionnez les deux étoiles (clic 1 puis clic 2) avant de valider.",
            )
            return
        self.accept()

    def result_positions(self) -> tuple[tuple[float, float], tuple[float, float], float]:
        assert self.star1 is not None and self.star2 is not None
        return self.star1, self.star2, float(self.pixel_scale)


class EasyLuckyImagingTab(QWidget):
    """Sous-onglets Lucky Imaging | Mesure | Binaires Laurent."""

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        self.reducer = BinaryStarReduction() if REDUCER_AVAILABLE and BinaryStarReduction else None
        self.work_list: list[tuple[Path, dict]] = []
        self.work_list_file: Optional[str] = None
        self._worker_refs: list = []
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "9-easy-lucky-imaging", self)

        if not REDUCER_AVAILABLE:
            warn = QLabel("core.binary_star_reduction indisponible.")
            warn.setStyleSheet("color: #C45C5C;")
            root.addWidget(warn)

        self.subtabs = QTabWidget()
        root.addWidget(self.subtabs, 1)
        self.subtabs.addTab(self._build_lucky_tab(), "Lucky Imaging")
        self.subtabs.addTab(self._build_measure_tab(), "Mesure")
        self.subtabs.addTab(self._build_laurent_tab(), "Binaires Laurent")

    def _build_lucky_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        g = QGroupBox("1. Analyse BestOf")
        f = QFormLayout(g)
        row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        row.addWidget(self.folder_edit, 1)
        b = QPushButton("Dossier…")
        b.clicked.connect(self._browse_folder)
        row.addWidget(b)
        rw = QWidget()
        rw.setLayout(row)
        f.addRow("Images FITS :", rw)

        self.percent = QDoubleSpinBox()
        self.percent.setRange(1.0, 100.0)
        self.percent.setValue(10.0)
        self.percent.setSuffix(" %")
        f.addRow("Top % images :", self.percent)

        b_an = QPushButton("Analyser (bestof_sort)")
        b_an.clicked.connect(self._run_analysis)
        f.addRow(b_an)
        layout.addWidget(g)

        wl = QGroupBox("2. Liste de travail")
        wlf = QHBoxLayout(wl)
        self.work_info = QLabel("Aucune liste.")
        self.work_info.setStyleSheet(muted_label_qss())
        wlf.addWidget(self.work_info, 1)
        for text, slot in (
            ("Sauver JSON", self._save_work_list),
            ("Charger JSON", self._load_work_list),
            ("Afficher", self._view_work_list),
        ):
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            wlf.addWidget(btn)
        layout.addWidget(wl)

        stack_g = QGroupBox("3. Stacking ELI")
        sf = QFormLayout(stack_g)
        self.ref_x = QDoubleSpinBox()
        self.ref_x.setRange(0, 1e5)
        self.ref_x.setValue(0)
        self.ref_y = QDoubleSpinBox()
        self.ref_y.setRange(0, 1e5)
        self.ref_y.setValue(0)
        self.stack_method = QLineEdit("median")
        sf.addRow("Réf. x (px) :", self.ref_x)
        sf.addRow("Réf. y (px) :", self.ref_y)
        sf.addRow("Méthode (median/mean/sigma_clip) :", self.stack_method)
        b_stack = QPushButton("Empiler (eli_lucky_imaging)")
        b_stack.clicked.connect(self._run_stacking)
        if self.reducer is None or not hasattr(self.reducer, "eli_lucky_imaging"):
            b_stack.setEnabled(False)
            sf.addRow(QLabel("Stacking indisponible (méthode absente)."))
        sf.addRow(b_stack)
        layout.addWidget(stack_g)

        self.lucky_result = QPlainTextEdit()
        self.lucky_result.setReadOnly(True)
        layout.addWidget(self.lucky_result, 1)
        return w

    def _build_measure_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        g = QGroupBox("Mesure de séparation")
        f = QFormLayout(g)
        row = QHBoxLayout()
        self.measure_image = QLineEdit()
        row.addWidget(self.measure_image, 1)
        b = QPushButton("Parcourir")
        b.clicked.connect(self._browse_measure_image)
        row.addWidget(b)
        rw = QWidget()
        rw.setLayout(row)
        f.addRow("Image :", rw)

        viz_row = QHBoxLayout()
        b_viz = QPushButton("Visualiser l'image et sélectionner les étoiles")
        b_viz.clicked.connect(self._open_measure_dialog)
        viz_row.addWidget(b_viz)
        viz_hint = QLabel("(clic étoile 1 puis étoile 2, contraste réglable)")
        viz_hint.setStyleSheet(muted_label_qss())
        viz_row.addWidget(viz_hint, 1)
        vw = QWidget()
        vw.setLayout(viz_row)
        f.addRow(vw)

        self.x1 = QDoubleSpinBox()
        self.x1.setRange(0, 1e5)
        self.x1.setDecimals(3)
        self.y1 = QDoubleSpinBox()
        self.y1.setRange(0, 1e5)
        self.y1.setDecimals(3)
        self.x2 = QDoubleSpinBox()
        self.x2.setRange(0, 1e5)
        self.x2.setDecimals(3)
        self.y2 = QDoubleSpinBox()
        self.y2.setRange(0, 1e5)
        self.y2.setDecimals(3)
        self.pixscale = QDoubleSpinBox()
        self.pixscale.setRange(0.001, 100.0)
        self.pixscale.setDecimals(4)
        self.pixscale.setValue(1.0)
        f.addRow("Étoile 1 x :", self.x1)
        f.addRow("Étoile 1 y :", self.y1)
        f.addRow("Étoile 2 x :", self.x2)
        f.addRow("Étoile 2 y :", self.y2)
        f.addRow("Échelle (\"/px) :", self.pixscale)
        b_m = QPushButton("Mesurer")
        b_m.clicked.connect(self._run_measure)
        f.addRow(b_m)
        layout.addWidget(g)

        self.measure_result = QPlainTextEdit()
        self.measure_result.setReadOnly(True)
        layout.addWidget(self.measure_result, 1)
        return w

    def _build_laurent_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        g = QGroupBox("Binaires Laurent — séparation linéaire (Gaia DR3)")
        f = QFormLayout(g)

        row = QHBoxLayout()
        self.gaia_file_edit = QLineEdit()
        row.addWidget(self.gaia_file_edit, 1)
        b = QPushButton("Parcourir")
        b.clicked.connect(self._browse_gaia_file)
        row.addWidget(b)
        rw = QWidget()
        rw.setLayout(row)
        f.addRow("Gaia DR3 (CSV/CSV.GZ) :", rw)

        self.max_ang_sep = QDoubleSpinBox()
        self.max_ang_sep.setRange(0.01, 3600.0)
        self.max_ang_sep.setDecimals(2)
        self.max_ang_sep.setValue(60.0)
        self.max_ang_sep.setSuffix(' "')
        f.addRow("Sép. angulaire max :", self.max_ang_sep)

        self.threshold_pc = QDoubleSpinBox()
        self.threshold_pc.setRange(0.01, 1e4)
        self.threshold_pc.setDecimals(2)
        self.threshold_pc.setValue(10.0)
        self.threshold_pc.setSuffix(" pc")
        f.addRow("Seuil SL :", self.threshold_pc)

        row_out = QHBoxLayout()
        self.binaries_out_edit = QLineEdit()
        row_out.addWidget(self.binaries_out_edit, 1)
        b_out = QPushButton("Dossier…")
        b_out.clicked.connect(self._browse_binaries_output)
        row_out.addWidget(b_out)
        ow = QWidget()
        ow.setLayout(row_out)
        f.addRow("Répertoire de sortie :", ow)

        b_an = QPushButton("Analyser couples (séparation linéaire)")
        b_an.clicked.connect(self._start_laurent_analysis)
        if not LAURENT_AVAILABLE:
            b_an.setEnabled(False)
            f.addRow(QLabel("core.linear_separation_calculator indisponible."))
        f.addRow(b_an)
        layout.addWidget(g)

        nina = QGroupBox("Export vers NINA")
        nf = QFormLayout(nina)
        row_c = QHBoxLayout()
        self.nina_csv_edit = QLineEdit()
        row_c.addWidget(self.nina_csv_edit, 1)
        b_c = QPushButton("Parcourir")
        b_c.clicked.connect(self._browse_nina_csv)
        row_c.addWidget(b_c)
        cw = QWidget()
        cw.setLayout(row_c)
        nf.addRow("Fichier CSV à convertir :", cw)

        row_n = QHBoxLayout()
        self.nina_out_edit = QLineEdit()
        row_n.addWidget(self.nina_out_edit, 1)
        b_n = QPushButton("Dossier…")
        b_n.clicked.connect(self._browse_nina_output)
        row_n.addWidget(b_n)
        nw = QWidget()
        nw.setLayout(row_n)
        nf.addRow("Répertoire JSON NINA :", nw)

        b_conv = QPushButton("Convertir en JSON NINA")
        b_conv.clicked.connect(self._start_nina_conversion)
        nf.addRow(b_conv)
        layout.addWidget(nina)

        self.laurent_result = QPlainTextEdit()
        self.laurent_result.setReadOnly(True)
        layout.addWidget(self.laurent_result, 1)
        return w

    # ------------------------------------------------------------------
    # Browse helpers
    # ------------------------------------------------------------------
    def _browse_folder(self) -> None:
        path = get_existing_directory(self, "Dossier images", str(self.base_dir))
        if path:
            self.folder_edit.setText(path)

    def _browse_measure_image(self) -> None:
        path = get_open_file_name(
            self,
            "Image FITS",
            directory=str(self.base_dir),
            filter="FITS (*.fits *.fit *.fts);;Tous (*.*)",
        )
        if path:
            self.measure_image.setText(path)

    def _browse_gaia_file(self) -> None:
        path = get_open_file_name(
            self,
            "Catalogue Gaia DR3",
            directory=str(self.base_dir),
            filter="CSV (*.csv *.csv.gz);;Tous (*.*)",
        )
        if path:
            self.gaia_file_edit.setText(path)

    def _browse_binaries_output(self) -> None:
        path = get_existing_directory(self, "Répertoire sortie binaires", str(self.base_dir))
        if path:
            self.binaries_out_edit.setText(path)

    def _browse_nina_csv(self) -> None:
        path = get_open_file_name(
            self,
            "CSV binaires Laurent",
            directory=str(self.base_dir),
            filter="CSV (*.csv);;Tous (*.*)",
        )
        if path:
            self.nina_csv_edit.setText(path)

    def _browse_nina_output(self) -> None:
        path = get_existing_directory(self, "Répertoire JSON NINA", str(self.base_dir))
        if path:
            self.nina_out_edit.setText(path)

    def _list_fits(self, folder: Path) -> list[Path]:
        out: list[Path] = []
        seen: set[Path] = set()
        for pat in ("*.fits", "*.fit", "*.fts", "*.FITS", "*.FIT", "*.FTS"):
            for p in sorted(folder.glob(pat)):
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    out.append(p)
        return out

    # ------------------------------------------------------------------
    # Lucky Imaging
    # ------------------------------------------------------------------
    def _run_analysis(self) -> None:
        if self.reducer is None:
            QMessageBox.critical(self, "Erreur", "BinaryStarReduction indisponible.")
            return
        folder = Path(self.folder_edit.text().strip())
        if not folder.is_dir():
            QMessageBox.warning(self, "Dossier", "Choisissez un dossier valide.")
            return
        files = self._list_fits(folder)
        if not files:
            QMessageBox.warning(self, "Images", "Aucun FITS dans le dossier.")
            return
        top = float(self.percent.value()) / 100.0
        reducer = self.reducer
        self.lucky_result.setPlainText(f"Analyse de {len(files)} images…\n")

        def task():
            return reducer.bestof_sort(files, top_percent=top)

        def done(results):
            self.work_list = list(results or [])
            self.work_list_file = None
            self._update_work_info()
            lines = [
                f"Analyse terminée — {len(self.work_list)} images retenues "
                f"(top {self.percent.value():.1f} %).",
                "",
                "Top images :",
            ]
            for i, (path, metrics) in enumerate(self.work_list[:20], 1):
                lines.append(
                    f"{i:2d}. {Path(path).name}  "
                    f"FWHM={metrics.get('fwhm', '?')}  "
                    f"SNR={metrics.get('snr', metrics.get('score', '?'))}"
                )
            lines.append("")
            lines.append("Pour empiler : renseigner la position de référence puis « Empiler ».")
            self.lucky_result.setPlainText("\n".join(lines))

        def err(msg: str):
            self.lucky_result.setPlainText(f"Erreur : {msg}\n")
            QMessageBox.critical(self, "Analyse", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _update_work_info(self) -> None:
        if not self.work_list:
            self.work_info.setText("Aucune liste.")
            return
        src = Path(self.work_list_file).name if self.work_list_file else "mémoire"
        self.work_info.setText(f"{len(self.work_list)} image(s) — source : {src}")

    def _save_work_list(self) -> None:
        if not self.work_list:
            QMessageBox.warning(self, "Liste", "Aucune liste à sauvegarder.")
            return
        path = get_save_file_name(
            self,
            "Sauver liste de travail",
            directory=str(self.base_dir),
            filter="JSON (*.json)",
        )
        if not path:
            return
        payload = {
            "total_images": len(self.work_list),
            "images": [
                {"path": str(p), "metrics": m} for p, m in self.work_list
            ],
        }
        Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        self.work_list_file = path
        self._update_work_info()
        QMessageBox.information(self, "Succès", f"Liste sauvegardée:\n{path}")

    def _load_work_list(self) -> None:
        path = get_open_file_name(
            self,
            "Charger liste de travail",
            directory=str(self.base_dir),
            filter="JSON (*.json)",
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            items = data.get("images") or []
            self.work_list = []
            for it in items:
                p = Path(it["path"])
                metrics = it.get("metrics") or {}
                self.work_list.append((p, metrics))
            self.work_list_file = path
            self._update_work_info()
            self._view_work_list()
            QMessageBox.information(self, "Succès", f"{len(self.work_list)} images chargées.")
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", str(exc))

    def _view_work_list(self) -> None:
        if not self.work_list:
            self.lucky_result.setPlainText("Liste vide.")
            return
        lines = [f"Liste de travail ({len(self.work_list)} images)", ""]
        for i, (path, metrics) in enumerate(self.work_list[:30], 1):
            lines.append(f"{i:2d}. {Path(path).name}  {metrics}")
        self.lucky_result.setPlainText("\n".join(lines))

    def _run_stacking(self) -> None:
        if self.reducer is None or not hasattr(self.reducer, "eli_lucky_imaging"):
            QMessageBox.warning(self, "Stacking", "Méthode eli_lucky_imaging absente.")
            return
        if not self.work_list:
            QMessageBox.warning(self, "Stacking", "Créez ou chargez une liste de travail.")
            return
        out = get_save_file_name(
            self,
            "Image empilée",
            directory=str(Path(self.work_list[0][0]).parent),
            filter="FITS (*.fits)",
        )
        if not out:
            return
        files = [Path(p) for p, _ in self.work_list]
        ref = (float(self.ref_x.value()), float(self.ref_y.value()))
        method = self.stack_method.text().strip() or "median"
        top = float(self.percent.value()) / 100.0
        reducer = self.reducer
        self.lucky_result.appendPlainText("\nStacking en cours…")

        def task():
            ok = reducer.eli_lucky_imaging(
                files,
                Path(out),
                reference_pos=ref,
                top_percent=top,
                method=method,
            )
            return ok, out

        def done(res):
            ok, path = res if isinstance(res, tuple) else (False, out)
            if ok:
                self.lucky_result.appendPlainText(f"Stack OK → {path}")
                QMessageBox.information(self, "Stacking", f"Image empilée:\n{path}")
            else:
                QMessageBox.critical(self, "Stacking", "Échec du stacking.")

        def err(msg: str):
            QMessageBox.critical(self, "Stacking", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    # ------------------------------------------------------------------
    # Mesure interactive
    # ------------------------------------------------------------------
    def _open_measure_dialog(self) -> None:
        image = self.measure_image.text().strip()
        if not image or not Path(image).is_file():
            QMessageBox.warning(self, "Mesure", "Choisissez d'abord une image FITS valide.")
            return
        dlg = MeasureStarsDialog(
            Path(image),
            parent=self,
            initial_scale=float(self.pixscale.value()),
        )
        if dlg.data is None:
            dlg.deleteLater()
            return
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        (x1, y1), (x2, y2), scale = dlg.result_positions()
        self.x1.setValue(x1)
        self.y1.setValue(y1)
        self.x2.setValue(x2)
        self.y2.setValue(y2)
        if scale > 0:
            self.pixscale.setValue(scale)
        self.measure_result.setPlainText(
            f"Positions mises à jour depuis la sélection interactive.\n"
            f"Étoile 1 : ({x1:.3f}, {y1:.3f})\n"
            f"Étoile 2 : ({x2:.3f}, {y2:.3f})\n"
            f"Échelle : {self.pixscale.value():.4f} \"/px\n"
            f"Cliquez sur « Mesurer » pour lancer measure_binary_separation."
        )

    def _run_measure(self) -> None:
        if self.reducer is None or not hasattr(self.reducer, "measure_binary_separation"):
            QMessageBox.critical(self, "Mesure", "measure_binary_separation indisponible.")
            return
        image = self.measure_image.text().strip()
        if not image or not Path(image).is_file():
            QMessageBox.warning(self, "Mesure", "Choisissez une image valide.")
            return
        pos1 = (float(self.x1.value()), float(self.y1.value()))
        pos2 = (float(self.x2.value()), float(self.y2.value()))
        scale = float(self.pixscale.value())
        reducer = self.reducer
        self.measure_result.setPlainText("Mesure en cours…")

        def task():
            return reducer.measure_binary_separation(Path(image), pos1, pos2, scale)

        def done(result: Any):
            if not isinstance(result, dict):
                self.measure_result.setPlainText("Résultat inattendu.")
                return
            text = (
                "Résultats de la mesure:\n"
                f"{'=' * 50}\n\n"
                f"Étoile 1 : x={result.get('x1', '?')}  y={result.get('y1', '?')}\n"
                f"Étoile 2 : x={result.get('x2', '?')}  y={result.get('y2', '?')}\n\n"
                f"Séparation : {result.get('separation_pix', '?')} px\n"
                f"Séparation : {result.get('separation_arcsec', '?')} arcsec\n"
                f"Angle de position : {result.get('position_angle', '?')}°\n"
            )
            self.measure_result.setPlainText(text)

        def err(msg: str):
            self.measure_result.setPlainText(f"Erreur : {msg}")
            QMessageBox.critical(self, "Mesure", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    # ------------------------------------------------------------------
    # Binaires Laurent + NINA
    # ------------------------------------------------------------------
    def _start_laurent_analysis(self) -> None:
        if not LAURENT_AVAILABLE or LinearSeparationCalculator is None:
            QMessageBox.critical(
                self,
                "Erreur",
                "Module core.linear_separation_calculator introuvable.",
            )
            return
        if pd is None:
            QMessageBox.critical(self, "Erreur", "pandas est requis pour l'export CSV Laurent.")
            return
        gaia_file = self.gaia_file_edit.text().strip()
        if not gaia_file:
            QMessageBox.warning(self, "Gaia", "Sélectionnez un fichier CSV Gaia DR3.")
            return
        gaia_path = Path(gaia_file)
        if not gaia_path.is_file():
            QMessageBox.warning(self, "Gaia", f"Fichier non trouvé : {gaia_file}")
            return

        threshold_pc = float(self.threshold_pc.value())
        max_angular_sep = float(self.max_ang_sep.value())
        output_dir = self.binaries_out_edit.text().strip()
        if not output_dir:
            output_dir = str(self.base_dir / "binaries_laurent")
            self.binaries_out_edit.setText(output_dir)
        output_dir_path = Path(output_dir)
        self.laurent_result.setPlainText("Analyse Laurent en cours…\n")

        def task():
            output_dir_path.mkdir(parents=True, exist_ok=True)
            calculator = LinearSeparationCalculator()
            all_pairs, physical_pairs = calculator.analyze_gaia_csv_file(
                gaia_path,
                max_angular_separation_arcsec=max_angular_sep,
                threshold_pc=threshold_pc,
            )
            results_df = pd.DataFrame(all_pairs)
            physical_df = pd.DataFrame(physical_pairs) if physical_pairs else pd.DataFrame()
            all_path = output_dir_path / "laurent_all_pairs.csv"
            phys_path = output_dir_path / "laurent_physical_pairs.csv"
            results_df.to_csv(all_path, index=False)
            if not physical_df.empty:
                physical_df.to_csv(phys_path, index=False)
            return {
                "n_all": len(all_pairs or []),
                "n_phys": len(physical_pairs or []),
                "all_path": str(all_path),
                "phys_path": str(phys_path) if not physical_df.empty else None,
                "out_dir": str(output_dir_path),
                "threshold_pc": threshold_pc,
            }

        def done(res: dict):
            if not res or res.get("n_all", 0) == 0:
                self.laurent_result.setPlainText(
                    "Aucun couple trouvé.\n"
                    "Augmentez la séparation angulaire max ou vérifiez le CSV."
                )
                QMessageBox.warning(self, "Attention", "Aucun couple trouvé dans le fichier.")
                return
            lines = [
                "Analyse Laurent terminée.",
                "",
                f"{res['n_all']} couples trouvés.",
                f"{res['n_phys']} couples physiques (SL < {res['threshold_pc']} pc).",
                "",
                f"Tous les couples : {res['all_path']}",
            ]
            if res.get("phys_path"):
                lines.append(f"Couples physiques : {res['phys_path']}")
                self.nina_csv_edit.setText(res["phys_path"])
            else:
                self.nina_csv_edit.setText(res["all_path"])
            lines.append(f"Répertoire : {res['out_dir']}")
            self.laurent_result.setPlainText("\n".join(lines))
            QMessageBox.information(
                self,
                "Succès",
                f"Analyse terminée.\n\n"
                f"{res['n_all']} couples trouvés.\n"
                f"{res['n_phys']} couples physiques (SL < {res['threshold_pc']} pc).\n\n"
                f"Résultats dans :\n{res['out_dir']}",
            )

        def err(msg: str):
            self.laurent_result.setPlainText(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _start_nina_conversion(self) -> None:
        csv_file = self.nina_csv_edit.text().strip()
        if not csv_file:
            QMessageBox.warning(self, "NINA", "Sélectionnez un fichier CSV à convertir.")
            return
        csv_path = Path(csv_file)
        if not csv_path.is_file():
            QMessageBox.warning(self, "NINA", f"Fichier non trouvé : {csv_file}")
            return
        output_dir = self.nina_out_edit.text().strip()
        if not output_dir:
            output_dir = str(self.base_dir / "nina_json")
            self.nina_out_edit.setText(output_dir)
        output_dir_path = Path(output_dir)
        script_path = Path(__file__).resolve().parents[2] / "utils" / "convert_binaries_to_nina.py"
        if not script_path.is_file():
            QMessageBox.critical(self, "NINA", f"Script de conversion non trouvé :\n{script_path}")
            return

        self.laurent_result.appendPlainText("\nConversion NINA en cours…")

        def task():
            output_dir_path.mkdir(parents=True, exist_ok=True)
            cmd = [sys.executable, str(script_path), str(csv_path), str(output_dir_path)]
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            output_lines: list[str] = []
            assert process.stdout is not None
            for line in process.stdout:
                line = line.strip()
                if line:
                    output_lines.append(line)
                    logger.info("[NINA] %s", line)
            return_code = process.wait()
            json_files = list(output_dir_path.glob("*.json"))
            return {
                "code": return_code,
                "lines": output_lines,
                "count": len(json_files),
                "out_dir": str(output_dir_path),
            }

        def done(res: dict):
            if res.get("code", 1) == 0:
                msg = (
                    f"Conversion terminée — {res['count']} fichier(s) JSON\n"
                    f"dans : {res['out_dir']}"
                )
                self.laurent_result.appendPlainText(msg)
                QMessageBox.information(
                    self,
                    "Succès",
                    f"Conversion terminée avec succès !\n\n"
                    f"{res['count']} fichiers JSON créés\n\n"
                    f"Fichiers dans :\n{res['out_dir']}",
                )
            else:
                tail = "\n".join((res.get("lines") or [])[-10:])
                self.laurent_result.appendPlainText(
                    f"Erreur conversion (code {res.get('code')})\n{tail}"
                )
                QMessageBox.critical(
                    self,
                    "Erreur",
                    f"Erreur lors de la conversion (code {res.get('code')})",
                )

        def err(msg: str):
            self.laurent_result.appendPlainText(f"Erreur NINA : {msg}")
            QMessageBox.critical(self, "Erreur", f"Erreur lors de la conversion NINA : {msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))
