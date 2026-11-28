# -*- coding: utf-8 -*-
"""Shell GUI PySide6 parallèle (phase 6b) — ne remplace pas gui/ Tk."""

__all__ = ["MainWindow"]


def __getattr__(name: str):
    if name == "MainWindow":
        from gui_qt.main_window import MainWindow

        return MainWindow
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
