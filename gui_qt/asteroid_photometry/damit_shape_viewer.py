# -*- coding: utf-8 -*-
"""Viewer modèle de forme DAMIT / OBJ 3D (phase 5b2) — matplotlib Qt, pas de Tk."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_open_file_name
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

try:
    from core.asteroid_shape_model import load_shape
except ImportError:  # pragma: no cover
    load_shape = None  # type: ignore[assignment]

try:
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.figure import Figure
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
except ImportError:  # pragma: no cover
    FigureCanvasQTAgg = None  # type: ignore[misc, assignment]
    Figure = None  # type: ignore[misc, assignment]
    Poly3DCollection = None  # type: ignore[misc, assignment]


class DamitShapeViewerDialog(QDialog):
    """Charge shape.txt / .obj via ``core.asteroid_shape_model.load_shape`` et affiche le maillage."""

    def __init__(
        self,
        *,
        initial_dir: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.initial_dir = initial_dir or ""
        self._canvas = None
        self.setWindowTitle("Modèle de forme DAMIT 3D")
        self.resize(720, 620)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        note = QLabel(
            "Formats : shape.txt DAMIT / Kaasalainen, ou .obj. "
            "Visualisation via matplotlib mplot3d (accroche ``core.asteroid_shape_model``)."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        root.addWidget(note)

        self.status = QLabel("Aucun modèle chargé.")
        self.status.setWordWrap(True)
        self.status.setStyleSheet(muted_label_qss())
        root.addWidget(self.status)

        self._host = QVBoxLayout()
        root.addLayout(self._host, stretch=1)

        if FigureCanvasQTAgg is None or Poly3DCollection is None:
            miss = QLabel(
                "matplotlib 3D (mplot3d / backend_qtagg) indisponible dans cet environnement. "
                "Installez matplotlib avec support Qt, ou utilisez l'UI Tk pour ce viewer."
            )
            miss.setWordWrap(True)
            miss.setStyleSheet("color: #e08060;")
            self._host.addWidget(miss)

        row = QHBoxLayout()
        btn_load = QPushButton("Charger shape.txt / .obj…")
        btn_load.clicked.connect(self._load)
        row.addWidget(btn_load)
        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        row.addWidget(btn_close)
        root.addLayout(row)

    def _clear_canvas(self) -> None:
        if self._canvas is not None:
            self._host.removeWidget(self._canvas)
            self._canvas.deleteLater()
            self._canvas = None

    def _load(self) -> None:
        if load_shape is None:
            QMessageBox.critical(
                self,
                "DAMIT 3D",
                "core.asteroid_shape_model.load_shape indisponible.",
            )
            return
        if FigureCanvasQTAgg is None or Figure is None or Poly3DCollection is None:
            QMessageBox.warning(
                self,
                "DAMIT 3D",
                "matplotlib 3D / backend QtAgg manquant — impossible d'afficher le maillage.",
            )
            return
        path = get_open_file_name(
            self,
            "Modèle de forme 3D (DAMIT)",
            self.initial_dir,
            "Forme 3D (*.obj *.txt);;OBJ (*.obj);;DAMIT shape.txt (*.txt);;Tous (*.*)",
        )
        if not path:
            return
        try:
            vertices, faces = load_shape(path)
        except Exception as exc:
            logger.exception("Chargement modèle 3D")
            QMessageBox.critical(self, "DAMIT 3D", f"Impossible de charger :\n{exc}")
            return

        self._clear_canvas()
        fig = Figure(figsize=(7, 6))
        ax = fig.add_subplot(111, projection="3d")
        v = np.asarray(vertices, dtype=float) - np.asarray(vertices, dtype=float).mean(axis=0)
        r = float(np.sqrt((v**2).sum(axis=1)).max()) if len(v) else 1.0
        if r > 0:
            v = v / r
        triangles = v[np.asarray(faces, dtype=int)]
        poly = Poly3DCollection(
            [triangles[i] for i in range(len(triangles))],
            alpha=0.85,
            facecolor="#c4a484",
            edgecolor="#666666",
            linewidths=0.3,
        )
        ax.add_collection3d(poly)
        ax.set_xlim(-1.2, 1.2)
        ax.set_ylim(-1.2, 1.2)
        ax.set_zlim(-1.2, 1.2)
        ax.set_xlabel("X")
        ax.set_ylabel("Y")
        ax.set_zlabel("Z")
        ax.set_title(f"{Path(path).name} — {len(vertices)} sommets, {len(faces)} facettes")
        fig.tight_layout()
        canvas = FigureCanvasQTAgg(fig)
        self._host.addWidget(canvas)
        self._canvas = canvas
        self.status.setText(f"Chargé : {Path(path).name}")
        self.initial_dir = str(Path(path).parent)
