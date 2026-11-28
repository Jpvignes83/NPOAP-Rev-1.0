# -*- coding: utf-8 -*-
"""Shell QMainWindow + QTabWidget (miroir structurel de gui.main_window Tk)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel, QMainWindow, QTabWidget, QVBoxLayout, QWidget

from gui_qt.asteroid_photometry import AsteroidPhotometryTab
from gui_qt.beer_tab import BeerTab
from gui_qt.catalogues_tab import CataloguesTab
from gui_qt.cluster_analysis_tab import ClusterAnalysisTab
from gui_qt.data_reduction_tab import DataReductionTab
from gui_qt.home_tab import HomeTab
from gui_qt.nina_control_tab import NinaControlTab
from gui_qt.night_observation import NightObservationTab
from gui_qt.occultations_tab import OccultationsTab
from gui_qt.photometry_exoplanets_tab import PhotometryExoplanetsTab
from gui_qt.source_detection_tab import SourceDetectionTab
from gui_qt.spectroscopy_tab import SpectroscopyTab
from gui_qt.stars import BinaryStarsTab, EasyLuckyImagingTab, VariableStarsTab
from gui_qt.tabs_loader import TAB_PLACEHOLDERS, tab_enabled
from gui_qt.transient_photometry import TransientPhotometryTab


class _PlaceholderTab(QWidget):
    """Onglet non migré (repli) — phase 7 : shell Qt par défaut."""

    def __init__(self, tab_key: str, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        msg = QLabel(
            f"Onglet « {label} » ({tab_key}) non monté dans cette build.\n"
            "Phase 7 : NPOAP démarre en Qt (main_qt.py). "
            "Repli historique : LANCER_NPOAP_TK_ASTROENV.bat / main.py. "
            "HOPS reste une fenêtre Tk externe (tkinter conservé dans astroenv)."
        )
        msg.setWordWrap(True)
        msg.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(msg)
        layout.addStretch(1)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("NPOAP (Qt — phase 7)")
        self._configure_window_for_screen()

        self.tabs = QTabWidget(self)
        self.setCentralWidget(self.tabs)

        self.home_tab = HomeTab(self.tabs)
        self.tabs.addTab(self.home_tab, "Accueil")

        self.night_observation_tab: NightObservationTab | None = None
        self.nina_control_tab: NinaControlTab | None = None
        self.occultations_tab: OccultationsTab | None = None
        self.spectroscopy_tab: SpectroscopyTab | None = None

        stars_keys = ("binary_stars", "easy_lucky_imaging", "variable_stars")
        stars_any = any(tab_enabled(k) for k in stars_keys)
        stars_added = False

        for key, label in TAB_PLACEHOLDERS:
            if key in stars_keys:
                if not stars_any or stars_added:
                    continue
                stars = QTabWidget()
                if tab_enabled("binary_stars"):
                    self.binary_stars_tab = BinaryStarsTab(stars)
                    stars.addTab(self.binary_stars_tab, "Étoiles Binaires")
                if tab_enabled("easy_lucky_imaging"):
                    self.easy_lucky_imaging_tab = EasyLuckyImagingTab(stars)
                    stars.addTab(self.easy_lucky_imaging_tab, "Easy Lucky Imaging")
                if tab_enabled("variable_stars"):
                    self.variable_stars_tab = VariableStarsTab(stars)
                    stars.addTab(self.variable_stars_tab, "Étoiles Variables")
                if stars.count() > 0:
                    self.tabs.addTab(stars, "Étoiles")
                stars_added = True
                continue

            if key == "ephemerides":
                if tab_enabled(key):
                    self.night_observation_tab = NightObservationTab(self.tabs)
                    self.tabs.addTab(self.night_observation_tab, label)
                continue

            if key == "nina_control":
                if tab_enabled(key):
                    self.nina_control_tab = NinaControlTab(
                        self.tabs, night_observation_tab=self.night_observation_tab
                    )
                    self.tabs.addTab(self.nina_control_tab, label)
                continue

            if key == "occultations":
                if tab_enabled(key):
                    self.occultations_tab = OccultationsTab(
                        self.tabs, night_observation_tab=self.night_observation_tab
                    )
                    self.tabs.addTab(self.occultations_tab, label)
                continue

            if key == "photometry_exoplanets":
                if tab_enabled("photometry_exoplanets") or tab_enabled("data_analysis"):
                    self.photometry_exoplanets_tab = PhotometryExoplanetsTab(self.tabs)
                    self.tabs.addTab(self.photometry_exoplanets_tab, label)
                continue

            if key == "beer":
                if tab_enabled(key):
                    self.beer_tab = BeerTab(self.tabs)
                    self.tabs.addTab(self.beer_tab, label)
                continue

            if key == "cluster_analysis":
                if tab_enabled(key):
                    self.cluster_analysis_tab = ClusterAnalysisTab(self.tabs)
                    self.tabs.addTab(self.cluster_analysis_tab, label)
                continue

            if key == "data_reduction":
                if tab_enabled(key):
                    reduction = QTabWidget()
                    self.data_reduction_tab = DataReductionTab(reduction)
                    reduction.addTab(self.data_reduction_tab, "CCDProc")
                    self.source_detection_tab = SourceDetectionTab(reduction)
                    reduction.addTab(self.source_detection_tab, "Détection SPDE")
                    self.tabs.addTab(reduction, label)
                continue

            if key == "asteroid_photometry":
                if tab_enabled(key):
                    self.asteroid_photometry_tab = AsteroidPhotometryTab(self.tabs)
                    self.tabs.addTab(self.asteroid_photometry_tab, label)
                continue

            if key == "spectroscopy":
                if tab_enabled(key):
                    self.spectroscopy_tab = SpectroscopyTab(self.tabs)
                    self.tabs.addTab(self.spectroscopy_tab, label)
                continue

            if key == "transient_photometry":
                if tab_enabled(key):
                    self.transient_photometry_tab = TransientPhotometryTab(self.tabs)
                    self.tabs.addTab(self.transient_photometry_tab, label)
                continue

            if key == "catalogues":
                if tab_enabled(key):
                    self.catalogues_tab = CataloguesTab(self.tabs)
                    self.tabs.addTab(self.catalogues_tab, label)
                continue

            if tab_enabled(key):
                self.tabs.addTab(_PlaceholderTab(key, label), label)

        # Relier Night → Nina / Occultations si Night a été monté après (ordre TAB_PLACEHOLDERS OK)
        if self.night_observation_tab is not None:
            if self.nina_control_tab is not None:
                self.nina_control_tab.set_night_observation_tab(self.night_observation_tab)
            if self.occultations_tab is not None:
                self.occultations_tab.set_night_observation_tab(self.night_observation_tab)

    def _configure_window_for_screen(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(1280, 800)
            return
        geo = screen.availableGeometry()
        screen_w, screen_h = geo.width(), geo.height()
        is_small = screen_w <= 1366 or screen_h <= 768
        if is_small:
            self.showMaximized()
        else:
            target_w = min(1920, max(1280, int(screen_w * 0.96)))
            target_h = min(1200, max(800, int(screen_h * 0.92)))
            self.resize(target_w, target_h)
            frame = self.frameGeometry()
            frame.moveCenter(geo.center())
            self.move(frame.topLeft())
        min_w = min(1280, max(960, int(screen_w * 0.70)))
        min_h = min(900, max(640, int(screen_h * 0.70)))
        self.setMinimumSize(min_w, min_h)
