# -*- coding: utf-8 -*-
"""Dialogue ouvertures photométriques Qt (phase 5b2) — remplace le Tk de launch_photometry_aperture."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.image_view import NpoapImageView
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

try:
    from astropy.io import fits
    from astropy.wcs import WCS
except ImportError:  # pragma: no cover
    fits = None  # type: ignore[assignment]
    WCS = None  # type: ignore[misc, assignment]


class ApertureEditorDialog(QDialog):
    """Édite Act / Ap / In / Out pour T1 + comps, avec aperçu cercles sur FITS."""

    def __init__(
        self,
        fits_path: str | Path,
        selections: list[dict[str, Any]],
        *,
        parent: QWidget | None = None,
        on_finish: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.fits_path = Path(fits_path)
        self.on_finish = on_finish
        self._overlay_items: list[Any] = []
        self._rows: list[dict[str, Any]] = []
        self.setWindowTitle(f"Ouvertures photométriques — {self.fits_path.name}")
        self.resize(1100, 700)
        self._load_image()
        self._init_rows(selections)
        self._build_ui()
        self._redraw_overlays()

    def _load_image(self) -> None:
        self.data = None
        self.wcs = None
        if fits is None:
            return
        try:
            with fits.open(self.fits_path) as hdul:
                data = np.asarray(hdul[0].data, dtype=float)
                if data.ndim > 2:
                    data = np.squeeze(data)
                if data.ndim > 2:
                    data = data[0]
                self.data = data
                try:
                    self.wcs = WCS(hdul[0].header) if WCS is not None else None
                except Exception:
                    self.wcs = None
        except Exception as exc:
            logger.exception("Lecture FITS ouvertures")
            QMessageBox.critical(self, "Ouvertures", f"Lecture FITS : {exc}")

    def _init_rows(self, selections: list[dict[str, Any]]) -> None:
        self._rows = []
        for i, sel in enumerate(selections or []):
            label = str(sel.get("label") or ("T1" if i == 0 else f"C{i}"))
            coord = sel.get("coord")
            self._rows.append(
                {
                    "active": True,
                    "label": label,
                    "coord": coord,
                    "r_ap": float(sel.get("r_ap", 8.0) or 8.0),
                    "r_in": float(sel.get("r_in", 12.0) or 12.0),
                    "r_out": float(sel.get("r_out", 18.0) or 18.0),
                    "fwhm": sel.get("fwhm"),
                }
            )

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        note = QLabel(
            "Dialogue Qt (pas de Tk). Activez / réglez Ap–In–Out puis Valider. "
            "Les cercles suivent le WCS si disponible."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        left.addWidget(note)

        self.table = QTableWidget(len(self._rows), 5)
        self.table.setHorizontalHeaderLabels(["Act", "Nom", "Ap", "In", "Out"])
        for r, row in enumerate(self._rows):
            chk = QTableWidgetItem("")
            chk.setFlags(
                Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
            )
            chk.setCheckState(
                Qt.CheckState.Checked if row["active"] else Qt.CheckState.Unchecked
            )
            self.table.setItem(r, 0, chk)
            self.table.setItem(r, 1, QTableWidgetItem(row["label"]))
            for c, key in enumerate(("r_ap", "r_in", "r_out"), start=2):
                spin = QDoubleSpinBox()
                spin.setRange(0.5, 200.0)
                spin.setDecimals(2)
                spin.setValue(float(row[key]))
                spin.valueChanged.connect(self._on_spin_changed)
                self.table.setCellWidget(r, c, spin)
        self.table.itemChanged.connect(lambda *_: self._redraw_overlays())
        left.addWidget(self.table, stretch=1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        left.addWidget(buttons)
        root.addLayout(left, stretch=0)

        right = QVBoxLayout()
        self.image_view = NpoapImageView(self)
        if self.data is not None:
            self.image_view.set_image(self.data, auto_range=True)
        right.addWidget(self.image_view, stretch=1)
        root.addLayout(right, stretch=1)

    def _read_table_into_rows(self) -> None:
        for r, row in enumerate(self._rows):
            item = self.table.item(r, 0)
            if item is not None:
                row["active"] = item.checkState() == Qt.CheckState.Checked
            for c, key in enumerate(("r_ap", "r_in", "r_out"), start=2):
                w = self.table.cellWidget(r, c)
                if isinstance(w, QDoubleSpinBox):
                    row[key] = float(w.value())

    def _on_spin_changed(self, *_a) -> None:
        self._read_table_into_rows()
        self._redraw_overlays()

    def _sky_to_xy(self, coord) -> Optional[tuple[float, float]]:
        if coord is None or self.wcs is None:
            return None
        try:
            x, y = self.wcs.world_to_pixel(coord)
            return float(x), float(y)
        except Exception:
            return None

    def _clear_overlays(self) -> None:
        vb = self.image_view.view.getView()
        for item in self._overlay_items:
            try:
                vb.removeItem(item)
            except Exception:
                pass
        self._overlay_items = []

    def _add_circle(self, x: float, y: float, r: float, color: str) -> None:
        from PySide6.QtWidgets import QGraphicsEllipseItem

        ell = QGraphicsEllipseItem(x - r, y - r, 2 * r, 2 * r)
        pen = QPen(QColor(color))
        pen.setWidth(2)
        ell.setPen(pen)
        ell.setBrush(Qt.BrushStyle.NoBrush)
        ell.setZValue(25)
        self.image_view.view.getView().addItem(ell)
        self._overlay_items.append(ell)

    def _redraw_overlays(self) -> None:
        self._clear_overlays()
        self._read_table_into_rows()
        for i, row in enumerate(self._rows):
            if not row.get("active"):
                continue
            xy = self._sky_to_xy(row.get("coord"))
            if xy is None:
                continue
            x, y = xy
            color = "#ff6666" if i == 0 else "#66aaff"
            self._add_circle(x, y, float(row["r_ap"]), color)
            self._add_circle(x, y, float(row["r_in"]), "#aaaa66")
            self._add_circle(x, y, float(row["r_out"]), "#888888")

    def result_selections(self) -> list[dict[str, Any]]:
        self._read_table_into_rows()
        out = []
        for row in self._rows:
            if not row.get("active"):
                continue
            entry = {
                "label": row["label"],
                "coord": row["coord"],
                "r_ap": float(row["r_ap"]),
                "r_in": float(row["r_in"]),
                "r_out": float(row["r_out"]),
            }
            if row.get("fwhm") is not None:
                entry["fwhm"] = row["fwhm"]
            out.append(entry)
        return out

    def _accept(self) -> None:
        sels = self.result_selections()
        if not sels:
            QMessageBox.warning(self, "Ouvertures", "Au moins une cible active est requise.")
            return
        if self.on_finish is not None:
            try:
                self.on_finish(sels)
            except Exception as exc:
                QMessageBox.critical(self, "Ouvertures", str(exc))
                return
        self.accept()
