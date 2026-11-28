# -*- coding: utf-8 -*-
"""Observation de la Nuit Qt (phase 6b) — catalogues MPC/NASA/AAVSO/COLIBRI + altitude.

Conserve l'API SORA/NINA de la phase 6a. Pas de Tk embarqué.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import pyqtgraph as pg
import pytz
from astropy import units as u
from astropy.coordinates import EarthLocation
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import config
from config import OBSERVATORY
from gui_qt.helpers.filedialog import get_existing_directory
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.night_observation.catalogs import (
    ASTRO_COLIBRI_AVAILABLE,
    EXOPLANET_PROVIDER_ETD,
    EXOPLANET_PROVIDER_EXOCLOCK,
    EXOPLANET_PROVIDER_NASA,
    NightCatalogEngine,
    download_aavso_index,
    download_mpc_catalogs,
    moon_phase_french_name_and_illumination,
)

try:
    from core.glade_alert_targets import transient_details_to_glade_export
except Exception:
    transient_details_to_glade_export = None
from gui_qt.night_observation.models import (
    EphemerisObject,
    NightEphemerides,
    parse_icrs_sexagesimal_to_deg,
)
from gui_qt.theme import (
    accent_pen,
    muted_label_qss,
    muted_pen,
    secondary_pen,
    style_plot_widget,
)

logger = logging.getLogger(__name__)

_OBJ_TYPES = (
    ("asteroid", "Astéroïde"),
    ("comet", "Comète"),
    ("exoplanet", "Exoplanète"),
    ("eclipsing_binary", "Binaire à éclipses"),
    ("transient", "Transitoire"),
    ("manual", "Manuel"),
)


class NightObservationTab(QWidget):
    """Onglet Observation de la Nuit (Qt — phase 6b)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        logger.info("Initialisation NightObservationTab Qt (phase 6b)")
        self.location: EarthLocation | None = None
        self.timezone_str = "UTC"
        self._load_observatory_config()

        self.npoap_dir = Path.home() / ".npoap"
        try:
            self.npoap_dir.mkdir(exist_ok=True)
        except Exception:
            pass

        self.mpc_dir = self.npoap_dir / "mpc"
        self.aavso_dir = self.npoap_dir / "aavso"
        self.objects: list[EphemerisObject] = []
        self.filtered_objects: list[EphemerisObject] = []
        self.selected_objects: dict[str, bool] = {}
        self.obs_date: datetime | None = None
        self.start_time: datetime | None = None
        self.end_time: datetime | None = None
        self.night_eph: NightEphemerides | None = None
        self.local_tz = None
        self.sunset_local = None
        self.sunrise_local = None
        self.astro_dusk_local = None
        self.astro_dawn_local = None
        self._plot_curves: list = []
        self._worker_refs: list = []
        self._busy = False

        self._build_ui()
        self._refresh_catalog_status()

    def _engine(self) -> NightCatalogEngine:
        assert self.location is not None
        return NightCatalogEngine(
            self.location, self.timezone_str, self.mpc_dir, self.aavso_dir
        )

    def _load_observatory_config(self) -> None:
        try:
            lat = float(OBSERVATORY.get("lat", OBSERVATORY.get("latitude", 0.0)))
            lon = float(OBSERVATORY.get("lon", OBSERVATORY.get("longitude", 0.0)))
            elev = float(OBSERVATORY.get("elev", OBSERVATORY.get("elevation", 0.0)))
            timezone_name = str(OBSERVATORY.get("timezone", "America/Santiago") or "UTC")
            self.location = EarthLocation(
                lat=lat * u.deg, lon=lon * u.deg, height=elev * u.m
            )
            if "Santiago" in timezone_name or "Chili" in timezone_name:
                self.timezone_str = "America/Santiago"
            else:
                self.timezone_str = timezone_name if "/" in timezone_name else "UTC"
        except Exception as exc:
            logger.error("Observatoire : %s", exc, exc_info=True)
            self.location = EarthLocation(lat=0 * u.deg, lon=0 * u.deg, height=0 * u.m)
            self.timezone_str = "UTC"

    def _night_eph(self) -> NightEphemerides:
        assert self.location is not None
        return NightEphemerides(
            latitude=float(self.location.lat.deg),
            longitude=float(self.location.lon.deg),
            elevation=float(self.location.height.to(u.m).value),
        )

    # ----- UI -----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "12-observation-de-la-nuit", self)

        note = QLabel(
            "Phase 6b : catalogues MPC / NASA / AAVSO / Astro-COLIBRI, filtre Lune 50°, "
            "saisie manuelle, altitude, export SORA/NINA."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        root.addWidget(note)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left = QWidget()
        left_l = QVBoxLayout(left)
        left_l.setContentsMargins(0, 0, 4, 0)
        left_scroll.setWidget(left)

        # Catalogues
        cat = QGroupBox("1. Catalogues")
        cf = QVBoxLayout(cat)
        row_mpc = QHBoxLayout()
        self.mpc_dir_edit = QLineEdit(str(self.mpc_dir))
        btn_mpc_browse = QPushButton("…")
        btn_mpc_browse.setMaximumWidth(32)
        btn_mpc_browse.clicked.connect(self._browse_mpc_dir)
        btn_mpc_dl = QPushButton("Télécharger MPC")
        btn_mpc_dl.clicked.connect(self._download_mpc)
        self.mpc_status = QLabel("—")
        self.mpc_status.setStyleSheet(muted_label_qss())
        row_mpc.addWidget(QLabel("MPC"))
        row_mpc.addWidget(self.mpc_dir_edit, 1)
        row_mpc.addWidget(btn_mpc_browse)
        row_mpc.addWidget(btn_mpc_dl)
        cf.addLayout(row_mpc)
        cf.addWidget(self.mpc_status)

        row_aav = QHBoxLayout()
        self.aavso_dir_edit = QLineEdit(str(self.aavso_dir))
        btn_aav_browse = QPushButton("…")
        btn_aav_browse.setMaximumWidth(32)
        btn_aav_browse.clicked.connect(self._browse_aavso_dir)
        btn_aav_dl = QPushButton("Télécharger AAVSO")
        btn_aav_dl.clicked.connect(self._download_aavso)
        self.aavso_status = QLabel("—")
        self.aavso_status.setStyleSheet(muted_label_qss())
        row_aav.addWidget(QLabel("AAVSO/NASA"))
        row_aav.addWidget(self.aavso_dir_edit, 1)
        row_aav.addWidget(btn_aav_browse)
        row_aav.addWidget(btn_aav_dl)
        cf.addLayout(row_aav)
        cf.addWidget(self.aavso_status)
        row_nasa = QHBoxLayout()
        btn_nasa_dl = QPushButton("Télécharger NASA TAP (transits filtrés)")
        btn_nasa_dl.clicked.connect(self._download_nasa)
        self.nasa_status = QLabel("—")
        self.nasa_status.setStyleSheet(muted_label_qss())
        row_nasa.addWidget(btn_nasa_dl)
        row_nasa.addWidget(self.nasa_status, 1)
        cf.addLayout(row_nasa)
        left_l.addWidget(cat)

        # Paramètres
        params = QGroupBox("2. Paramètres")
        pf = QFormLayout(params)
        self.date_edit = QLineEdit(datetime.now().strftime("%Y-%m-%d"))
        self.date_edit.setPlaceholderText("AAAA-MM-JJ")
        pf.addRow("Date d'observation", self.date_edit)
        self.use_interval = QCheckBox("Intervalle")
        self.date_end_edit = QLineEdit()
        self.date_end_edit.setEnabled(False)
        self.date_end_edit.setPlaceholderText("AAAA-MM-JJ fin")
        self.use_interval.toggled.connect(self._toggle_interval)
        row_int = QHBoxLayout()
        row_int.addWidget(self.use_interval)
        row_int.addWidget(self.date_end_edit, 1)
        btn_today = QPushButton("Aujourd'hui")
        btn_today.clicked.connect(self.set_today)
        row_int.addWidget(btn_today)
        pf.addRow("Plage", row_int)

        types_row = QHBoxLayout()
        self.chk_asteroids = QCheckBox("Astéroïdes")
        self.chk_comets = QCheckBox("Comètes")
        self.chk_exo = QCheckBox("Exoplanètes")
        self.chk_eb = QCheckBox("Binaires à éclipses")
        self.chk_asteroids.setChecked(True)
        for w in (self.chk_asteroids, self.chk_comets, self.chk_exo, self.chk_eb):
            types_row.addWidget(w)
        pf.addRow("Types", types_row)

        site = str(OBSERVATORY.get("name", "Site") or "Site")
        lat = float(OBSERVATORY.get("lat", OBSERVATORY.get("latitude", 0.0)))
        lon = float(OBSERVATORY.get("lon", OBSERVATORY.get("longitude", 0.0)))
        elev = float(OBSERVATORY.get("elev", OBSERVATORY.get("elevation", 0.0)))
        site_lbl = QLabel(f"{site} — lat {lat:.4f}°, lon {lon:.4f}°, alt {elev:.0f} m")
        site_lbl.setStyleSheet(muted_label_qss())
        pf.addRow("Site", site_lbl)
        left_l.addWidget(params)

        # COLIBRI
        col = QGroupBox("Transitoires (Astro-COLIBRI)")
        cl = QFormLayout(col)
        self.colibri_uid = QLineEdit(str(getattr(config, "ASTRO_COLIBRI_UID", "") or ""))
        cl.addRow("UID", self.colibri_uid)
        btn_save_uid = QPushButton("Enregistrer UID dans config")
        btn_save_uid.clicked.connect(self._save_colibri_uid)
        cl.addRow(btn_save_uid)
        self.colibri_start = QLineEdit()
        self.colibri_start.setPlaceholderText("AAAA-MM-JJ (défaut = date obs.)")
        self.colibri_end = QLineEdit()
        self.colibri_end.setPlaceholderText("AAAA-MM-JJ fin")
        cl.addRow("Début", self.colibri_start)
        cl.addRow("Fin", self.colibri_end)
        btn_col = QPushButton("Rechercher COLIBRI → Objets observables")
        btn_col.clicked.connect(self._search_colibri)
        if not ASTRO_COLIBRI_AVAILABLE:
            btn_col.setEnabled(False)
            btn_col.setToolTip("core.astro_colibri_client indisponible")
        cl.addRow(btn_col)
        left_l.addWidget(col)

        # Manuel
        add_box = QGroupBox("Ajouter un objet (manuel)")
        af = QFormLayout(add_box)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("ex. 136199 ou WASP-12b")
        af.addRow("Nom / désignation", self.name_edit)
        self.type_combo = QComboBox()
        for key, label in _OBJ_TYPES:
            self.type_combo.addItem(label, key)
        af.addRow("Type", self.type_combo)
        self.ra_edit = QLineEdit()
        self.ra_edit.setPlaceholderText("RA degrés (ou heures si < 24)")
        self.dec_edit = QLineEdit()
        self.dec_edit.setPlaceholderText("Dec degrés")
        af.addRow("RA", self.ra_edit)
        af.addRow("Dec", self.dec_edit)
        sex = QHBoxLayout()
        self.ra_h = QLineEdit()
        self.ra_h.setPlaceholderText("h")
        self.ra_h.setMaximumWidth(48)
        self.ra_m = QLineEdit()
        self.ra_m.setPlaceholderText("m")
        self.ra_m.setMaximumWidth(48)
        self.ra_s = QLineEdit()
        self.ra_s.setPlaceholderText("s")
        self.ra_s.setMaximumWidth(56)
        self.dec_d = QLineEdit()
        self.dec_d.setPlaceholderText("°")
        self.dec_d.setMaximumWidth(48)
        self.dec_m = QLineEdit()
        self.dec_m.setPlaceholderText("′")
        self.dec_m.setMaximumWidth(48)
        self.dec_s = QLineEdit()
        self.dec_s.setPlaceholderText("″")
        self.dec_s.setMaximumWidth(56)
        self.dec_south = QCheckBox("Sud")
        for w in (self.ra_h, self.ra_m, self.ra_s, self.dec_d, self.dec_m, self.dec_s):
            sex.addWidget(w)
        sex.addWidget(self.dec_south)
        af.addRow("ICRS sexagésimal", sex)
        self.mag_edit = QLineEdit()
        self.mag_edit.setPlaceholderText("optionnel")
        af.addRow("Mag", self.mag_edit)
        btn_add = QPushButton("Ajouter à la liste")
        btn_add.clicked.connect(self._add_manual_object)
        af.addRow(btn_add)
        left_l.addWidget(add_box)

        actions = QHBoxLayout()
        self.btn_calc = QPushButton("Calculer les éphémérides")
        self.btn_calc.clicked.connect(self.calculate_ephemerides)
        actions.addWidget(self.btn_calc)
        btn_reset = QPushButton("Réinitialiser")
        btn_reset.clicked.connect(self.reset_observable_objects_view)
        actions.addWidget(btn_reset)
        btn_nina = QPushButton("Exporter JSON NINA")
        btn_nina.clicked.connect(self.export_nina_json)
        actions.addWidget(btn_nina)
        left_l.addLayout(actions)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet(muted_label_qss())
        left_l.addWidget(self.status_lbl)

        list_box = QGroupBox("Objets observables")
        ll = QVBoxLayout(list_box)
        sel_row = QHBoxLayout()
        btn_all = QPushButton("Tout cocher")
        btn_all.clicked.connect(lambda: self._set_all_selected(True))
        btn_none = QPushButton("Tout décocher")
        btn_none.clicked.connect(lambda: self._set_all_selected(False))
        sel_row.addWidget(btn_all)
        sel_row.addWidget(btn_none)
        sel_row.addStretch(1)
        ll.addLayout(sel_row)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["☑", "Nom", "Type", "Mag", "Coordonnées", "Alt. max"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 40)
        self.table.cellChanged.connect(self._on_cell_changed)
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)
        tip = QLabel("Double-clic sur une ligne → détails (GLADE→NINA pour COLIBRI).")
        tip.setStyleSheet(muted_label_qss())
        tip.setWordWrap(True)
        ll.addWidget(tip)
        ll.addWidget(self.table)
        left_l.addWidget(list_box, 1)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        plot_box = QGroupBox("Graphique d'altitude")
        pl = QVBoxLayout(plot_box)
        self.plot = pg.PlotWidget()
        style_plot_widget(self.plot)
        self.plot.setTitle("Altitude (°)")
        self.plot.setLabel("left", "Altitude", units="°")
        self.plot.setLabel("bottom", "Heure locale")
        self.plot.addLegend(offset=(10, 10))
        pl.addWidget(self.plot)
        rl.addWidget(plot_box)

        split.addWidget(left_scroll)
        split.addWidget(right)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)

    def _sync_dirs_from_ui(self) -> None:
        mpc = self.mpc_dir_edit.text().strip()
        aav = self.aavso_dir_edit.text().strip()
        if mpc:
            self.mpc_dir = Path(mpc)
        if aav:
            self.aavso_dir = Path(aav)

    def _refresh_catalog_status(self) -> None:
        self._sync_dirs_from_ui()
        st = self._engine().catalog_status()
        self.mpc_status.setText(f"MPC : {st['mpc']}")
        self.aavso_status.setText(f"AAVSO : {st['aavso']}")
        if hasattr(self, "nasa_status"):
            self.nasa_status.setText(f"NASA CSV : {st['nasa']}")

    def _browse_mpc_dir(self) -> None:
        d = get_existing_directory(self, "Dossier MPC", str(self.mpc_dir))
        if d:
            self.mpc_dir_edit.setText(d)
            self.mpc_dir = Path(d)
            self._refresh_catalog_status()

    def _browse_aavso_dir(self) -> None:
        d = get_existing_directory(self, "Dossier AAVSO / NASA", str(self.aavso_dir))
        if d:
            self.aavso_dir_edit.setText(d)
            self.aavso_dir = Path(d)
            self._refresh_catalog_status()

    def _download_mpc(self) -> None:
        self._sync_dirs_from_ui()
        self.mpc_status.setText("MPC : téléchargement…")

        def work():
            return download_mpc_catalogs(self.mpc_dir)

        def ok(_):
            self._refresh_catalog_status()
            QMessageBox.information(self, "MPC", "Catalogues MPC téléchargés.")

        def err(msg: str):
            self.mpc_status.setText("MPC : erreur")
            QMessageBox.critical(self, "MPC", msg)

        self._worker_refs.append(
            run_in_thread(work, on_finished=ok, on_error=err, parent=self)
        )

    def _download_aavso(self) -> None:
        self._sync_dirs_from_ui()
        self.aavso_status.setText("AAVSO : téléchargement…")

        def work():
            return download_aavso_index(self.aavso_dir)

        def ok(path):
            self._refresh_catalog_status()
            QMessageBox.information(self, "AAVSO", f"index.csv sauvegardé :\n{path}")

        def err(msg: str):
            self.aavso_status.setText("AAVSO : erreur")
            QMessageBox.critical(self, "AAVSO", msg)

        self._worker_refs.append(
            run_in_thread(work, on_finished=ok, on_error=err, parent=self)
        )

    def _download_nasa(self) -> None:
        self._sync_dirs_from_ui()
        try:
            obs_date = datetime.strptime(self.date_edit.text().strip(), "%Y-%m-%d")
        except ValueError:
            QMessageBox.critical(
                self,
                "Date",
                "Date d'observation valide requise (AAAA-MM-JJ) pour le filtre NASA.",
            )
            return
        date_end = None
        if self.use_interval.isChecked() and self.date_end_edit.text().strip():
            try:
                date_end = datetime.strptime(self.date_end_edit.text().strip(), "%Y-%m-%d")
            except ValueError:
                QMessageBox.critical(self, "Date", "Date de fin invalide.")
                return
        self.nasa_status.setText("NASA : téléchargement TAP…")
        engine = self._engine()

        def work():
            return engine.download_nasa_exoplanet_csv(obs_date, date_end)

        def ok(result):
            path, n = result
            self._refresh_catalog_status()
            QMessageBox.information(
                self,
                "NASA",
                f"{n} exoplanète(s) retenues (TAP + nuit astro).\nFichier :\n{path}",
            )

        def err(msg: str):
            self.nasa_status.setText("NASA : erreur")
            QMessageBox.critical(self, "NASA", msg)

        self._worker_refs.append(
            run_in_thread(work, on_finished=ok, on_error=err, parent=self)
        )

    def _save_colibri_uid(self) -> None:
        uid = self.colibri_uid.text().strip()
        try:
            config.persist_astro_colibri_uid(uid)
            QMessageBox.information(
                self, "Astro-COLIBRI", "UID enregistré dans config.py."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Astro-COLIBRI", str(exc))

    def _toggle_interval(self, checked: bool) -> None:
        self.date_end_edit.setEnabled(checked)
        if checked and not self.date_end_edit.text().strip():
            try:
                start = datetime.strptime(self.date_edit.text().strip(), "%Y-%m-%d")
                self.date_end_edit.setText((start + timedelta(days=1)).strftime("%Y-%m-%d"))
            except ValueError:
                pass
        if not checked:
            self.date_end_edit.clear()

    def set_today(self) -> None:
        self.date_edit.setText(datetime.now().strftime("%Y-%m-%d"))

    # ----- objets -----

    def _resolve_coords(self) -> Optional[Tuple[float, float]]:
        sex = parse_icrs_sexagesimal_to_deg(
            self.ra_h.text(),
            self.ra_m.text(),
            self.ra_s.text(),
            self.dec_d.text(),
            self.dec_m.text(),
            self.dec_s.text(),
            self.dec_south.isChecked(),
        )
        if sex is not None:
            return sex
        ra_s = self.ra_edit.text().strip().replace(",", ".")
        dec_s = self.dec_edit.text().strip().replace(",", ".")
        if not ra_s or not dec_s:
            return None
        try:
            ra = float(ra_s)
            dec = float(dec_s)
        except ValueError:
            return None
        if 0.0 <= ra < 24.0 and abs(dec) <= 90.0:
            ra = ra * 15.0
        if not (0.0 <= ra < 360.0) or not (-90.0 <= dec <= 90.0):
            return None
        return ra, dec

    def _add_manual_object(self) -> None:
        name = (self.name_edit.text() or "").strip()
        if not name:
            QMessageBox.warning(self, "Objet", "Indiquez un nom / désignation.")
            return
        coords = self._resolve_coords()
        if coords is None:
            QMessageBox.warning(
                self,
                "Coordonnées",
                "RA/Dec invalides (degrés décimaux ou sexagésimal ICRS).",
            )
            return
        ra, dec = coords
        mag = None
        mag_raw = self.mag_edit.text().strip().replace(",", ".")
        if mag_raw:
            try:
                mag = float(mag_raw)
            except ValueError:
                QMessageBox.warning(self, "Mag", "Magnitude invalide.")
                return
        obj_type = self.type_combo.currentData() or "manual"
        self.objects = [o for o in self.objects if o.name != name]
        self.objects.append(
            EphemerisObject(name=name, ra=ra, dec=dec, magnitude=mag, obj_type=str(obj_type))
        )
        self.selected_objects[name] = True
        self.status_lbl.setText(f"Ajouté : {name} ({ra:.4f}°, {dec:+.4f}°).")
        self._refresh_table_from_objects(self.objects)

    def reset_observable_objects_view(self) -> None:
        self.objects = []
        self.filtered_objects = []
        self.selected_objects = {}
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.blockSignals(False)
        self.plot.clear()
        self._plot_curves = []
        self.status_lbl.setText("Liste réinitialisée.")

    def _set_all_selected(self, value: bool) -> None:
        for name in list(self.selected_objects.keys()):
            self.selected_objects[name] = value
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                item.setCheckState(
                    Qt.CheckState.Checked if value else Qt.CheckState.Unchecked
                )
        self.table.blockSignals(False)
        self.update_plot()

    def _on_cell_changed(self, row: int, column: int) -> None:
        if column != 0:
            return
        name_item = self.table.item(row, 1)
        check_item = self.table.item(row, 0)
        if name_item is None or check_item is None:
            return
        name = self._object_name_from_display_name(name_item.text())
        self.selected_objects[name] = check_item.checkState() == Qt.CheckState.Checked
        self.update_plot()

    def _display_name_for_object(self, obj: EphemerisObject) -> str:
        src = (obj.exo_source or "").lower()
        if src == EXOPLANET_PROVIDER_NASA:
            return f"[NASA] {obj.name}"
        if src == EXOPLANET_PROVIDER_EXOCLOCK:
            return f"[ExoClock] {obj.name}"
        if src == EXOPLANET_PROVIDER_ETD:
            return f"[ETD] {obj.name}"
        return obj.name

    def _object_name_from_display_name(self, display_name: str) -> str:
        name = (display_name or "").strip()
        for prefix in ("[NASA] ", "[ExoClock] ", "[ETD] "):
            if name.startswith(prefix):
                return name[len(prefix) :]
        return name

    def _find_object_by_name(self, name: str) -> Optional[EphemerisObject]:
        for obj in self.filtered_objects or self.objects:
            if obj.name == name:
                return obj
        for obj in self.objects:
            if obj.name == name:
                return obj
        return None

    def _refresh_table_from_objects(self, objs: list[EphemerisObject]) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for obj in objs:
            row = self.table.rowCount()
            self.table.insertRow(row)
            chk = QTableWidgetItem()
            chk.setFlags(
                Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
            )
            chk.setCheckState(
                Qt.CheckState.Checked
                if self.selected_objects.get(obj.name, False)
                else Qt.CheckState.Unchecked
            )
            self.table.setItem(row, 0, chk)
            self.table.setItem(row, 1, QTableWidgetItem(self._display_name_for_object(obj)))
            self.table.setItem(row, 2, QTableWidgetItem(obj.obj_type))
            mag_s = f"{obj.magnitude:.2f}" if obj.magnitude is not None else "—"
            self.table.setItem(row, 3, QTableWidgetItem(mag_s))
            self.table.setItem(row, 4, QTableWidgetItem(obj.coordinates_sexagesimal()))
            alt_s = f"{obj.alt_max:.1f}°" if obj.alt_max else "—"
            self.table.setItem(row, 5, QTableWidgetItem(alt_s))
        self.table.blockSignals(False)

    # ----- calcul -----

    def _setup_night_window_for_plot(self, obs_date: datetime) -> None:
        self.obs_date = obs_date
        self.night_eph = self._night_eph()
        sunset_local, sunrise_local, local_tz = self.night_eph.get_sunrise_sunset(
            obs_date, self.timezone_str
        )
        self.local_tz = local_tz
        self.sunset_local = sunset_local
        self.sunrise_local = sunrise_local
        astro_dusk_local, astro_dawn_local, _ = self.night_eph.get_astronomical_twilight_bounds(
            obs_date, self.timezone_str
        )
        self.astro_dusk_local = astro_dusk_local
        self.astro_dawn_local = astro_dawn_local
        self.start_time = astro_dusk_local.astimezone(pytz.UTC)
        self.end_time = astro_dawn_local.astimezone(pytz.UTC)

    def _validate_catalogues(self) -> Optional[str]:
        self._sync_dirs_from_ui()
        parts: list[str] = []
        if self.chk_eb.isChecked() and not self._engine().aavso_index_path().exists():
            parts.append(
                f"Binaires : index.csv AAVSO introuvable ({self._engine().aavso_index_path()})."
            )
        if self.chk_asteroids.isChecked() and not (self.mpc_dir / "NEA.txt").exists():
            parts.append(f"Astéroïdes : NEA.txt introuvable ({self.mpc_dir / 'NEA.txt'}).")
        if self.chk_comets.isChecked() and not (self.mpc_dir / "AllCometEls.txt").exists():
            parts.append(
                f"Comètes : AllCometEls.txt introuvable ({self.mpc_dir / 'AllCometEls.txt'})."
            )
        return "\n\n".join(parts) if parts else None

    def calculate_ephemerides(self) -> None:
        if self._busy:
            return
        want_any = (
            self.chk_asteroids.isChecked()
            or self.chk_comets.isChecked()
            or self.chk_exo.isChecked()
            or self.chk_eb.isChecked()
        )
        if not want_any and not self.objects:
            QMessageBox.warning(
                self,
                "Objets",
                "Cochez au moins un type de catalogue, ou ajoutez un objet manuel.",
            )
            return
        try:
            obs_date = datetime.strptime(self.date_edit.text().strip(), "%Y-%m-%d")
        except ValueError:
            QMessageBox.critical(self, "Date", "Format attendu : AAAA-MM-JJ.")
            return
        date_end = None
        if self.use_interval.isChecked() and self.date_end_edit.text().strip():
            try:
                date_end = datetime.strptime(self.date_end_edit.text().strip(), "%Y-%m-%d")
            except ValueError:
                QMessageBox.critical(self, "Date", "Date de fin invalide (AAAA-MM-JJ).")
                return
        if want_any:
            missing = self._validate_catalogues()
            if missing:
                QMessageBox.critical(self, "Catalogues", missing)
                return

        manual_keep = [o for o in self.objects if o.obj_type == "manual"]
        self._busy = True
        self.btn_calc.setEnabled(False)
        self.status_lbl.setText("Calcul en cours (catalogues + altitudes)…")

        self._sync_dirs_from_ui()
        engine = self._engine()
        flags = (
            self.chk_asteroids.isChecked(),
            self.chk_comets.isChecked(),
            self.chk_exo.isChecked(),
            self.chk_eb.isChecked(),
        )

        def work():
            objs = list(manual_keep)
            if any(flags):
                objs.extend(
                    engine.collect_objects(
                        obs_date,
                        date_end,
                        asteroids=flags[0],
                        comets=flags[1],
                        exoplanets=flags[2],
                        eclipsing_binaries=flags[3],
                    )
                )
            return objs, engine.last_exoplanet_provider_counts

        def ok(result):
            self._busy = False
            self.btn_calc.setEnabled(True)
            objs, counts = result
            try:
                self._apply_ephemerides_result(obs_date, objs, counts)
            except Exception as exc:
                logger.error("Post-calcul : %s", exc, exc_info=True)
                QMessageBox.critical(self, "Erreur", str(exc))

        def err(msg: str):
            self._busy = False
            self.btn_calc.setEnabled(True)
            self.status_lbl.setText("Erreur.")
            QMessageBox.critical(self, "Erreur", msg)

        self._worker_refs.append(
            run_in_thread(work, on_finished=ok, on_error=err, parent=self)
        )

    def _apply_ephemerides_result(
        self, obs_date: datetime, objs: list[EphemerisObject], counts: dict
    ) -> None:
        if not objs:
            QMessageBox.warning(self, "Aucune cible", "Aucune cible trouvée.")
            self.status_lbl.setText("Aucune cible.")
            return
        self.objects = objs
        self.selected_objects = {}
        self._setup_night_window_for_plot(obs_date)
        assert self.night_eph is not None and self.start_time and self.end_time
        engine = self._engine()
        for obj in self.objects:
            self.night_eph.calculate_ephemeris(
                obj, obs_date, self.start_time, self.end_time
            )
        filtered: list[EphemerisObject] = []
        for obj in self.objects:
            if obj.alt_max < 25.0:
                continue
            if obj.transit_time:
                tt = obj.transit_time
                if tt.tzinfo is None:
                    tt = pytz.UTC.localize(tt)
                else:
                    tt = tt.astimezone(pytz.UTC)
                if tt < self.start_time or tt > self.end_time:
                    continue
            if not engine.object_clear_of_moon(obj, self.start_time, self.end_time):
                continue
            filtered.append(obj)
            self.selected_objects.setdefault(obj.name, False)
        self.filtered_objects = filtered
        self._refresh_table_from_objects(filtered)
        self.update_plot()
        dusk = self.astro_dusk_local.strftime("%H:%M") if self.astro_dusk_local else "?"
        dawn = self.astro_dawn_local.strftime("%H:%M") if self.astro_dawn_local else "?"
        moon_txt = ""
        try:
            mid = self.start_time + (self.end_time - self.start_time) / 2
            phase, illum, _ = moon_phase_french_name_and_illumination(mid)
            moon_txt = f" — Lune : {phase} ({100.0 * illum:.0f} %)"
        except Exception:
            pass
        details = ""
        if counts:
            details = (
                f" — exo NASA={counts.get(EXOPLANET_PROVIDER_NASA, 0)}, "
                f"ExoClock={counts.get(EXOPLANET_PROVIDER_EXOCLOCK, 0)}, "
                f"ETD={counts.get(EXOPLANET_PROVIDER_ETD, 0)}"
            )
        self.status_lbl.setText(
            f"{len(filtered)} objet(s) alt≥25° + Lune OK — nuit astro {dusk} → {dawn}."
            f"{moon_txt}{details}"
        )
        QMessageBox.information(
            self,
            "Succès",
            f"Éphémérides calculées pour {len(filtered)} objets observables.",
        )

    def _search_colibri(self) -> None:
        if not ASTRO_COLIBRI_AVAILABLE:
            QMessageBox.critical(self, "Astro-COLIBRI", "Module indisponible.")
            return
        uid = self.colibri_uid.text().strip()
        if not uid:
            QMessageBox.warning(self, "Astro-COLIBRI", "UID requis.")
            return
        date_start = (self.colibri_start.text() or "").strip() or self.date_edit.text().strip()
        date_end = (self.colibri_end.text() or "").strip() or date_start
        try:
            datetime.strptime(date_start, "%Y-%m-%d")
            datetime.strptime(date_end, "%Y-%m-%d")
        except ValueError:
            QMessageBox.critical(self, "Date", "Format COLIBRI : AAAA-MM-JJ.")
            return
        self.status_lbl.setText("Recherche Astro-COLIBRI…")
        engine = self._engine()

        def work():
            return engine.fetch_colibri_transients(uid, date_start, date_end)

        def ok(results):
            self._project_colibri_results(results, date_start)

        def err(msg: str):
            QMessageBox.critical(self, "Astro-COLIBRI", msg)

        self._worker_refs.append(
            run_in_thread(work, on_finished=ok, on_error=err, parent=self)
        )

    def _project_colibri_results(self, results: list, date_start: str) -> None:
        if not results:
            QMessageBox.information(self, "Astro-COLIBRI", "Aucun transitoire trouvé.")
            return
        try:
            obs_date = datetime.strptime(self.date_edit.text().strip(), "%Y-%m-%d")
        except ValueError:
            obs_date = datetime.strptime(date_start, "%Y-%m-%d")
        if self.start_time is None or self.end_time is None:
            self._setup_night_window_for_plot(obs_date)
        else:
            self.obs_date = obs_date
        engine = self._engine()
        added = 0
        for evt in results:
            name = evt.get("source_name") or evt.get("trigger_id") or "Transient"
            try:
                ra_deg = float(evt["ra"])
                dec_deg = float(evt["dec"])
            except (KeyError, TypeError, ValueError):
                continue
            mag = None
            for key in ("mag", "magnitude", "mag_value", "mag_last"):
                val = evt.get(key)
                if val is not None and val not in ("", -1):
                    try:
                        mag = float(val)
                    except (TypeError, ValueError):
                        mag = None
                    break
            obj = EphemerisObject(
                name=str(name),
                ra=ra_deg,
                dec=dec_deg,
                magnitude=mag,
                obj_type="transient",
            )
            if isinstance(evt, dict):
                obj.colibri_raw_event = dict(evt)  # type: ignore[attr-defined]
            try:
                if self.night_eph and self.start_time and self.end_time:
                    self.night_eph.calculate_ephemeris(
                        obj, self.obs_date, self.start_time, self.end_time
                    )
            except Exception as exc:
                logger.error("COLIBRI éphémérides %s : %s", obj.name, exc)
            if not engine.object_clear_of_moon(obj, self.start_time, self.end_time):
                continue
            self.objects.append(obj)
            self.filtered_objects.append(obj)
            self.selected_objects.setdefault(obj.name, False)
            added += 1
        if added:
            self._refresh_table_from_objects(self.filtered_objects)
            self.update_plot()
            QMessageBox.information(
                self, "Astro-COLIBRI", f"{added} transitoire(s) ajouté(s)."
            )
        else:
            QMessageBox.information(
                self,
                "Astro-COLIBRI",
                "Aucun transitoire exploitable (coords / Lune).",
            )
        self.status_lbl.setText(f"COLIBRI : {added} ajouté(s).")

    def _on_row_double_clicked(self, row: int, _column: int) -> None:
        name_item = self.table.item(row, 1)
        if name_item is None:
            return
        obj = self._find_object_by_name(
            self._object_name_from_display_name(name_item.text())
        )
        if obj is not None:
            self._show_object_details(obj)

    def _colibri_details_dict(self, obj: EphemerisObject) -> dict:
        d: dict = {}
        raw = getattr(obj, "colibri_raw_event", None)
        if isinstance(raw, dict):
            d.update(raw)
        d["ra"] = obj.ra
        d["dec"] = obj.dec
        if not d.get("source_name"):
            d["source_name"] = obj.name
        return d

    def _show_object_details(self, obj: EphemerisObject) -> None:
        if getattr(obj, "obj_type", "") == "transient":
            self._show_transient_details(obj)
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Détails objet : {obj.name}")
        dlg.resize(420, 260)
        lay = QVBoxLayout(dlg)
        mag_str = f"{obj.magnitude:.2f}" if obj.magnitude is not None else "N/A"
        id_label = (
            "Désignation MPC"
            if obj.obj_type in ("asteroid", "comet")
            else "Nom"
        )
        lines = [
            f"{id_label}: {obj.name}",
            f"Type: {obj.obj_type}",
            f"RA: {obj.ra_sexagesimal()}",
            f"Dec: {obj.dec_sexagesimal()}",
            f"Mag visuelle: {mag_str}",
            f"Alt. max: {obj.alt_max:.1f}°" if obj.alt_max else "Alt. max: N/A",
        ]
        if obj.exo_source:
            lines.append(f"Source exo: {obj.exo_source}")
        text = QPlainTextEdit("\n".join(lines))
        text.setReadOnly(True)
        lay.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dlg.reject)
        buttons.accepted.connect(dlg.accept)
        lay.addWidget(buttons)
        dlg.exec()

    def _show_transient_details(self, obj: EphemerisObject) -> None:
        details = self._colibri_details_dict(obj)
        name = details.get("source_name") or details.get("trigger_id") or obj.name
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Détails Astro-COLIBRI: {name}")
        dlg.resize(480, 320)
        lay = QVBoxLayout(dlg)
        identification = (
            details.get("astro_colibri_id")
            or details.get("identifier")
            or details.get("source_name")
            or details.get("trigger_id")
            or "—"
        )
        mag_str = f"{obj.magnitude:.2f}" if obj.magnitude is not None else "N/A"
        lines = [
            f"Identification: {identification}",
            f"Classification: {details.get('classification') or '—'}",
            f"RA: {obj.ra_sexagesimal()}",
            f"Dec: {obj.dec_sexagesimal()}",
            f"Mag (liste nuit): {mag_str}",
            f"Alt. max: {obj.alt_max:.1f}°" if obj.alt_max else "Alt. max: N/A",
        ]
        if details.get("time"):
            lines.append(f"Time (voevent): {details.get('time')}")
        if details.get("trigger_id"):
            lines.append(f"trigger_id: {details.get('trigger_id')}")
        text = QPlainTextEdit("\n".join(lines))
        text.setReadOnly(True)
        lay.addWidget(text)
        row = QHBoxLayout()
        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(dlg.reject)
        btn_glade = QPushButton("Top 10 GLADE+ → NINA (JSON)")
        btn_glade.clicked.connect(lambda: self._export_glade_nina(details))
        row.addWidget(btn_close)
        row.addWidget(btn_glade)
        lay.addLayout(row)
        dlg.exec()

    def _export_glade_nina(self, details: dict) -> None:
        try:
            float(details.get("ra"))
            float(details.get("dec"))
        except (TypeError, ValueError):
            QMessageBox.warning(self, "GLADE+ / NINA", "RA/Dec indisponibles.")
            return
        if transient_details_to_glade_export is None:
            QMessageBox.warning(
                self,
                "GLADE+",
                "Module core.glade_alert_targets indisponible dans cette distribution.",
            )
            return
        dest = get_existing_directory(self, "Dossier JSON NINA (GLADE+)", str(Path.home()))
        if not dest:
            return
        try:
            _targets, paths = transient_details_to_glade_export(details, Path(dest))
            if not paths:
                QMessageBox.warning(
                    self,
                    "GLADE+",
                    "Aucune galaxie candidate (vérifiez Gladeplus.h5 sous ~/.npoap/catalogues).",
                )
                return
            QMessageBox.information(
                self,
                "NINA",
                f"{len(paths)} fichier(s) NINA créé(s) :\n\n" + "\n".join(str(p) for p in paths),
            )
        except FileNotFoundError as exc:
            QMessageBox.critical(self, "GLADE+", str(exc))
        except Exception as exc:
            logger.exception("Export GLADE NINA (nuit Qt)")
            QMessageBox.critical(self, "Erreur", str(exc))

    def update_plot(self) -> None:
        if self.obs_date is None or self.start_time is None or self.end_time is None:
            return
        if self.night_eph is None:
            return
        self.plot.clear()
        pens = [accent_pen(2.0), secondary_pen(1.8), muted_pen(1.5)]
        selected = self._get_selected_objects()
        if not selected:
            self.plot.setTitle("Altitude (°) — cochez des objets")
            return
        self.plot.setTitle("Altitude (°)")
        for i, obj in enumerate(selected[:8]):
            times, alts = self.night_eph.altitude_curve(
                obj, self.start_time, self.end_time, step_minutes=10
            )
            if not times:
                continue
            if self.local_tz is not None:
                x = np.array(
                    [
                        t.astimezone(self.local_tz).hour
                        + t.astimezone(self.local_tz).minute / 60.0
                        + t.astimezone(self.local_tz).second / 3600.0
                        + (
                            24.0
                            if t.astimezone(self.local_tz).date() > self.obs_date.date()
                            else 0.0
                        )
                        for t in times
                    ],
                    dtype=float,
                )
            else:
                x = np.arange(len(alts), dtype=float)
            self.plot.plot(
                x,
                np.asarray(alts, dtype=float),
                pen=pens[i % len(pens)],
                name=obj.name[:24],
            )
        self.plot.addItem(pg.InfiniteLine(pos=25.0, angle=0, pen=muted_pen(1.0)))

    # ----- API SORA / NINA -----

    def _get_selected_objects(self) -> list[EphemerisObject]:
        selected_list: list[EphemerisObject] = []
        for name, selected in self.selected_objects.items():
            if not selected:
                continue
            obj = self._find_object_by_name(name)
            if obj is not None:
                selected_list.append(obj)
        return selected_list

    def get_selected_objects_ordered(self) -> list[EphemerisObject]:
        ordered: list[EphemerisObject] = []
        for row in range(self.table.rowCount()):
            name_item = self.table.item(row, 1)
            chk = self.table.item(row, 0)
            if name_item is None or chk is None:
                continue
            if chk.checkState() != Qt.CheckState.Checked:
                continue
            obj = self._find_object_by_name(
                self._object_name_from_display_name(name_item.text())
            )
            if obj is not None:
                ordered.append(obj)
        return ordered

    def get_observation_date_interval_yyyy_mm_dd(self) -> Tuple[str, str]:
        raw_start = self.date_edit.text().strip()
        try:
            t_start = datetime.strptime(raw_start, "%Y-%m-%d")
        except ValueError:
            return "", ""
        d_start = t_start.strftime("%Y-%m-%d")
        d_end = d_start
        if self.use_interval.isChecked():
            raw_end = (self.date_end_edit.text() or "").strip()
            if raw_end:
                try:
                    t_end = datetime.strptime(raw_end, "%Y-%m-%d")
                    if t_end < t_start:
                        t_start, t_end = t_end, t_start
                    d_start = t_start.strftime("%Y-%m-%d")
                    d_end = t_end.strftime("%Y-%m-%d")
                except ValueError:
                    pass
        return d_start, d_end

    def get_export_bundle_for_sora(
        self,
    ) -> Tuple[list[str], str, str, float, float, float, str]:
        bodies: list[str] = []
        for obj in self._get_selected_objects():
            if getattr(obj, "obj_type", "") in ("asteroid", "comet"):
                n = (obj.name or "").strip()
                if n:
                    bodies.append(n)
        seen: set[str] = set()
        uniq: list[str] = []
        for b in bodies:
            if b not in seen:
                seen.add(b)
                uniq.append(b)
        bodies = uniq
        d0, d1 = self.get_observation_date_interval_yyyy_mm_dd()
        if d0:
            time_beg = f"{d0}T00:00:00"
            time_end = f"{d1}T23:59:59"
        else:
            time_beg = ""
            time_end = ""
        if self.location is not None:
            lat_deg = float(self.location.lat.to(u.deg).value)
            lon_deg = float(self.location.lon.to(u.deg).value)
            height_m = float(self.location.height.to(u.m).value)
        else:
            lat_deg = float(OBSERVATORY.get("lat", 0.0))
            lon_deg = float(OBSERVATORY.get("lon", 0.0))
            height_m = float(OBSERVATORY.get("elev", 0.0))
        site_name = str(OBSERVATORY.get("name", "Site") or "Site")
        return bodies, time_beg, time_end, lon_deg, lat_deg, height_m, site_name

    def ra_dec_to_nina_format(self, ra_deg: float, dec_deg: float) -> dict:
        ra_hours = ra_deg / 15.0
        ra_h = int(ra_hours)
        ra_minutes_float = (ra_hours - ra_h) * 60.0
        ra_m = int(ra_minutes_float)
        ra_s = (ra_minutes_float - ra_m) * 60.0
        dec_abs = abs(dec_deg)
        dec_negative = dec_deg < 0
        dec_d = int(dec_abs)
        dec_minutes_float = (dec_abs - dec_d) * 60.0
        dec_m = int(dec_minutes_float)
        dec_s = (dec_minutes_float - dec_m) * 60.0
        return {
            "RAHours": ra_h,
            "RAMinutes": ra_m,
            "RASeconds": ra_s,
            "NegativeDec": dec_negative,
            "DecDegrees": dec_d,
            "DecMinutes": dec_m,
            "DecSeconds": dec_s,
        }

    def _build_nina_deep_sky_json(self, target_name: str, ra_deg: float, dec_deg: float) -> dict:
        coords = self.ra_dec_to_nina_format(ra_deg, dec_deg)
        return {
            "$id": "1",
            "$type": "NINA.Sequencer.Container.DeepSkyObjectContainer, NINA.Sequencer",
            "Target": {
                "$id": "2",
                "$type": "NINA.Astrometry.InputTarget, NINA.Astrometry",
                "Expanded": True,
                "TargetName": target_name,
                "PositionAngle": 0.0,
                "InputCoordinates": {
                    "$id": "3",
                    "$type": "NINA.Astrometry.InputCoordinates, NINA.Astrometry",
                    **coords,
                },
            },
            "ExposureInfoListExpanded": False,
            "ExposureInfoList": {
                "$id": "4",
                "$type": (
                    "NINA.Core.Utility.AsyncObservableCollection`1"
                    "[[NINA.Sequencer.Utility.ExposureInfo, NINA.Sequencer]], NINA.Core"
                ),
                "$values": [],
            },
            "Strategy": {
                "$type": "NINA.Sequencer.Container.ExecutionStrategy.SequentialStrategy, NINA.Sequencer"
            },
            "Name": target_name,
            "Conditions": {
                "$id": "5",
                "$type": (
                    "System.Collections.ObjectModel.ObservableCollection`1"
                    "[[NINA.Sequencer.Conditions.ISequenceCondition, NINA.Sequencer]], "
                    "System.Collections.ObjectModel"
                ),
                "$values": [],
            },
            "IsExpanded": True,
            "Items": {
                "$id": "6",
                "$type": (
                    "System.Collections.ObjectModel.ObservableCollection`1"
                    "[[NINA.Sequencer.SequenceItem.ISequenceItem, NINA.Sequencer]], "
                    "System.Collections.ObjectModel"
                ),
                "$values": [],
            },
            "Triggers": {
                "$id": "7",
                "$type": (
                    "System.Collections.ObjectModel.ObservableCollection`1"
                    "[[NINA.Sequencer.Trigger.ISequenceTrigger, NINA.Sequencer]], "
                    "System.Collections.ObjectModel"
                ),
                "$values": [],
            },
            "Parent": None,
            "ErrorBehavior": 0,
            "Attempts": 1,
        }

    def export_nina_json(self) -> None:
        selected_objs = self._get_selected_objects()
        if not selected_objs:
            QMessageBox.warning(
                self, "Export NINA", "Cochez au moins un objet dans la liste (☑)."
            )
            return
        default_dir = str(Path.home() / "Downloads")
        if not Path(default_dir).exists():
            default_dir = str(Path.home())
        dest_dir = get_existing_directory(
            self, "Dossier de destination JSON NINA", default_dir
        )
        if not dest_dir:
            return
        dest_path = Path(dest_dir)
        n = 0
        try:
            for obj in selected_objs:
                payload = self._build_nina_deep_sky_json(obj.name, obj.ra, obj.dec)
                safe = re.sub(r'[<>:"/\\|?*]', "_", obj.name)
                with open(dest_path / f"{safe}.json", "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2, ensure_ascii=False)
                n += 1
            QMessageBox.information(
                self, "Export NINA", f"{n} fichier(s) écrit(s) dans\n{dest_path}"
            )
        except Exception as exc:
            logger.error("Export NINA : %s", exc, exc_info=True)
            QMessageBox.critical(self, "Export NINA", str(exc))
