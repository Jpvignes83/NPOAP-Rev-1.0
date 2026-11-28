# -*- coding: utf-8 -*-
"""Shell Photométrie Astéroïdes Qt (phase 5a + 5b1 + 5b2)."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QTabWidget, QVBoxLayout, QWidget

from gui_qt.asteroid_photometry.astrometry_panel import AstrometryPanel
from gui_qt.asteroid_photometry.photometry_panel import PhotometryWorkspacePanel
from gui_qt.asteroid_photometry.publication_panel import PublicationPanel
from gui_qt.asteroid_photometry.session import AsteroidSession
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import accent_label_qss, muted_label_qss


class AsteroidPhotometryTab(QWidget):
    """Onglet racine : Astrométrie | Photométrie | Publication (5b1+5b2)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = AsteroidSession()

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "5-photométrie-astéroïdes", self)

        title = QLabel("Photométrie d'astéroïdes")
        title.setStyleSheet(accent_label_qss(weight=700))
        root.addWidget(title)

        note = QLabel(
            "Phase 5b2 — Tableau ZA + ADES ZA0, KBMOD WSL/GPU, ouvertures Qt, "
            "photométrie image + coeffs transformation, viewer DAMIT 3D. "
            "Flux 5b1 (Astrométrie / batch / S-ALCDEF) conservé. Pas de Tk embarqué."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        root.addWidget(note)

        self.notebook = QTabWidget(self)
        root.addWidget(self.notebook, stretch=1)

        self._syncing_dir = False
        self.astrometry_panel = AstrometryPanel(
            self.session, self, on_directory=self._on_directory_from_astro
        )
        self.notebook.addTab(self.astrometry_panel, "1. Astrométrie")

        self.photometry_panel = PhotometryWorkspacePanel(
            self.session,
            self,
            on_directory=self._on_directory_from_photo,
        )
        self.photometry_panel.publication_ready.connect(self._on_publication_ready)
        self.notebook.addTab(self.photometry_panel, "2. Photométrie")

        self.publication_panel = PublicationPanel(self.session, self)
        self.notebook.addTab(self.publication_panel, "3. Publication")

        # Parcours principal : ouvrir directement sur Photométrie
        self.notebook.setCurrentIndex(1)

    def _on_directory_from_photo(self, path: str) -> None:
        """Synchronise le dossier vers l'onglet Astrométrie (reset seulement si changé)."""
        if self._syncing_dir:
            return
        self._syncing_dir = True
        try:
            changed = self.astrometry_panel.dir_lbl.text() != path
            self.astrometry_panel.set_directory(path, reset_session=changed)
            if self.photometry_panel.asteroid_id.text().strip():
                self.astrometry_panel.asteroid_id.setText(self.photometry_panel.asteroid_id.text())
            if self.photometry_panel.obs_code.text().strip():
                self.astrometry_panel.obs_code.setText(self.photometry_panel.obs_code.text())
        finally:
            self._syncing_dir = False

    def _on_directory_from_astro(self, path: str) -> None:
        if self._syncing_dir:
            return
        self._syncing_dir = True
        try:
            if self.photometry_panel.directory != path:
                self.photometry_panel.directory = path
                self.photometry_panel.dir_lbl.setText(path)
                self.photometry_panel.lc_panel.set_working_directory(path)
            if self.astrometry_panel.asteroid_id.text().strip():
                self.photometry_panel.asteroid_id.setText(self.astrometry_panel.asteroid_id.text())
            if self.astrometry_panel.obs_code.text().strip():
                self.photometry_panel.obs_code.setText(self.astrometry_panel.obs_code.text())
        finally:
            self._syncing_dir = False

    def _on_publication_ready(self) -> None:
        self.publication_panel.on_snapshot_updated()
        self.notebook.setCurrentIndex(2)
