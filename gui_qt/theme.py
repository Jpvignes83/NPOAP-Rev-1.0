# -*- coding: utf-8 -*-
"""Thème Qt « Ciel profond » — palette sombre instrument, application globale."""

from __future__ import annotations

from pathlib import Path
from typing import Any

# Palette canonique (thème 3 — choix Kenneth, app-wide)
BG = "#0E1520"
PANEL = "#141C2A"
PANEL_RAISED = "#1A2433"
BORDER = "#2A3548"
TEXT = "#D9E2EC"
TEXT_MUTED = "#9AA8B8"
ACCENT = "#E0A03A"
ACCENT_HOVER = "#EBB45A"
ACCENT_PRESSED = "#C4892E"
DANGER = "#C45C5C"
SELECTION = "#2A3A52"

# RGB pour pyqtgraph (ambre / secondaires)
ACCENT_RGB = (224, 160, 58)
SERIES_SECONDARY_RGB = (90, 168, 140)  # vert-bleu discret (réf. ajustée)
SERIES_MUTED_RGB = (120, 136, 152)  # gris froid (référence brute)
HIGHLIGHT_RGB = (224, 160, 58)  # point courant / accent plot

# Coche PNG (trait sombre) — chemin absolu pour QSS Windows / PySide6
_CHECK_MARK = (Path(__file__).resolve().parent / "assets" / "checkbox_checked.png").as_posix()


QSS = f"""
/* ---- Base ---- */
QWidget {{
    background-color: {BG};
    color: {TEXT};
    selection-background-color: {SELECTION};
    selection-color: {TEXT};
}}
QMainWindow, QDialog {{
    background-color: {BG};
}}
QToolTip {{
    background-color: {PANEL_RAISED};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px;
}}

/* ---- Texte ---- */
QLabel {{
    background: transparent;
    color: {TEXT};
}}
QLabel[muted="true"] {{
    color: {TEXT_MUTED};
}}

/* ---- Onglets ---- */
QTabWidget::pane {{
    border: 1px solid {BORDER};
    background: {BG};
    top: -1px;
}}
QTabBar::tab {{
    background: {PANEL};
    color: {TEXT_MUTED};
    border: 1px solid {BORDER};
    border-bottom: none;
    padding: 7px 14px;
    margin-right: 2px;
    min-width: 72px;
}}
QTabBar::tab:selected {{
    background: {PANEL_RAISED};
    color: {ACCENT};
    border-bottom: 2px solid {ACCENT};
    font-weight: 600;
}}
QTabBar::tab:hover:!selected {{
    color: {TEXT};
    background: {PANEL_RAISED};
}}

/* ---- Boutons ---- */
QPushButton {{
    background-color: {PANEL_RAISED};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 3px;
    padding: 5px 12px;
    min-height: 22px;
}}
QPushButton:hover {{
    border-color: {ACCENT};
    color: {TEXT};
}}
QPushButton:pressed {{
    background-color: {PANEL};
}}
QPushButton:disabled {{
    color: {TEXT_MUTED};
    background-color: {PANEL};
    border-color: {BORDER};
}}
QPushButton[primary="true"] {{
    background-color: {ACCENT};
    color: {BG};
    border: 1px solid {ACCENT_PRESSED};
    font-weight: 600;
}}
QPushButton[primary="true"]:hover {{
    background-color: {ACCENT_HOVER};
}}
QPushButton[primary="true"]:pressed {{
    background-color: {ACCENT_PRESSED};
}}

/* ---- Champs ---- */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox,
QComboBox, QAbstractSpinBox {{
    background-color: {PANEL};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 2px;
    padding: 4px 6px;
    selection-background-color: {SELECTION};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled, QTextEdit:disabled, QComboBox:disabled {{
    color: {TEXT_MUTED};
    background-color: {BG};
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox QAbstractItemView {{
    background-color: {PANEL_RAISED};
    color: {TEXT};
    border: 1px solid {BORDER};
    selection-background-color: {SELECTION};
}}

/* ---- GroupBox / frames ---- */
QGroupBox {{
    background-color: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 3px;
    margin-top: 10px;
    padding-top: 8px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: {ACCENT};
}}
QFrame {{
    color: {TEXT};
}}
QSplitter::handle {{
    background: {BORDER};
}}
QSplitter::handle:horizontal {{
    width: 2px;
}}
QSplitter::handle:vertical {{
    height: 2px;
}}

/* ---- Menus / barre d'état ---- */
QMenuBar {{
    background-color: {PANEL};
    color: {TEXT};
    border-bottom: 1px solid {BORDER};
}}
QMenuBar::item:selected {{
    background: {PANEL_RAISED};
    color: {ACCENT};
}}
QMenu {{
    background-color: {PANEL_RAISED};
    color: {TEXT};
    border: 1px solid {BORDER};
}}
QMenu::item:selected {{
    background: {SELECTION};
    color: {ACCENT};
}}
QStatusBar {{
    background-color: {PANEL};
    color: {TEXT_MUTED};
    border-top: 1px solid {BORDER};
}}

/* ---- Scroll / listes ---- */
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: {PANEL};
    width: 10px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {BORDER};
    min-height: 24px;
    border-radius: 2px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: {PANEL};
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER};
    min-width: 24px;
    border-radius: 2px;
}}
QListWidget, QTreeWidget, QTableWidget, QTableView {{
    background-color: {PANEL};
    color: {TEXT};
    border: 1px solid {BORDER};
    gridline-color: {BORDER};
    alternate-background-color: {PANEL_RAISED};
}}
QHeaderView::section {{
    background-color: {PANEL_RAISED};
    color: {TEXT_MUTED};
    border: 1px solid {BORDER};
    padding: 4px;
}}
QCheckBox, QRadioButton {{
    color: {TEXT};
    spacing: 6px;
    background: transparent;
}}
/* Cadre blanc + coche PNG (app-wide) — non coché sombre, coché ambre */
QCheckBox::indicator {{
    width: 14px;
    height: 14px;
    border: 1px solid #FFFFFF;
    border-radius: 2px;
    background-color: {PANEL};
}}
QCheckBox::indicator:unchecked {{
    border: 1px solid #FFFFFF;
    background-color: {PANEL};
    image: none;
}}
QCheckBox::indicator:unchecked:hover {{
    border: 1px solid {ACCENT};
    background-color: {PANEL_RAISED};
}}
QCheckBox::indicator:checked {{
    border: 1px solid #FFFFFF;
    background-color: {ACCENT};
    image: url("{_CHECK_MARK}");
}}
QCheckBox::indicator:checked:hover {{
    border: 1px solid #FFFFFF;
    background-color: {ACCENT_HOVER};
    image: url("{_CHECK_MARK}");
}}
QCheckBox::indicator:disabled {{
    border: 1px solid {BORDER};
    background-color: {PANEL};
    image: none;
}}
QCheckBox::indicator:checked:disabled {{
    border: 1px solid {BORDER};
    background-color: {ACCENT_PRESSED};
    image: url("{_CHECK_MARK}");
}}
QRadioButton::indicator {{
    width: 14px;
    height: 14px;
}}
QToolButton {{
    background: transparent;
    color: {TEXT};
    border: none;
    padding: 2px;
}}
QToolButton:hover {{
    color: {ACCENT};
}}
QProgressBar {{
    background-color: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 2px;
    text-align: center;
    color: {TEXT};
}}
QProgressBar::chunk {{
    background-color: {ACCENT};
}}
QTextBrowser {{
    background-color: {PANEL};
    color: {TEXT};
    border: 1px solid {BORDER};
}}
QMessageBox {{
    background-color: {BG};
}}
QDialogButtonBox QPushButton {{
    min-width: 80px;
}}
"""


