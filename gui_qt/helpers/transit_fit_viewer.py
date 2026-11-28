# -*- coding: utf-8 -*-
"""Viewer Transit Fitter Qt — données + modèle + résidus (parité Tk lightcurve_fitting)."""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core.exoplanetpie_pipeline import TransitFitResult
from gui_qt.theme import (
    BG,
    accent_pen,
    muted_brush,
    muted_label_qss,
    style_plot_widget,
    zero_line_pen,
)


class TransitFitViewer(QWidget):
    """Deux panneaux liés (haut : données + modèle ; bas : résidus) + sélecteur Cycle N."""

    cycle_changed = Signal(int)  # index dans la liste courante

    def __init__(self, parent: QWidget | None = None, title: str = "Light-curve / cycle") -> None:
        super().__init__(parent)
        self._title_base = title
        self._results: list[TransitFitResult] = []
        self._data_only: list[tuple[int, np.ndarray, np.ndarray]] = []
        self._updating_combo = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel("Cycle :")
        lbl.setStyleSheet(muted_label_qss())
        row.addWidget(lbl)
        self.cycle_combo = QComboBox()
        self.cycle_combo.setMinimumWidth(140)
        self.cycle_combo.currentIndexChanged.connect(self._on_combo_changed)
        row.addWidget(self.cycle_combo)
        self.stats_label = QLabel("")
        self.stats_label.setStyleSheet(muted_label_qss())
        row.addWidget(self.stats_label, stretch=1)
        root.addLayout(row)

        self.layout_widget = pg.GraphicsLayoutWidget()
        try:
            self.layout_widget.setBackground(BG)
        except Exception:
            pass
        self.plot_main = self.layout_widget.addPlot(row=0, col=0)
        self.plot_res = self.layout_widget.addPlot(row=1, col=0)
        style_plot_widget(self.plot_main)
        style_plot_widget(self.plot_res)
        self.plot_main.setLabel("left", "Flux")
        self.plot_main.setLabel("bottom", "")
        self.plot_res.setLabel("left", "Résidus")
        self.plot_res.setLabel("bottom", "Time (BJD)")
        self.plot_res.setXLink(self.plot_main)
        self.plot_main.showAxis("bottom", show=False)
        self.plot_main.addLegend(offset=(8, 8))
        # Ratio ~3:1 comme Tk GridSpec height_ratios=[3, 1]
        self.layout_widget.ci.layout.setRowStretchFactor(0, 3)
        self.layout_widget.ci.layout.setRowStretchFactor(1, 1)
        root.addWidget(self.layout_widget, stretch=1)

        self._scatter_data = self.plot_main.plot(
            [],
            [],
            pen=None,
            symbol="o",
            symbolSize=5,
            symbolBrush=muted_brush(180),
            symbolPen=None,
            name="Données",
        )
        self._curve_model = self.plot_main.plot(
            [],
            [],
            pen=accent_pen(1.8),
            name="Modèle",
        )
        self._scatter_res = self.plot_res.plot(
            [],
            [],
            pen=None,
            symbol="o",
            symbolSize=4,
            symbolBrush=muted_brush(160),
            symbolPen=None,
            name="Résidus",
        )
        self._zero_line = pg.InfiniteLine(pos=0.0, angle=0, pen=zero_line_pen(1.2))
        self.plot_res.addItem(self._zero_line)
        self.plot_main.setTitle(self._title_base)

    def clear(self) -> None:
        self._results = []
        self._data_only = []
        self._updating_combo = True
        self.cycle_combo.clear()
        self._updating_combo = False
        self.stats_label.setText("")
        self._scatter_data.setData([], [])
        self._curve_model.setData([], [])
        self._scatter_res.setData([], [])
        self.plot_main.setTitle(self._title_base)

    def set_data_segments(
        self,
        segments: Sequence[dict],
        *,
        select_index: int = 0,
    ) -> None:
        """Affiche les LC brutes (avant fit) ; combo « Cycle N »."""
        self._results = []
        self._data_only = []
        labels: list[str] = []
        for seg in segments:
            cycle = int(seg.get("cycle", 0))
            t = np.asarray(seg["time"], dtype=float)
            f = np.asarray(seg["flux"], dtype=float)
            self._data_only.append((cycle, t, f))
            labels.append(f"Cycle {cycle}")
        self._refill_combo(labels, select_index)
        if self._data_only:
            idx = max(0, min(select_index, len(self._data_only) - 1))
            self._show_data_only_at(idx)

    def set_fit_results(
        self,
        results: Sequence[TransitFitResult],
        *,
        select_index: int = 0,
    ) -> None:
        """Alimente le viewer avec les sorties réelles du fit (données + modèle + résidus)."""
        self._results = list(results)
        self._data_only = []
        labels = [f"Cycle {r.cycle}" for r in self._results]
        self._refill_combo(labels, select_index)
        if self._results:
            idx = max(0, min(select_index, len(self._results) - 1))
            self._show_fit_at(idx)

    def select_index(self, index: int) -> None:
        if index < 0:
            return
        if self.cycle_combo.count() == 0:
            return
        index = max(0, min(index, self.cycle_combo.count() - 1))
        if self.cycle_combo.currentIndex() != index:
            self.cycle_combo.setCurrentIndex(index)
        else:
            self._on_combo_changed(index)

    def current_index(self) -> int:
        return int(self.cycle_combo.currentIndex())

    def _refill_combo(self, labels: Sequence[str], select_index: int) -> None:
        self._updating_combo = True
        self.cycle_combo.clear()
        self.cycle_combo.addItems(list(labels))
        if labels:
            idx = max(0, min(select_index, len(labels) - 1))
            self.cycle_combo.setCurrentIndex(idx)
        self._updating_combo = False

    def _on_combo_changed(self, index: int) -> None:
        if self._updating_combo or index < 0:
            return
        if self._results:
            if index < len(self._results):
                self._show_fit_at(index)
                self.cycle_changed.emit(index)
            return
        if self._data_only and index < len(self._data_only):
            self._show_data_only_at(index)
            self.cycle_changed.emit(index)

    def _show_data_only_at(self, index: int) -> None:
        cycle, t, f = self._data_only[index]
        order = np.argsort(t)
        t = t[order]
        f = f[order]
        self._scatter_data.setData(t, f)
        self._curve_model.setData([], [])
        self._scatter_res.setData([], [])
        self.plot_main.setTitle(f"{self._title_base} — Cycle {cycle} (données)")
        self.stats_label.setText("Pas encore de fit — données seules.")
        self.plot_main.enableAutoRange(axis="xy")
        self.plot_res.enableAutoRange(axis="xy")

    def _show_fit_at(self, index: int) -> None:
        res = self._results[index]
        t = self._arr(res.time_bjd)
        f_obs = self._arr(res.flux_obs)
        f_mod = self._arr(res.flux_model)
        resid = self._arr(res.residual)
        if t is None or f_obs is None:
            self.stats_label.setText("Résultat sans courbes (time/flux absents).")
            return
        order = np.argsort(t)
        t = t[order]
        f_obs = f_obs[order]
        if f_mod is not None and f_mod.size == t.size:
            f_mod = f_mod[order]
        else:
            f_mod = None
        if resid is not None and resid.size == t.size:
            resid = resid[order]
        elif f_mod is not None:
            resid = f_obs - f_mod
        else:
            resid = None

        self._scatter_data.setData(t, f_obs)
        if f_mod is not None:
            self._curve_model.setData(t, f_mod)
        else:
            self._curve_model.setData([], [])
        if resid is not None:
            self._scatter_res.setData(t, resid)
        else:
            self._scatter_res.setData([], [])

        rms = float(res.resid_rms) if np.isfinite(res.resid_rms) else float("nan")
        mean_r = float(res.resid_mean) if np.isfinite(res.resid_mean) else float("nan")
        max_abs = float(res.resid_max_abs) if np.isfinite(res.resid_max_abs) else float("nan")
        parts = [f"Cycle {res.cycle}", f"χ²_red={res.chi2_red:.2f}", f"n={res.n_points}"]
        if np.isfinite(rms):
            parts.append(f"RMS={rms:.3e}")
        if np.isfinite(mean_r):
            parts.append(f"mean={mean_r:.3e}")
        if np.isfinite(max_abs):
            parts.append(f"max|r|={max_abs:.3e}")
        self.stats_label.setText(" · ".join(parts))
        self.plot_main.setTitle(f"{self._title_base} — Cycle {res.cycle}")
        self.plot_main.enableAutoRange(axis="xy")
        self.plot_res.enableAutoRange(axis="xy")

    @staticmethod
    def _arr(value: Optional[np.ndarray]) -> Optional[np.ndarray]:
        if value is None:
            return None
        a = np.asarray(value, dtype=float)
        return a if a.size else None
