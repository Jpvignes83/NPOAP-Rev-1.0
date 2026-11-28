# -*- coding: utf-8 -*-
"""Onglet Photométrie Transitoires Qt (phase 6c2) — STDPipe + SN Ia | TNS | Astro-COLIBRI."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from gui_qt.manual_help import add_manual_help_header
from gui_qt.transient_photometry.colibri_panel import ColibriPanel
from gui_qt.transient_photometry.stdpipe_panel import StdpipePanel
from gui_qt.transient_photometry.tns_panel import TnsPanel


class TransientPhotometryTab(QWidget):
    """Sous-onglets « STDPipe + SN Ia », « TNS » et « Astro-COLIBRI »."""

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "6-photométrie-transitoires", self)

        self.subtabs = QTabWidget()
        root.addWidget(self.subtabs, 1)

        self.stdpipe_panel = StdpipePanel(self.subtabs, base_dir=self.base_dir)
        self.subtabs.addTab(self.stdpipe_panel, "STDPipe + SN Ia")

        self.tns_panel = TnsPanel(self.subtabs, base_dir=self.base_dir)
        self.subtabs.addTab(self.tns_panel, "TNS")

        self.colibri_panel = ColibriPanel(self.subtabs, base_dir=self.base_dir)
        self.subtabs.addTab(self.colibri_panel, "Astro-COLIBRI")
