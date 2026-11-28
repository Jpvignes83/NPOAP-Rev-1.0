# -*- coding: utf-8 -*-
"""Accueil Qt (phase 1) — fidèle à gui.home_tab Tk + plot matériel pyqtgraph."""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import config
from config import EQUIPMENT_OBSERVATION, OBSERVATORY
from core.api_key_store import API_KEY_PATH, load_api_key
from gui_qt.api_key_dialog import APIKeyDialog
from gui_qt.helpers.plot_widget import PlotWidget
from gui_qt.theme import (
    ACCENT,
    accent_label_qss,
    caption_label_qss,
    danger_label_qss,
    muted_label_qss,
    version_label_qss,
)
from gui_qt.manual_help import add_manual_help_header


def _read_version_label(base_dir: Path) -> str:
    path = base_dir / "VERSION_BETA.txt"
    if not path.is_file():
        return "NPOAP (version inconnue)"
    try:
        first = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return (first[0].strip() if first else "") or "NPOAP"
    except OSError:
        return "NPOAP (version inconnue)"


class HomeTab(QWidget):
    def __init__(
        self, parent: QWidget | None = None, base_dir: Path | str | None = None
    ) -> None:
        super().__init__(parent)

        if base_dir is None:
            self.base_dir = Path(__file__).resolve().parent.parent
        else:
            self.base_dir = Path(base_dir)

        self.config_file = self.base_dir / "config.json"
        self.config_data: dict = {}
        self.equip_entries: dict[str, QLineEdit] = {}
        self.affiliations: list[dict] = []
        self.bibliography_articles: list[dict] = []
        self._category_expanded: dict[str, bool] = {}
        self._aff_rows: list[QWidget] = []
        self._bib_widgets: list[QWidget] = []

        self.load_config()
        self._build_ui()
        self.load_values()

    # ------------------------------------------------------------------
    # Config
    # ------------------------------------------------------------------
    def load_config(self) -> None:
        eq = EQUIPMENT_OBSERVATION
        self.config_data = {
            "observatory": {
                "name": OBSERVATORY.get("name", ""),
                "latitude": float(
                    OBSERVATORY.get("latitude", OBSERVATORY.get("lat", 0.0))
                ),
                "longitude": float(
                    OBSERVATORY.get("longitude", OBSERVATORY.get("lon", 0.0))
                ),
                "elevation": float(
                    OBSERVATORY.get("elevation", OBSERVATORY.get("elev", 0.0))
                ),
                "timezone": OBSERVATORY.get("timezone", "UTC"),
            },
            "equipment": {
                "telescope_diameter_mm": eq.get("telescope_diameter_mm", ""),
                "focal_length_mm": eq.get("focal_length_mm", ""),
                "sensor_width_mm": eq.get("sensor_width_mm", ""),
                "sensor_height_mm": eq.get("sensor_height_mm", ""),
                "binning": eq.get("binning", 1),
                "pixel_size_um": eq.get("pixel_size_um", ""),
                "camera_gain_e_per_adu": eq.get("camera_gain_e_per_adu"),
                "camera_readnoise_e": eq.get("camera_readnoise_e"),
                "camera_dark_e_per_s": eq.get("camera_dark_e_per_s"),
                "camera_linear_limit_adu": eq.get("camera_linear_limit_adu"),
                "camera_saturation_adu": eq.get("camera_saturation_adu"),
            },
            "astrometry_api_key": "",
            "affiliations": [],
        }

        if self.config_file.exists():
            try:
                import json

                with open(self.config_file, "r", encoding="utf-8") as f:
                    saved_cfg = json.load(f)
                if "observatory" in saved_cfg:
                    self.config_data["observatory"].update(saved_cfg["observatory"])
                if "equipment" in saved_cfg:
                    self.config_data["equipment"].update(saved_cfg["equipment"])
                if "astrometry_api_key" in saved_cfg:
                    self.config_data["astrometry_api_key"] = saved_cfg[
                        "astrometry_api_key"
                    ]
                if "affiliations" in saved_cfg:
                    self.config_data["affiliations"] = saved_cfg["affiliations"]
            except Exception as exc:
                QMessageBox.warning(
                    self, "Config", f"Erreur lecture config.json : {exc}"
                )

        config.refresh_camera_equipment_from_config_json()

    def save_config(self) -> None:
        import json

        obs = self.config_data.get("observatory", {})
        obs["name"] = self.entries["name"].text().strip()
        try:
            lat_str = self.entries["lat"].text().strip().replace(",", ".") or "0"
            lon_str = self.entries["lon"].text().strip().replace(",", ".") or "0"
            elev_str = self.entries["elev"].text().strip().replace(",", ".") or "0"
            obs["latitude"] = float(lat_str)
            obs["longitude"] = float(lon_str)
            obs["elevation"] = float(elev_str)
        except ValueError:
            QMessageBox.critical(
                self,
                "Erreur",
                "Latitude / Longitude / Élévation doivent être numériques.",
            )
            return

        self.config_data["observatory"] = obs

        eq_cfg = self.config_data.get("equipment", {})
        for key in (
            "telescope_diameter_mm",
            "focal_length_mm",
            "sensor_width_mm",
            "sensor_height_mm",
            "pixel_size_um",
        ):
            if key in self.equip_entries:
                val = self.equip_entries[key].text().strip().replace(",", ".")
                eq_cfg[key] = val if val else ""

        binning_str = self.binning_combo.currentText() or "1x1"
        try:
            binning = (
                int(binning_str.split("x")[0]) if "x" in binning_str else 1
            )
            binning = max(1, min(4, binning))
        except (ValueError, TypeError):
            binning = 1
        eq_cfg["binning"] = binning
        self.config_data["equipment"] = eq_cfg
        self.config_data["affiliations"] = self.affiliations

        try:
            config.refresh_onsky_from_config_json()
            onsky_mem = {
                k: v
                for k, v in config.ONSKY_CALIBRATION.items()
                if v is not None and v != {}
            }
            if onsky_mem:
                self.config_data["onsky"] = onsky_mem
            elif "onsky" not in self.config_data and self.config_file.exists():
                with open(self.config_file, "r", encoding="utf-8") as f:
                    prev = json.load(f)
                if isinstance(prev.get("onsky"), dict):
                    self.config_data["onsky"] = prev["onsky"]
        except Exception:
            pass

        try:
            with open(self.config_file, "w", encoding="utf-8") as f:
                json.dump(self.config_data, f, indent=4)

            config.OBSERVATORY = self.config_data["observatory"]
            eq = self.config_data.get("equipment", {})
            try:
                fl = float(eq.get("focal_length_mm") or 0)
                pu_native = float(eq.get("pixel_size_um") or 0)
                binning = int(eq.get("binning", 1))
                binning = max(1, min(4, binning))
                pu = pu_native * binning
                config.EQUIPMENT_OBSERVATION["focal_length_mm"] = fl
                config.EQUIPMENT_OBSERVATION["pixel_size_um"] = pu
                if fl > 0 and pu > 0:
                    config.EQUIPMENT_OBSERVATION["pixel_scale_arcsec"] = (
                        206.265 * pu / fl
                    )
                for k in (
                    "telescope_diameter_mm",
                    "sensor_width_mm",
                    "sensor_height_mm",
                ):
                    v = eq.get(k, "")
                    try:
                        config.EQUIPMENT_OBSERVATION[k] = (
                            float(v)
                            if (v and str(v).strip())
                            else EQUIPMENT_OBSERVATION.get(k, 0)
                        )
                    except (ValueError, TypeError):
                        config.EQUIPMENT_OBSERVATION[k] = EQUIPMENT_OBSERVATION.get(
                            k, 0
                        )
            except (ValueError, TypeError):
                pass

            config.AFFILIATIONS = self.config_data.get("affiliations", [])
            importlib.reload(config)
            config.refresh_camera_equipment_from_config_json()
            QMessageBox.information(self, "Succès", "Configuration sauvegardée.")
        except Exception as exc:
            QMessageBox.critical(
                self, "Erreur", f"Impossible de sauvegarder : {exc}"
            )

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(6)

        add_manual_help_header(root, "2-accueil", self)

        version = QLabel(_read_version_label(self.base_dir))
        version.setStyleSheet(version_label_qss())
        root.addWidget(version)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_left_column())
        splitter.addWidget(self._build_right_column())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, stretch=1)

    def _build_left_column(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        left = QWidget()
        layout = QVBoxLayout(left)
        layout.setSpacing(8)

        title = QLabel("Observatoire")
        title.setFont(QFont("", 12, QFont.Weight.Bold))
        layout.addWidget(title)

        form = QFormLayout()
        self.entries: dict[str, QLineEdit] = {}
        for label, key in (
            ("Nom", "name"),
            ("Latitude (°)", "lat"),
            ("Longitude (°)", "lon"),
            ("Élévation (m)", "elev"),
        ):
            entry = QLineEdit()
            entry.setMinimumWidth(160)
            form.addRow(label + ":", entry)
            self.entries[key] = entry
        layout.addLayout(form)

        equip_box = QGroupBox("Configuration du matériel")
        equip_form = QFormLayout(equip_box)
        for label, key in (
            ("Diamètre télescope (mm)", "telescope_diameter_mm"),
            ("Longueur focale (mm)", "focal_length_mm"),
            ("Largeur capteur (mm)", "sensor_width_mm"),
            ("Hauteur capteur (mm)", "sensor_height_mm"),
        ):
            e = QLineEdit()
            e.setMaximumWidth(120)
            e.textChanged.connect(self._on_equipment_changed)
            equip_form.addRow(label + ":", e)
            self.equip_entries[key] = e

        self.binning_combo = QComboBox()
        self.binning_combo.addItems(["1x1", "2x2", "3x3", "4x4"])
        self.binning_combo.setCurrentText("1x1")
        self.binning_combo.currentTextChanged.connect(self._on_equipment_changed)
        equip_form.addRow("Binning:", self.binning_combo)

        e_pixel = QLineEdit()
        e_pixel.setMaximumWidth(120)
        e_pixel.textChanged.connect(self._on_equipment_changed)
        equip_form.addRow("Taille pixel (µm):", e_pixel)
        self.equip_entries["pixel_size_um"] = e_pixel

        self.fov_label = QLabel("— ° × — °")
        self.fov_label.setStyleSheet(muted_label_qss())
        equip_form.addRow("Champ de vue (calculé):", self.fov_label)

        self.pixel_scale_label = QLabel("—")
        self.pixel_scale_label.setStyleSheet(muted_label_qss())
        equip_form.addRow("Échelle pixel (″/px):", self.pixel_scale_label)

        self.camera_calib_label = QLabel("—")
        self.camera_calib_label.setStyleSheet(muted_label_qss())
        self.camera_calib_label.setWordWrap(True)
        equip_form.addRow("Calibration caméra:", self.camera_calib_label)
        layout.addWidget(equip_box)

        api_title = QLabel("Clé API Astrometry.net")
        api_title.setFont(QFont("", 12, QFont.Weight.Bold))
        layout.addWidget(api_title)

        self.api_entry = QLineEdit()
        self.api_entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_entry.setReadOnly(True)
        layout.addWidget(self.api_entry)

        api_btns = QHBoxLayout()
        btn_set = QPushButton("Générer/modifier")
        btn_set.clicked.connect(self.set_api_key)
        api_btns.addWidget(btn_set)
        btn_verify = QPushButton("Voir / vérifier")
        btn_verify.clicked.connect(self.verify_api_key_view)
        api_btns.addWidget(btn_verify)
        api_btns.addStretch(1)
        layout.addLayout(api_btns)

        aff_title = QLabel("Affiliations")
        aff_title.setFont(QFont("", 12, QFont.Weight.Bold))
        layout.addWidget(aff_title)

        self.aff_list = QVBoxLayout()
        aff_container = QWidget()
        aff_container.setLayout(self.aff_list)
        aff_scroll = QScrollArea()
        aff_scroll.setWidgetResizable(True)
        aff_scroll.setMinimumHeight(120)
        aff_scroll.setMaximumHeight(180)
        aff_scroll.setWidget(aff_container)
        self._aff_container = aff_container
        layout.addWidget(aff_scroll)

        add_aff = QHBoxLayout()
        add_aff.addWidget(QLabel("Nouvelle affiliation:"))
        self.new_aff_entry = QLineEdit()
        add_aff.addWidget(self.new_aff_entry, stretch=1)
        btn_add = QPushButton("Ajouter")
        btn_add.clicked.connect(self.add_affiliation)
        add_aff.addWidget(btn_add)
        layout.addLayout(add_aff)

        btns = QHBoxLayout()
        btn_save = QPushButton("Sauvegarder")
        btn_save.setProperty("primary", True)
        btn_save.clicked.connect(self.save_config)
        btns.addWidget(btn_save)
        btn_quit = QPushButton("Quitter")
        btn_quit.clicked.connect(self.quit_app)
        btns.addWidget(btn_quit)
        btns.addStretch(1)
        layout.addLayout(btns)
        layout.addStretch(1)

        scroll.setWidget(left)
        return scroll

    def _build_right_column(self) -> QWidget:
        right = QWidget()
        layout = QVBoxLayout(right)
        layout.setSpacing(8)

        bib_title = QLabel("Bibliographie")
        bib_title.setFont(QFont("", 12, QFont.Weight.Bold))
        layout.addWidget(bib_title)

        bib_actions = QHBoxLayout()
        btn_open_bib = QPushButton("Ouvrir le répertoire Bibliographie")
        btn_open_bib.clicked.connect(self.open_bibliography_folder)
        bib_actions.addWidget(btn_open_bib, stretch=1)
        btn_refresh = QPushButton("Rafraîchir")
        btn_refresh.clicked.connect(self.scan_bibliography)
        bib_actions.addWidget(btn_refresh)
        layout.addLayout(bib_actions)

        layout.addWidget(QLabel("Articles disponibles:"))

        self.bib_list = QVBoxLayout()
        bib_container = QWidget()
        bib_container.setLayout(self.bib_list)
        bib_scroll = QScrollArea()
        bib_scroll.setWidgetResizable(True)
        bib_scroll.setWidget(bib_container)
        bib_scroll.setMinimumHeight(200)
        self._bib_container = bib_container
        layout.addWidget(bib_scroll, stretch=2)

        plot_box = QGroupBox("Échelle pixel vs focale (matériel actuel)")
        plot_layout = QVBoxLayout(plot_box)
        self.equip_plot = PlotWidget(
            self, title="Échelle (″/px) en fonction de la focale"
        )
        self.equip_plot.setMinimumHeight(180)
        self.equip_plot.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.equip_plot.plot.setLabel("bottom", "Focale", units="mm")
        self.equip_plot.plot.setLabel("left", "Échelle", units="″/px")
        plot_layout.addWidget(self.equip_plot)
        self.plot_caption = QLabel("")
        self.plot_caption.setStyleSheet(caption_label_qss())
        self.plot_caption.setWordWrap(True)
        plot_layout.addWidget(self.plot_caption)
        layout.addWidget(plot_box, stretch=1)

        return right

    # ------------------------------------------------------------------
    # Calculs matériel + plot
    # ------------------------------------------------------------------
    def _equip_float(self, key: str) -> float:
        try:
            w = self.equip_entries.get(key)
            s = (w.text() if w else "").strip().replace(",", ".") or "0"
            return float(s)
        except (ValueError, TypeError, AttributeError):
            return 0.0

    def _current_binning(self) -> int:
        binning_str = self.binning_combo.currentText() or "1x1"
        try:
            binning = int(binning_str.split("x")[0]) if "x" in binning_str else 1
            return max(1, min(4, binning))
        except (ValueError, TypeError):
            return 1

    def _on_equipment_changed(self, *_args) -> None:
        self._update_equipment_computed()
        self._update_equipment_plot()

    def _update_equipment_computed(self) -> None:
        fl = self._equip_float("focal_length_mm")
        sw = self._equip_float("sensor_width_mm")
        sh = self._equip_float("sensor_height_mm")
        pu = self._equip_float("pixel_size_um")
        binning = self._current_binning()
        pu_effective = pu * binning
        deg_per_rad = 57.29577951308232

        if fl > 0:
            fov_w = (sw / fl) * deg_per_rad if sw > 0 else 0.0
            fov_h = (sh / fl) * deg_per_rad if sh > 0 else 0.0
            self.fov_label.setText(
                f"{fov_w:.4f}° × {fov_h:.4f}°" if (sw and sh) else "— ° × — °"
            )
            if pu_effective > 0:
                scale = 206.265 * pu_effective / fl
                self.pixel_scale_label.setText(f"{scale:.4f} ″/px")
            else:
                self.pixel_scale_label.setText("—")
        else:
            self.fov_label.setText("— ° × — °")
            self.pixel_scale_label.setText("—")

    def _update_equipment_plot(self) -> None:
        pu = self._equip_float("pixel_size_um")
        binning = self._current_binning()
        pu_eff = pu * binning
        fl_cur = self._equip_float("focal_length_mm")
        sw = self._equip_float("sensor_width_mm")
        sh = self._equip_float("sensor_height_mm")

        if pu_eff <= 0:
            self.equip_plot.clear()
            self.plot_caption.setText(
                "Renseignez taille de pixel (et binning) pour afficher la courbe."
            )
            return

        # Courbe utile : échelle pixel vs focale autour de la focale courante
        fl_center = fl_cur if fl_cur > 0 else 1000.0
        fl_min = max(50.0, fl_center * 0.4)
        fl_max = max(fl_min + 50.0, fl_center * 1.8)
        x = np.linspace(fl_min, fl_max, 120)
        y = 206.265 * pu_eff / x
        self.equip_plot.set_data(x, y)

        # Point de fonctionnement actuel
        if fl_cur > 0:
            scale_cur = 206.265 * pu_eff / fl_cur
            self.equip_plot.plot.plot(
                [fl_cur],
                [scale_cur],
                pen=None,
                symbol="o",
                symbolSize=10,
                symbolBrush=ACCENT,
            )
            deg_per_rad = 57.29577951308232
            if sw > 0 and sh > 0:
                fov_w = (sw / fl_cur) * deg_per_rad
                fov_h = (sh / fl_cur) * deg_per_rad
                self.plot_caption.setText(
                    f"Point ambre : focale actuelle {fl_cur:.0f} mm → "
                    f"{scale_cur:.3f} ″/px · FOV {fov_w:.3f}° × {fov_h:.3f}° "
                    f"(binning {binning}×{binning})."
                )
            else:
                self.plot_caption.setText(
                    f"Point ambre : focale actuelle {fl_cur:.0f} mm → "
                    f"{scale_cur:.3f} ″/px (binning {binning}×{binning})."
                )
        else:
            self.plot_caption.setText(
                "Courbe pour la taille de pixel effective ; "
                "saisissez la focale pour marquer le point de fonctionnement."
            )

    def _refresh_camera_calib_label(self) -> None:
        config.refresh_camera_equipment_from_config_json()
        config.refresh_onsky_from_config_json()
        eq = config.EQUIPMENT_OBSERVATION
        parts: list[str] = []
        g = eq.get("camera_gain_e_per_adu")
        rn = eq.get("camera_readnoise_e")
        dark = eq.get("camera_dark_e_per_s")
        lin = eq.get("camera_linear_limit_adu")
        sat = eq.get("camera_saturation_adu")
        if g is not None:
            parts.append(f"gain {float(g):.4g} e-/ADU")
        if rn is not None:
            parts.append(f"RN {float(rn):.3g} e-")
        if dark is not None:
            parts.append(f"dark {float(dark):.3g} e-/s")
        if lin is not None:
            parts.append(f"lin≤{float(lin):.0f} ADU")
        if sat is not None:
            parts.append(f"sat {float(sat):.0f} ADU")
        onsky = config.ONSKY_CALIBRATION
        if onsky.get("zero_point") is not None:
            parts.append(f"ZP {float(onsky['zero_point']):.3g}")
        if onsky.get("extinction_k") is not None:
            parts.append(f"k {float(onsky['extinction_k']):.3g}")
        if onsky.get("seeing_fwhm_arcsec") is not None:
            parts.append(f"seeing {float(onsky['seeing_fwhm_arcsec']):.2g}\"")
        text = " · ".join(parts) if parts else "Non défini (PTC / config.json)"
        self.camera_calib_label.setText(text)

    def load_values(self) -> None:
        obs = self.config_data.get("observatory", {})
        self.entries["name"].setText(str(obs.get("name", "")))
        self.entries["lat"].setText(str(obs.get("latitude", 0.0)))
        self.entries["lon"].setText(str(obs.get("longitude", 0.0)))
        self.entries["elev"].setText(str(obs.get("elevation", 0.0)))

        key = self.config_data.get("astrometry_api_key", "") or ""
        file_key = load_api_key() or ""
        display_src = file_key or key
        if display_src:
            self.api_entry.setText(display_src[:10] + "...")
        else:
            self.api_entry.clear()

        eq = self.config_data.get("equipment", {})
        for key_e, entry in self.equip_entries.items():
            val = eq.get(key_e, "")
            entry.blockSignals(True)
            entry.setText(str(val) if val not in (None, "") else "")
            entry.blockSignals(False)

        b = eq.get("binning", 1)
        try:
            b = max(1, min(4, int(b)))
        except (ValueError, TypeError):
            b = 1
        self.binning_combo.blockSignals(True)
        self.binning_combo.setCurrentText(f"{b}x{b}")
        self.binning_combo.blockSignals(False)

        self._update_equipment_computed()
        self._refresh_camera_calib_label()
        self._update_equipment_plot()

        self.affiliations = list(self.config_data.get("affiliations", []))
        self.refresh_affiliations_display()
        self.scan_bibliography()

    # ------------------------------------------------------------------
    # Clé API
    # ------------------------------------------------------------------
    def set_api_key(self) -> None:
        dialog = APIKeyDialog(self)
        if dialog.exec() and dialog.api_key:
            self.config_data["astrometry_api_key"] = dialog.api_key
            self.api_entry.setText(dialog.api_key[:10] + "...")
            self.save_config()

    def verify_api_key_view(self) -> None:
        raw = ""
        source = "(aucune)"
        err_read = None
        if API_KEY_PATH.exists():
            try:
                raw = API_KEY_PATH.read_text(encoding="utf-8")
                if raw.strip():
                    source = str(API_KEY_PATH)
                else:
                    raw = ""
            except OSError as exc:
                err_read = str(exc)
                raw = ""
        if not raw.strip():
            raw = self.config_data.get("astrometry_api_key", "") or ""
            source = str(self.config_file) if raw.strip() else source

        win = QDialog(self)
        win.setWindowTitle("Clé API Astrometry.net — contenu enregistré")
        win.resize(520, 360)
        layout = QVBoxLayout(win)

        layout.addWidget(QLabel(f"Source : {source}"))
        if err_read:
            warn = QLabel(f"Lecture fichier clé : {err_read}")
            warn.setStyleSheet(danger_label_qss())
            layout.addWidget(warn)

        layout.addWidget(QLabel("Texte enregistré (tel quel) :"))
        txt = QTextEdit()
        txt.setReadOnly(True)
        txt.setFont(QFont("Consolas", 10))
        txt.setPlainText(raw if raw else "(vide)")
        layout.addWidget(txt, stretch=1)

        n = len(raw)
        nstrip = len(raw.strip())
        ascii_ok = raw.isascii() if raw else True
        extra_ws = (raw != raw.strip()) if raw else False
        layout.addWidget(QLabel(f"Longueur (caractères) : {n}"))
        layout.addWidget(QLabel(f"Longueur après strip() : {nstrip}"))
        layout.addWidget(
            QLabel(f"ASCII uniquement : {'oui' if ascii_ok else 'non'}")
        )
        layout.addWidget(
            QLabel(
                "Espaces / retours en tête ou fin : "
                f"{'oui (à nettoyer)' if extra_ws else 'non'}"
            )
        )

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(win.accept)
        close_row.addWidget(btn_close)
        layout.addLayout(close_row)
        win.exec()

    # ------------------------------------------------------------------
    # Affiliations
    # ------------------------------------------------------------------
    def add_affiliation(self) -> None:
        text = self.new_aff_entry.text().strip()
        if not text:
            QMessageBox.warning(self, "Attention", "Veuillez entrer une affiliation.")
            return
        if any(aff.get("text", "") == text for aff in self.affiliations):
            QMessageBox.warning(self, "Attention", "Cette affiliation existe déjà.")
            return
        self.affiliations.append({"text": text, "selected": False})
        self.new_aff_entry.clear()
        self.refresh_affiliations_display()

    def remove_affiliation(self, index: int) -> None:
        if 0 <= index < len(self.affiliations):
            self.affiliations.pop(index)
            self.refresh_affiliations_display()

    def toggle_affiliation_selection(self, index: int) -> None:
        if 0 <= index < len(self.affiliations):
            for i, aff in enumerate(self.affiliations):
                aff["selected"] = i == index
            self.refresh_affiliations_display()

    def refresh_affiliations_display(self) -> None:
        while self.aff_list.count():
            item = self.aff_list.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        for i, aff in enumerate(self.affiliations):
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(2, 2, 2, 2)
            cb = QCheckBox()
            cb.setChecked(bool(aff.get("selected", False)))
            cb.clicked.connect(
                lambda _checked=False, idx=i: self.toggle_affiliation_selection(idx)
            )
            row_layout.addWidget(cb)
            row_layout.addWidget(QLabel(aff.get("text", "")), stretch=1)
            btn = QPushButton("✕")
            btn.setFixedWidth(28)
            btn.clicked.connect(lambda _=False, idx=i: self.remove_affiliation(idx))
            row_layout.addWidget(btn)
            self.aff_list.addWidget(row)

        self.aff_list.addStretch(1)

    def get_selected_affiliation(self) -> str | None:
        for aff in self.affiliations:
            if aff.get("selected", False):
                return aff.get("text", "")
        return None

    # ------------------------------------------------------------------
    # Bibliographie
    # ------------------------------------------------------------------
    def open_bibliography_folder(self) -> None:
        bib_dir = self.base_dir / "Bibliographie"
        if bib_dir.exists():
            try:
                if os.name == "nt":
                    os.startfile(str(bib_dir))  # type: ignore[attr-defined]
                else:
                    import subprocess

                    opener = "xdg-open" if sys.platform.startswith("linux") else "open"
                    subprocess.Popen([opener, str(bib_dir)])
            except Exception as exc:
                QMessageBox.critical(
                    self, "Erreur", f"Impossible d'ouvrir le répertoire : {exc}"
                )
        else:
            QMessageBox.warning(
                self,
                "Attention",
                f"Le répertoire Bibliographie n'existe pas : {bib_dir}",
            )

    def scan_bibliography(self) -> None:
        bib_dir = self.base_dir / "Bibliographie"
        self.bibliography_articles = []
        if bib_dir.exists():
            for pdf_file in bib_dir.rglob("*.pdf"):
                rel_path = pdf_file.relative_to(bib_dir)
                category = (
                    rel_path.parent.name if rel_path.parent != Path(".") else "Racine"
                )
                self.bibliography_articles.append(
                    {
                        "name": pdf_file.stem,
                        "category": category,
                        "path": str(pdf_file),
                        "selected": False,
                    }
                )
            self.bibliography_articles.sort(
                key=lambda x: (x["category"], x["name"])
            )
        self.refresh_bibliography_display()

    def refresh_bibliography_display(self) -> None:
        while self.bib_list.count():
            item = self.bib_list.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not self.bibliography_articles:
            empty = QLabel(
                "Aucun article PDF trouvé dans le répertoire Bibliographie."
            )
            empty.setStyleSheet(muted_label_qss())
            self.bib_list.addWidget(empty)
            self.bib_list.addStretch(1)
            return

        articles_by_category: dict[str, list[tuple[int, dict]]] = {}
        for article_idx, article in enumerate(self.bibliography_articles):
            category = article["category"]
            articles_by_category.setdefault(category, []).append(
                (article_idx, article)
            )

        for category in sorted(articles_by_category.keys()):
            items = articles_by_category[category]
            is_expanded = self._category_expanded.get(category, False)

            header = QWidget()
            header_layout = QHBoxLayout(header)
            header_layout.setContentsMargins(0, 2, 0, 2)
            expand_btn = QToolButton()
            expand_btn.setText("▼" if is_expanded else "▶")
            expand_btn.clicked.connect(
                lambda _=False, cat=category: self.toggle_category(cat)
            )
            header_layout.addWidget(expand_btn)
            cat_label = QLabel(
                f"{category} ({len(items)} "
                f"article{'s' if len(items) > 1 else ''})"
            )
            cat_label.setStyleSheet(accent_label_qss())
            header_layout.addWidget(cat_label)
            header_layout.addStretch(1)
            self.bib_list.addWidget(header)

            content = QWidget()
            content_layout = QVBoxLayout(content)
            content_layout.setContentsMargins(20, 0, 0, 0)
            for article_idx, article in items:
                row = QWidget()
                row_l = QHBoxLayout(row)
                row_l.setContentsMargins(2, 1, 2, 1)
                cb = QCheckBox()
                cb.setChecked(bool(article.get("selected", False)))
                cb.clicked.connect(
                    lambda _c=False, idx=article_idx: self.toggle_article_selection(
                        idx
                    )
                )
                row_l.addWidget(cb)
                name = article["name"]
                if len(name) > 55:
                    name = name[:52] + "..."
                name_lbl = QLabel(name)
                name_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
                name_lbl.mouseDoubleClickEvent = (  # type: ignore[method-assign]
                    lambda _ev, path=article["path"]: self.open_pdf(path)
                )
                row_l.addWidget(name_lbl, stretch=1)
                btn_open = QPushButton("PDF")
                btn_open.setFixedWidth(40)
                btn_open.clicked.connect(
                    lambda _=False, path=article["path"]: self.open_pdf(path)
                )
                row_l.addWidget(btn_open)
                content_layout.addWidget(row)

            content.setVisible(is_expanded)
            content.setProperty("bib_category", category)
            self.bib_list.addWidget(content)

        self.bib_list.addStretch(1)

    def toggle_category(self, category: str) -> None:
        self._category_expanded[category] = not self._category_expanded.get(
            category, False
        )
        self.refresh_bibliography_display()

    def toggle_article_selection(self, article_index: int) -> None:
        if 0 <= article_index < len(self.bibliography_articles):
            art = self.bibliography_articles[article_index]
            art["selected"] = not art.get("selected", False)
            self.refresh_bibliography_display()

    def open_pdf(self, pdf_path: str) -> None:
        try:
            if os.name == "nt":
                os.startfile(pdf_path)  # type: ignore[attr-defined]
            else:
                import subprocess

                opener = "xdg-open" if sys.platform.startswith("linux") else "open"
                subprocess.Popen([opener, pdf_path])
        except Exception as exc:
            QMessageBox.critical(
                self, "Erreur", f"Impossible d'ouvrir le fichier PDF : {exc}"
            )

    def get_selected_articles(self) -> list[dict]:
        return [
            art
            for art in self.bibliography_articles
            if art.get("selected", False)
        ]

    # ------------------------------------------------------------------
    # Quitter
    # ------------------------------------------------------------------
    def quit_app(self) -> None:
        reply = QMessageBox.question(
            self,
            "Quitter",
            "Voulez-vous quitter NPOAP ?",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Ok:
            app = QApplication.instance()
            if app is not None:
                app.quit()