def apply_theme(app: Any) -> None:
    """Applique le thème Ciel profond à ``QApplication`` (+ config pyqtgraph)."""
    try:
        import pyqtgraph as pg

        pg.setConfigOptions(
            background=BG,
            foreground=TEXT,
            antialias=True,
        )
    except ImportError:
        pass

    app.setStyle("Fusion")
    app.setStyleSheet(QSS)


def style_plot_widget(plot: Any, *, title_color: str | None = None) -> None:
    """Fond, axes et grille pour ``PlotWidget`` ou ``PlotItem`` pyqtgraph."""
    if hasattr(plot, "setBackground"):
        try:
            plot.setBackground(BG)
        except Exception:
            pass
    for axis_name in ("bottom", "left", "top", "right"):
        try:
            axis = plot.getAxis(axis_name)
        except Exception:
            continue
        axis.setPen(TEXT_MUTED)
        axis.setTextPen(TEXT)
    try:
        item = plot.getPlotItem() if hasattr(plot, "getPlotItem") else plot
        item.titleLabel.setAttr("color", title_color or ACCENT)
    except Exception:
        pass
    try:
        plot.showGrid(x=True, y=True, alpha=0.25)
    except Exception:
        pass


def accent_pen(width: float = 1.5):
    import pyqtgraph as pg

    return pg.mkPen(ACCENT, width=width)


def secondary_pen(width: float = 1.5):
    import pyqtgraph as pg

    r, g, b = SERIES_SECONDARY_RGB
    return pg.mkPen((r, g, b), width=width)


def muted_pen(width: float = 1.0):
    import pyqtgraph as pg

    r, g, b = SERIES_MUTED_RGB
    return pg.mkPen((r, g, b), width=width)


def zero_line_pen(width: float = 1.0):
    """Ligne zéro des résidus (ambre en tirets)."""
    import pyqtgraph as pg
    from PySide6.QtCore import Qt as _Qt

    return pg.mkPen(ACCENT, width=width, style=_Qt.PenStyle.DashLine)


def accent_brush(alpha: int = 200):
    import pyqtgraph as pg

    r, g, b = ACCENT_RGB
    return pg.mkBrush(r, g, b, alpha)


def secondary_brush(alpha: int = 160):
    import pyqtgraph as pg

    r, g, b = SERIES_SECONDARY_RGB
    return pg.mkBrush(r, g, b, alpha)


def muted_brush(alpha: int = 140):
    import pyqtgraph as pg

    r, g, b = SERIES_MUTED_RGB
    return pg.mkBrush(r, g, b, alpha)


def muted_label_qss() -> str:
    return f"color: {TEXT_MUTED};"


def danger_label_qss() -> str:
    return f"color: {DANGER};"


def accent_label_qss(*, weight: int = 600) -> str:
    return f"font-weight: {weight}; color: {ACCENT};"


def version_label_qss() -> str:
    return f"font-size: 12px; font-weight: 600; color: {TEXT_MUTED};"


def caption_label_qss() -> str:
    return f"color: {TEXT_MUTED}; font-size: 11px;"
