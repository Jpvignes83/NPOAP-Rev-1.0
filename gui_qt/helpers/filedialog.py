# -*- coding: utf-8 -*-
"""Wrappers QFileDialog (équivalent filedialog Tk)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QWidget


def get_open_file_name(
    parent: QWidget | None = None,
    caption: str = "Ouvrir",
    directory: str = "",
    filter: str = "Tous les fichiers (*.*)",
) -> str | None:
    path, _ = QFileDialog.getOpenFileName(parent, caption, directory, filter)
    return path or None


def get_open_file_names(
    parent: QWidget | None = None,
    caption: str = "Ouvrir",
    directory: str = "",
    filter: str = "Tous les fichiers (*.*)",
) -> list[str]:
    paths, _ = QFileDialog.getOpenFileNames(parent, caption, directory, filter)
    return list(paths)


def get_save_file_name(
    parent: QWidget | None = None,
    caption: str = "Enregistrer",
    directory: str = "",
    filter: str = "Tous les fichiers (*.*)",
) -> str | None:
    path, _ = QFileDialog.getSaveFileName(parent, caption, directory, filter)
    return path or None


def get_existing_directory(
    parent: QWidget | None = None,
    caption: str = "Choisir un dossier",
    directory: str = "",
) -> str | None:
    path = QFileDialog.getExistingDirectory(parent, caption, directory)
    return path or None


def as_path(path: str | None) -> Path | None:
    return Path(path) if path else None
