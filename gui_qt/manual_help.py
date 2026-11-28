# -*- coding: utf-8 -*-
"""Aide contextuelle Qt : manuel utilisateur / mode d'emploi (QTextBrowser)."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from gui_qt.theme import caption_label_qss

logger = logging.getLogger(__name__)


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def user_manual_path() -> Path:
    return _repo_root() / "docs" / "MANUEL_UTILISATEUR.md"


def exoplanetpie_quickstart_path() -> Path:
    return _repo_root() / "docs" / "EXOPLANETPIE_MODE_EMPLOI.md"


# Fragments d’ancrage = cibles du sommaire du manuel (miroir de gui.manual_help)
ANCHOR_LINE_MARKERS: dict[str, str] = {
    "1-vue-densemble": "## 1. Vue d'ensemble",
    "2-accueil": "## 2. Accueil",
    "3-réduction-de-données": "## 3. Réduction de Données",
    "coef-transformation-reduction": '<a id="coef-transformation-reduction"></a>',
    "4-photométrie-exoplanètes": "## 4. Photométrie Exoplanètes",
    "5-photométrie-astéroïdes": "## 5. Photométrie Astéroïdes",
    "6-photométrie-transitoires": "## 6. Photométrie Transitoires",
    "7-analyse-de-données": "## 7. Analyse de Données",
    "8-étoiles-binaires": "## 8. Étoiles Binaires",
    "9-easy-lucky-imaging": "## 9. Easy Lucky Imaging",
    "10-etoiles-variables": "## 10. Photométrie d'étoiles variables",
    "10-analyse-des-outils-et-fichiers-compatibles-lctools-tess": (
        "## 11. Analyse des outils et fichiers compatibles LcTools (TESS)"
    ),
    "11-spectroscopie": "## 12. Spectroscopie",
    "12-observation-de-la-nuit": "## 13. Observation de la nuit",
    "14-controle-nina": '<a id="14-controle-nina"></a>',
    "13-occultations-sora-pymovie-analyse": (
        "## 15. Occultations (SORA, PyMovie, analyse)"
    ),
    "14-conseils-généraux": "## 16. Conseils généraux",
    "onglet-catalogues": '<a id="onglet-catalogues"></a>',
    "analyse-amas-open-clusters": '<a id="analyse-amas-open-clusters"></a>',
    "48-workflow-exoplanetpie-natif": '<a id="48-workflow-exoplanetpie-natif"></a>',
}


def _line_index_for_anchor(lines: list[str], anchor: str) -> int:
    marker = ANCHOR_LINE_MARKERS.get(anchor)
    if not marker:
        return 0
    for i, line in enumerate(lines):
        if marker in line:
            return i
    return 0


def _mono_font() -> QFont:
    font = QFont("Consolas" if sys.platform == "win32" else "monospace", 10)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


def _show_text_dialog(
    parent: QWidget | None,
    *,
    window_title: str,
    source_label: str,
    body: str,
) -> None:
    dlg = QDialog(parent)
    dlg.setWindowTitle(window_title)
    dlg.resize(920, 640)
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(8, 8, 8, 8)

    src = QLabel(source_label)
    src.setStyleSheet(caption_label_qss())
    layout.addWidget(src)

    browser = QTextBrowser(dlg)
    browser.setFont(_mono_font())
    browser.setReadOnly(True)
    browser.setPlainText(body)
    layout.addWidget(browser, stretch=1)

    close_row = QHBoxLayout()
    close_row.addStretch(1)
    btn = QPushButton("Fermer")
    btn.clicked.connect(dlg.accept)
    close_row.addWidget(btn)
    layout.addLayout(close_row)

    dlg.exec()


def open_user_manual_chapter(
    anchor: str, parent: QWidget | None = None
) -> None:
    """Affiche le manuel à partir du chapitre ``anchor``."""
    path = user_manual_path()
    if not path.is_file():
        QMessageBox.critical(
            parent,
            "Manuel",
            f"Fichier introuvable :\n{path}\n\n"
            "Réinstallez ou restaurez docs/MANUEL_UTILISATEUR.md.",
        )
        return
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        QMessageBox.critical(parent, "Manuel", f"Lecture impossible :\n{exc}")
        return

    lines = raw.splitlines()
    start = _line_index_for_anchor(lines, anchor)
    if anchor not in ANCHOR_LINE_MARKERS:
        logger.warning(
            "Ancre manuel inconnue : %s — affichage depuis le début.", anchor
        )

    title = ANCHOR_LINE_MARKERS.get(anchor, "Manuel utilisateur")
    body = "\n".join(lines[start:])
    _show_text_dialog(
        parent,
        window_title=f"Manuel NPOAP — {title.replace('## ', '')[:72]}",
        source_label="docs/MANUEL_UTILISATEUR.md",
        body=body,
    )


def open_exoplanetpie_quickstart(parent: QWidget | None = None) -> None:
    """Mode d'emploi ExoPlanetPie (docs/EXOPLANETPIE_MODE_EMPLOI.md)."""
    path = exoplanetpie_quickstart_path()
    if not path.is_file():
        QMessageBox.critical(
            parent,
            "Mode d'emploi ExoPlanetPie",
            f"Fichier introuvable :\n{path}\n\n"
            "Réinstallez la distribution ou restaurez "
            "docs/EXOPLANETPIE_MODE_EMPLOI.md.",
        )
        return
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        QMessageBox.critical(
            parent,
            "Mode d'emploi ExoPlanetPie",
            f"Lecture impossible :\n{exc}",
        )
        return

    _show_text_dialog(
        parent,
        window_title="NPOAP — Mode d'emploi ExoPlanetPie",
        source_label="docs/EXOPLANETPIE_MODE_EMPLOI.md",
        body=raw,
    )


def add_manual_help_header(
    parent_layout: QVBoxLayout | QHBoxLayout,
    anchor: str,
    parent_widget: QWidget,
) -> QWidget:
    """Barre « Aide (manuel)… » en tête d’un onglet Qt."""
    bar = QWidget(parent_widget)
    row = QHBoxLayout(bar)
    row.setContentsMargins(4, 2, 4, 4)
    row.addStretch(1)
    btn = QPushButton("Aide (manuel)…")
    btn.setFixedWidth(140)
    btn.clicked.connect(
        lambda: open_user_manual_chapter(anchor, parent_widget.window())
    )
    row.addWidget(btn)
    parent_layout.addWidget(bar)
    return bar
