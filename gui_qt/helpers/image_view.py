# -*- coding: utf-8 -*-
"""Vue image pyqtgraph (FITS 2D) — stretch ZScale + contraste / luminosité."""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QVBoxLayout, QWidget

from gui_qt.theme import BG, TEXT, TEXT_MUTED

try:
    from astropy.visualization import ZScaleInterval

    _ZSCALE = ZScaleInterval()
except ImportError:  # pragma: no cover
    _ZSCALE = None


def zscale_limits(data: np.ndarray) -> tuple[float, float]:
    """Bornes d'affichage ZScale (repli percentile si indisponible)."""
    arr = np.asarray(data, dtype=float)
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return 0.0, 1.0
    if _ZSCALE is not None:
        try:
            vmin, vmax = _ZSCALE.get_limits(arr)
            if np.isfinite(vmin) and np.isfinite(vmax) and vmin < vmax:
                return float(vmin), float(vmax)
        except Exception:
            pass
    lo, hi = np.percentile(finite, (1.0, 99.0))
    if not np.isfinite(lo) or not np.isfinite(hi) or lo >= hi:
        lo, hi = float(np.min(finite)), float(np.max(finite))
    if lo >= hi:
        hi = lo + 1.0
    return float(lo), float(hi)


def display_limits(
    data: np.ndarray,
    *,
    contrast: float = 1.0,
    brightness: float = 0.0,
) -> tuple[float, float]:
    """vmin/vmax : ZScale puis luminosité (décalage) et contraste (largeur)."""
    vmin0, vmax0 = zscale_limits(data)
    if not np.isfinite(vmin0) or not np.isfinite(vmax0) or vmin0 >= vmax0:
        return vmin0, vmax0
    c = max(0.05, min(50.0, float(contrast)))
    b = max(-1.0, min(1.0, float(brightness)))
    mid = 0.5 * (vmin0 + vmax0)
    half = 0.5 * (vmax0 - vmin0)
    mid = mid + b * half
    half = half / c
    return mid - half, mid + half


def style_image_view(view: Any) -> None:
    """Applique la palette Ciel profond à ``ImageView`` / ``ViewBox``."""
    try:
        view.ui.histogram.hide()
    except Exception:
        pass
    try:
        view.ui.roiBtn.hide()
    except Exception:
        pass
    try:
        view.ui.menuBtn.hide()
    except Exception:
        pass
    try:
        view.setBackground(BG)
    except Exception:
        pass
    try:
        vb = view.getView()
        vb.setBackgroundColor(BG)
        for axis_name in ("bottom", "left"):
            axis = vb.getAxis(axis_name)
            axis.setPen(TEXT_MUTED)
            axis.setTextPen(TEXT)
    except Exception:
        pass


class NpoapImageView(QWidget):
    """Conteneur mince autour de ``pyqtgraph.ImageView`` (axes astronomie)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.view = pg.ImageView(view=pg.PlotItem())
        style_image_view(self.view)
        # Origine coin bas-gauche, ligne = Y (convention FITS via transpose à l'affichage)
        try:
            self.view.getView().invertY(True)
        except Exception:
            pass
        layout.addWidget(self.view)

        self._raw: np.ndarray | None = None
        self._contrast = 1.0
        self._brightness = 0.0

    def clear(self) -> None:
        self._raw = None
        try:
            self.view.clear()
        except Exception:
            pass

    def set_image(
        self,
        data: np.ndarray,
        *,
        contrast: float | None = None,
        brightness: float | None = None,
        auto_range: bool = True,
    ) -> None:
        """Affiche une image 2D (row-major FITS → transpose pour ImageItem)."""
        arr = np.asarray(data, dtype=float)
        if arr.ndim != 2:
            raise ValueError(f"image 2D attendue, reçu ndim={arr.ndim}")
        self._raw = arr
        if contrast is not None:
            self._contrast = float(contrast)
        if brightness is not None:
            self._brightness = float(brightness)
        self.refresh(auto_range=auto_range)

    def set_stretch(self, *, contrast: float | None = None, brightness: float | None = None) -> None:
        if contrast is not None:
            self._contrast = float(contrast)
        if brightness is not None:
            self._brightness = float(brightness)
        if self._raw is not None:
            self.refresh(auto_range=False)

    def refresh(self, *, auto_range: bool = False) -> None:
        if self._raw is None:
            return
        vmin, vmax = display_limits(
            self._raw, contrast=self._contrast, brightness=self._brightness
        )
        # pyqtgraph ImageItem : colonne = X → transpose FITS (y, x)
        display = np.ascontiguousarray(self._raw.T)
        self.view.setImage(
            display,
            autoRange=auto_range,
            autoLevels=False,
            levels=(vmin, vmax),
        )
