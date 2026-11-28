# -*- coding: utf-8 -*-
"""Visualisation orbitale Keplerienne d'un système binaire (Qt, sans Tk).

Port de ``gui/binary_stars_viewer.py`` : 3 vues (face / côté / dessus) + panneau info,
animation play/pause/reset/vitesse. Paramètres lus depuis un bundle PHOEBE si fourni.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from gui_qt.theme import ACCENT, BG, BORDER, PANEL, TEXT, TEXT_MUTED, muted_label_qss

logger = logging.getLogger(__name__)

try:
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.backends.backend_qtagg import NavigationToolbar2QT
    from matplotlib.figure import Figure
    from matplotlib.patches import Circle
except ImportError:  # pragma: no cover
    FigureCanvasQTAgg = None  # type: ignore[misc, assignment]
    NavigationToolbar2QT = None  # type: ignore[misc, assignment]
    Figure = None  # type: ignore[misc, assignment]
    Circle = None  # type: ignore[misc, assignment]


class BinaryStarsViewer(QDialog):
    """Fenêtre de visualisation interactive des étoiles binaires (orbite Keplerienne)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        bundle: Any = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Visualisation 3D — Système binaire")
        self.resize(1200, 800)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        self.bundle = bundle
        self.is_playing = False
        self.time = 0.0
        self.time_step = 0.01  # fraction de période
        self._speed = 1.0

        # Paramètres par défaut (remplacés par le bundle si disponible)
        self.period = 1.0
        self.inclination = 90.0
        self.r1 = 1.0
        self.r2 = 0.8
        self.sma = 10.0
        self.q = 0.8

        if bundle is not None:
            self.load_parameters_from_bundle()

        self._canvas: Any = None
        self._fig: Any = None
        self._ax_face = self._ax_side = self._ax_top = self._ax_info = None
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._on_tick)

        self._build_ui()
        if self._canvas is not None:
            self.update_visualization()
            self.start_animation()

    def load_parameters_from_bundle(self) -> None:
        """Charge les paramètres depuis le bundle PHOEBE2."""
        try:
            b = self.bundle
            if b is None:
                return
            try:
                self.period = float(b.get_value("period@binary", unit="d"))
            except Exception:
                try:
                    self.period = float(b.get_value("period", component="binary"))
                except Exception:
                    pass
            try:
                self.inclination = float(b.get_value("incl@binary", unit="deg"))
            except Exception:
                try:
                    self.inclination = float(b.get_value("incl", component="binary"))
                except Exception:
                    pass
            try:
                self.r1 = float(b.get_value("requiv@primary", unit="solRad"))
                self.r2 = float(b.get_value("requiv@secondary", unit="solRad"))
            except Exception:
                pass
            try:
                self.sma = float(b.get_value("sma@binary", unit="solRad"))
            except Exception:
                pass
            try:
                m1 = float(b.get_value("mass@primary", unit="solMass"))
                m2 = float(b.get_value("mass@secondary", unit="solMass"))
                self.q = m2 / m1 if m1 > 0 else 0.8
            except Exception:
                pass
        except Exception as exc:
            logger.warning("Impossible de charger les paramètres du bundle: %s", exc)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        ctrl = QHBoxLayout()
        self.play_pause_btn = QPushButton("⏸ Pause")
        self.play_pause_btn.clicked.connect(self.toggle_animation)
        ctrl.addWidget(self.play_pause_btn)

        btn_reset = QPushButton("⏮ Reset")
        btn_reset.clicked.connect(self.reset_animation)
        ctrl.addWidget(btn_reset)

        btn_refresh = QPushButton("Actualiser")
        btn_refresh.clicked.connect(self.update_visualization)
        ctrl.addWidget(btn_refresh)

        ctrl.addSpacing(16)
        speed_lbl = QLabel("Vitesse :")
        speed_lbl.setStyleSheet(muted_label_qss())
        ctrl.addWidget(speed_lbl)

        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(1, 50)  # 0.1x … 5.0x
        self.speed_slider.setValue(10)
        self.speed_slider.setFixedWidth(160)
        self.speed_slider.valueChanged.connect(self._on_speed_changed)
        ctrl.addWidget(self.speed_slider)

        self.speed_label = QLabel("1.0x")
        self.speed_label.setStyleSheet(muted_label_qss())
        ctrl.addWidget(self.speed_label)
        ctrl.addStretch(1)
        root.addLayout(ctrl)

        if FigureCanvasQTAgg is None or Figure is None or Circle is None:
            miss = QLabel(
                "matplotlib (backend_qtagg) indisponible dans cet environnement. "
                "Installez matplotlib avec support Qt."
            )
            miss.setWordWrap(True)
            miss.setStyleSheet(f"color: {TEXT_MUTED};")
            root.addWidget(miss, 1)
            return

        self._fig = Figure(figsize=(12, 8), facecolor=BG)
        self._fig.suptitle(
            "Visualisation du système binaire",
            fontsize=13,
            fontweight="bold",
            color=ACCENT,
        )
        self._ax_face = self._fig.add_subplot(2, 2, 1)
        self._ax_side = self._fig.add_subplot(2, 2, 2)
        self._ax_top = self._fig.add_subplot(2, 2, 3)
        self._ax_info = self._fig.add_subplot(2, 2, 4)
        self._ax_info.axis("off")
        self._style_axes_base()

        self._canvas = FigureCanvasQTAgg(self._fig)
        root.addWidget(self._canvas, 1)
        if NavigationToolbar2QT is not None:
            toolbar = NavigationToolbar2QT(self._canvas, self)
            root.addWidget(toolbar)

    def _style_axes_base(self) -> None:
        for ax in (self._ax_face, self._ax_side, self._ax_top):
            if ax is None:
                continue
            ax.set_facecolor(PANEL)
            ax.tick_params(colors=TEXT_MUTED)
            for spine in ax.spines.values():
                spine.set_color(BORDER)
            ax.xaxis.label.set_color(TEXT_MUTED)
            ax.yaxis.label.set_color(TEXT_MUTED)
            ax.title.set_color(TEXT)

    def setup_axes(self) -> None:
        """Configure titres / labels des 3 vues."""
        if self._ax_face is None:
            return
        self._ax_face.set_title("Vue de face (X-Y)")
        self._ax_face.set_xlabel("X (R☉)")
        self._ax_face.set_ylabel("Y (R☉)")
        self._ax_face.set_aspect("equal")
        self._ax_face.grid(True, alpha=0.3, color=BORDER)

        self._ax_side.set_title("Vue de côté (X-Z)")
        self._ax_side.set_xlabel("X (R☉)")
        self._ax_side.set_ylabel("Z (R☉)")
        self._ax_side.set_aspect("equal")
        self._ax_side.grid(True, alpha=0.3, color=BORDER)

        self._ax_top.set_title("Vue de dessus (Y-Z)")
        self._ax_top.set_xlabel("Y (R☉)")
        self._ax_top.set_ylabel("Z (R☉)")
        self._ax_top.set_aspect("equal")
        self._ax_top.grid(True, alpha=0.3, color=BORDER)
        self._style_axes_base()

    def calculate_positions(self, phase: float):
        """Positions des deux étoiles à une phase orbitale (0–1)."""
        theta = 2 * np.pi * phase
        a1 = self.sma * self.q / (1 + self.q)
        a2 = self.sma / (1 + self.q)

        x1_orb = -a1 * np.cos(theta)
        y1_orb = -a1 * np.sin(theta)
        x2_orb = a2 * np.cos(theta)
        y2_orb = a2 * np.sin(theta)

        incl_rad = np.radians(self.inclination)
        cos_i = np.cos(incl_rad)
        sin_i = np.sin(incl_rad)

        x1, y1, z1 = x1_orb, y1_orb * cos_i, y1_orb * sin_i
        x2, y2, z2 = x2_orb, y2_orb * cos_i, y2_orb * sin_i
        return (x1, y1, z1), (x2, y2, z2)

    def update_visualization(self) -> None:
        """Redessine les 3 vues + panneau d'info pour la phase courante."""
        if self._canvas is None or Circle is None:
            return
        phase = self.time % 1.0
        pos1, pos2 = self.calculate_positions(phase)

        self._ax_face.clear()
        self._ax_side.clear()
        self._ax_top.clear()
        self._ax_info.clear()
        self._ax_info.axis("off")
        self.setup_axes()

        limit = self.sma * 1.5
        for ax in (self._ax_face, self._ax_side, self._ax_top):
            ax.set_xlim(-limit, limit)
            ax.set_ylim(-limit, limit)

        self._ax_face.add_patch(
            Circle((pos1[0], pos1[1]), self.r1, color="#C45C5C", alpha=0.75, label="Étoile 1")
        )
        self._ax_face.add_patch(
            Circle((pos2[0], pos2[1]), self.r2, color="#5A8FB8", alpha=0.75, label="Étoile 2")
        )
        self._ax_side.add_patch(Circle((pos1[0], pos1[2]), self.r1, color="#C45C5C", alpha=0.75))
        self._ax_side.add_patch(Circle((pos2[0], pos2[2]), self.r2, color="#5A8FB8", alpha=0.75))
        self._ax_top.add_patch(Circle((pos1[1], pos1[2]), self.r1, color="#C45C5C", alpha=0.75))
        self._ax_top.add_patch(Circle((pos2[1], pos2[2]), self.r2, color="#5A8FB8", alpha=0.75))
        self._ax_face.legend(loc="upper right", facecolor=PANEL, edgecolor=BORDER, labelcolor=TEXT)

        ratio = self.r2 / self.r1 if self.r1 else 0.0
        info_text = (
            f"Paramètres du système\n"
            f"─────────────────────\n"
            f"Période : {self.period:.3f} j\n"
            f"Inclinaison : {self.inclination:.1f}°\n"
            f"Demi-grand axe : {self.sma:.2f} R☉\n"
            f"\n"
            f"Rayons\n"
            f"  Étoile 1 : {self.r1:.2f} R☉\n"
            f"  Étoile 2 : {self.r2:.2f} R☉\n"
            f"  Ratio : {ratio:.2f}\n"
            f"\n"
            f"Ratio de masse q : {self.q:.3f}\n"
            f"\n"
            f"État actuel\n"
            f"─────────────────────\n"
            f"Phase : {phase:.3f}\n"
            f"Temps : {self.time:.3f} périodes"
        )
        self._ax_info.set_facecolor(PANEL)
        self._ax_info.text(
            0.08,
            0.5,
            info_text,
            fontsize=10,
            verticalalignment="center",
            fontfamily="monospace",
            color=TEXT,
            transform=self._ax_info.transAxes,
        )

        self.draw_orbits(phase)
        self._canvas.draw_idle()

    def draw_orbits(self, current_phase: float) -> None:
        """Trace les orbites complètes + centre de masse."""
        del current_phase  # réservé (API Tk)
        n_points = 100
        phases = np.linspace(0, 1, n_points)
        x1o, y1o, z1o, x2o, y2o, z2o = [], [], [], [], [], []
        for p in phases:
            p1, p2 = self.calculate_positions(p)
            x1o.append(p1[0])
            y1o.append(p1[1])
            z1o.append(p1[2])
            x2o.append(p2[0])
            y2o.append(p2[1])
            z2o.append(p2[2])

        self._ax_face.plot(x1o, y1o, "--", color="#C45C5C", alpha=0.35, linewidth=1)
        self._ax_face.plot(x2o, y2o, "--", color="#5A8FB8", alpha=0.35, linewidth=1)
        self._ax_side.plot(x1o, z1o, "--", color="#C45C5C", alpha=0.35, linewidth=1)
        self._ax_side.plot(x2o, z2o, "--", color="#5A8FB8", alpha=0.35, linewidth=1)
        self._ax_top.plot(y1o, z1o, "--", color="#C45C5C", alpha=0.35, linewidth=1)
        self._ax_top.plot(y2o, z2o, "--", color="#5A8FB8", alpha=0.35, linewidth=1)

        for ax in (self._ax_face, self._ax_side, self._ax_top):
            ax.plot(0, 0, "+", color=ACCENT, markersize=10, markeredgewidth=2)

    def _on_tick(self) -> None:
        if self.is_playing:
            self.time += self.time_step * self._speed
            self.update_visualization()

    def start_animation(self) -> None:
        self.is_playing = True
        self.play_pause_btn.setText("⏸ Pause")
        self._timer.start()

    def toggle_animation(self) -> None:
        self.is_playing = not self.is_playing
        if self.is_playing:
            self.play_pause_btn.setText("⏸ Pause")
            if not self._timer.isActive():
                self._timer.start()
        else:
            self.play_pause_btn.setText("▶ Play")

    def reset_animation(self) -> None:
        self.time = 0.0
        self.update_visualization()

    def _on_speed_changed(self, value: int) -> None:
        self._speed = max(0.1, value / 10.0)
        self.speed_label.setText(f"{self._speed:.1f}x")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        self.is_playing = False
        super().closeEvent(event)
