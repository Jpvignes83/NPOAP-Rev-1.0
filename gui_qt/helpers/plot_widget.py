# -*- coding: utf-8 -*-
"""PlotWidget pyqtgraph de base pour les futurs onglets Qt."""

from __future__ import annotations

from typing import Sequence

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QVBoxLayout, QWidget

from gui_qt.theme import accent_pen, style_plot_widget


class PlotWidget(QWidget):
    """Conteneur mince autour de ``pyqtgraph.PlotWidget``."""

    def __init__(self, parent: QWidget | None = None, title: str = "") -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.plot = pg.PlotWidget(title=title)
        style_plot_widget(self.plot)
        layout.addWidget(self.plot)

        self._curve = self.plot.plot([], [], pen=accent_pen(1.5))

    def set_data(
        self,
        x: Sequence[float] | np.ndarray,
        y: Sequence[float] | np.ndarray,
        *,
        clear: bool = True,
    ) -> None:
        if clear:
            self.plot.clear()
            self._curve = self.plot.plot(
                np.asarray(x, dtype=float),
                np.asarray(y, dtype=float),
                pen=accent_pen(1.5),
            )
        else:
            self._curve.setData(
                np.asarray(x, dtype=float),
                np.asarray(y, dtype=float),
            )

    def clear(self) -> None:
        self.plot.clear()
        self._curve = self.plot.plot([], [], pen=accent_pen(1.5))
