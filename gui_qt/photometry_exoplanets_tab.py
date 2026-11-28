# -*- coding: utf-8 -*-
"""Photométrie exoplanètes — shell HOPS (panneau Qt) + ExTTV A–I.

HOPS : intégration Qt via ``gui_qt.hops_panel.HopsPanel`` (QProcess dédié,
journal, statut) — pas d'embed Tk dans le process NPOAP-Qt.
ExTTV : notebook A–H + I. Phase Curve / Albedo (Welsh-like).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import config
from core.exoplanetpie_pipeline import (
    SUPPORTED_FILTERS,
    PlanetParams,
    TransitFitResult,
    detrend_and_normalize,
    diagnostics,
    download_satellite_lightcurve,
    fetch_planet_from_exoclock,
    fetch_planet_from_nasa_archive,
    fit_transit_batman_ultranest,
    list_satellite_lightcurves,
    save_midtimes,
    save_transit_segment,
    slice_transits,
)
from core.phase_curve_model import (
    HAT_P_7_WELSH_2010,
    PhaseCurveParams,
    cubic_detrend_global,
    model_grid,
    normalize_at_phase,
    orbital_phase,
    phase_fold_bin,
)
from gui_qt.helpers.filedialog import (
    get_existing_directory,
    get_open_file_name,
    get_open_file_names,
    get_save_file_name,
)
from gui_qt.helpers.transit_fit_viewer import TransitFitViewer
from gui_qt.helpers.worker import run_in_thread
from gui_qt.hops_panel import HopsPanel
from gui_qt.manual_help import (
    add_manual_help_header,
    open_exoplanetpie_quickstart,
    open_user_manual_chapter,
)
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

_PLANET_FIELDS: list[tuple[str, str]] = [
    ("name", "Nom"),
    ("ra_deg", "RA [deg]"),
    ("dec_deg", "DEC [deg]"),
    ("teff", "Teff [K]"),
    ("logg", "log g [cgs]"),
    ("feh", "[Fe/H]"),
    ("rstar_rsun", "R* [Rsun]"),
    ("mstar_msun", "M* [Msun]"),
    ("period_d", "P [j]"),
    ("t0_bjd", "T0 [BJD_TDB]"),
    ("rp_over_rs", "Rp/Rs"),
    ("sma_over_rs", "a/Rs"),
    ("inclination_deg", "inc [deg]"),
    ("eccentricity", "ecc"),
    ("arg_periastron_deg", "ω [deg]"),
    ("duration_d", "Durée transit [j]"),
    ("source", "Source"),
]


def default_work_root() -> Path:
    base = Path(config.OUTPUT_DIR) / "exoplanetpie"
    base.mkdir(parents=True, exist_ok=True)
    return base


def work_subdir(name: str) -> Path:
    p = default_work_root() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_lightcurve_csv(path: Path) -> dict[str, np.ndarray]:
    """Lit un CSV/TXT ``time, flux[, flux_err]`` (miroir Tk)."""
    path = Path(path)
    raw = path.read_text(encoding="utf-8", errors="replace").splitlines()
    rows: list[list[float]] = []
    for ln in raw:
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        if "," in s:
            parts = [p.strip() for p in s.split(",")]
        elif "\t" in s:
            parts = [p.strip() for p in s.split("\t")]
        else:
            parts = s.split()
        try:
            vals = [float(p) for p in parts[:3] if p]
        except ValueError:
            continue
        if len(vals) >= 2:
            if len(vals) == 2:
                vals.append(float("nan"))
            rows.append(vals[:3])
    if not rows:
        raise ValueError(f"Aucune donnée numérique trouvée dans {path}.")
    arr = np.asarray(rows, dtype=float)
    return {"time": arr[:, 0], "flux": arr[:, 1], "flux_err": arr[:, 2]}


def _open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
    except AttributeError:
        subprocess.Popen(["xdg-open", str(path)])


class _Phase3bStub(QWidget):
    """Sous-onglet F/G/H reporté à la PR 3b."""

    def __init__(self, letter: str, title: str, detail: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        head = QLabel(f"{letter}. {title}")
        head.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(head)
        note = QLabel(
            "Reporté à la PR 3b (plots pyqtgraph complets + viewers liés).\n\n" + detail
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        layout.addWidget(note)
        layout.addStretch(1)


class ExoplanetPieWorkflowTab(QWidget):
    """Panneau droit : ExTTV — notebook A–I (I = Phase Curve / Albedo)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.planet = PlanetParams()
        self.raw_lc: dict[str, np.ndarray] | None = None
        self.raw_lc_path: Path | None = None
        self.segments: list[dict[str, Any]] = []
        self.segment_paths: list[Path] = []
        self.fit_results: list[TransitFitResult] = []
        self._sat_rows: list[dict[str, Any]] = []
        self._workers: list[Any] = []
        self._i_phase: np.ndarray | None = None
        self._i_flux: np.ndarray | None = None
        self._i_flux_raw: np.ndarray | None = None
        self._i_flux_err: np.ndarray | None = None
        self._i_time: np.ndarray | None = None
        self._i_norm_scale: float = 1.0
        self._i_redraw_timer = QTimer(self)
        self._i_redraw_timer.setSingleShot(True)
        self._i_redraw_timer.setInterval(80)
        self._i_redraw_timer.timeout.connect(self._i_redraw)

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)

        help_bar = QHBoxLayout()
        caption = QLabel("ExTTV — exploration des TTV (batman · UltraNest · ExoTETHyS) · A→I")
        caption.setStyleSheet(muted_label_qss() + "font-style: italic;")
        help_bar.addWidget(caption, stretch=1)
        btn_man = QPushButton("Manuel §4.8…")
        btn_man.clicked.connect(
            lambda: open_user_manual_chapter(
                "48-workflow-exoplanetpie-natif", self.window()
            )
        )
        btn_qs = QPushButton("Mode d'emploi rapide")
        btn_qs.clicked.connect(lambda: open_exoplanetpie_quickstart(self.window()))
        help_bar.addWidget(btn_man)
        help_bar.addWidget(btn_qs)
        root.addLayout(help_bar)

        self.notebook = QTabWidget(self)
        root.addWidget(self.notebook, stretch=1)

        # Ordre UI : A Satellite → B NASA/AAVSO → C Get Planet → D/E… → I Phase Curve
        # (widgets internes tab_a=Get Planet, tab_b=Satellite, tab_c=NASA inchangés)
        self.tab_a = QWidget()
        self.tab_b = QWidget()
        self.tab_c = QWidget()
        self.tab_d = QWidget()
        self.tab_e = QWidget()
        self.tab_i = QWidget()
        self.notebook.addTab(self.tab_b, "A. Satellite Data")
        self.notebook.addTab(self.tab_c, "B. NASA / AAVSO")
        self.notebook.addTab(self.tab_a, "C. Get Planet")
        self.notebook.addTab(self.tab_d, "D. Prepare Data")
        self.notebook.addTab(self.tab_e, "E. Transit Fitter")
        self.notebook.addTab(
            _Phase3bStub(
                "F",
                "Transit Merger",
                "Fusion mid-times A+B, tables, enregistrement CSV.",
            ),
            "F. Transit Merger",
        )
        self.notebook.addTab(
            _Phase3bStub(
                "G",
                "TTV",
                "Fit O–C + plot pyqtgraph ; viewer ttv_viewer.",
            ),
            "G. TTV",
        )
        self.notebook.addTab(
            _Phase3bStub(
                "H",
                "Visualizer",
                "Relecture résultat TTV + plot ; viewers periodogram / LC markers.",
            ),
            "H. Visualizer",
        )
        self.notebook.addTab(self.tab_i, "I. Phase Curve / Albedo")

        self._build_tab_a()
        self._build_tab_b()
        self._build_tab_c()
        self._build_tab_e()  # avant D : le viewer E reçoit les aperçus / cycles
        self._build_tab_d()
        self._build_tab_i()

        diag = diagnostics()
        self.status = QLabel(self._status_text(diag))
        self.status.setStyleSheet(muted_label_qss())
        self.status.setWordWrap(True)
        root.addWidget(self.status)

    def _status_text(self, diag: dict[str, bool]) -> str:
        parts = [f"{name}: {'OK' if ok else '—'}" for name, ok in diag.items()]
        return "Dépendances — " + "   ".join(parts) + f"   |  Workdir : {default_work_root()}"

    def _set_busy(self, text: str) -> None:
        self.status.setText(text)

    def _keep_worker(self, pair: tuple[Any, Any]) -> None:
        self._workers.append(pair)

        def _drop(*_a: Any) -> None:
            try:
                self._workers.remove(pair)
            except ValueError:
                pass

        pair[0].finished.connect(_drop)

    # ── C. Get Planet (widget tab_a ; 3ᵉ onglet UI) ────────────────────────
    def _build_tab_a(self) -> None:
        layout = QVBoxLayout(self.tab_a)
        top = QGroupBox("1. Récupérer les éphémérides")
        top_l = QHBoxLayout(top)
        top_l.addWidget(QLabel("Nom planète :"))
        self.a_name = QLineEdit("WASP-12 b")
        self.a_name.setMinimumWidth(160)
        top_l.addWidget(self.a_name)
        for label, src in (
            ("from ExoClock", "exoclock"),
            ("from NASA Archive", "nasa"),
        ):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, s=src: self._a_fetch(s))
            top_l.addWidget(btn)
        btn_load = QPushButton("Charger fichier…")
        btn_load.clicked.connect(self._a_load_file)
        btn_save = QPushButton("Enregistrer…")
        btn_save.clicked.connect(self._a_save_file)
        top_l.addWidget(btn_load)
        top_l.addWidget(btn_save)
        top_l.addStretch(1)
        layout.addWidget(top)

        body = QGroupBox("2. Paramètres système (modifiables)")
        grid = QGridLayout(body)
        self.a_entries: dict[str, QLineEdit] = {}
        for i, (key, label) in enumerate(_PLANET_FIELDS):
            r, c = divmod(i, 2)
            grid.addWidget(QLabel(label + " :"), r, c * 2, alignment=Qt.AlignmentFlag.AlignRight)
            edit = QLineEdit(str(getattr(self.planet, key)))
            self.a_entries[key] = edit
            grid.addWidget(edit, r, c * 2 + 1)
        layout.addWidget(body, stretch=1)

        btn_apply = QPushButton("Appliquer ces paramètres")
        btn_apply.clicked.connect(self._a_apply)
        layout.addWidget(btn_apply, alignment=Qt.AlignmentFlag.AlignLeft)

    def _a_fetch(self, source: str) -> None:
        name = self.a_name.text().strip()
        if not name:
            return
        self._set_busy(f"Interrogation {source} pour « {name} »…")

        def work() -> PlanetParams:
            if source == "exoclock":
                return fetch_planet_from_exoclock(name)
            return fetch_planet_from_nasa_archive(name)

        pair = run_in_thread(
            work,
            on_finished=self._a_populate,
            on_error=lambda msg: (
                QMessageBox.critical(self, "Get Planet", msg),
                self._set_busy("Recherche planète : échec."),
            ),
            parent=self,
        )
        self._keep_worker(pair)

    def _a_populate(self, pl: PlanetParams) -> None:
        for key, edit in self.a_entries.items():
            edit.setText(str(getattr(pl, key)))
        self.planet = pl
        self.a_name.setText(pl.name or self.a_name.text())
        self._set_busy(f"Planète « {pl.name} » chargée ({pl.source}).")

    def _a_apply(self) -> bool:
        try:
            d: dict[str, Any] = {}
            for key, edit in self.a_entries.items():
                if key in ("name", "source"):
                    d[key] = edit.text()
                else:
                    d[key] = float(edit.text())
            self.planet = PlanetParams.from_dict(d)
            self._set_busy(f"Paramètres système appliqués : {self.planet.name}.")
            return True
        except ValueError as exc:
            QMessageBox.critical(self, "Erreur valeur", str(exc))
            return False

    def _a_save_file(self) -> None:
        if not self._a_apply():
            return
        path = get_save_file_name(
            self,
            "Enregistrer paramètres planète",
            str(work_subdir("planets")),
            "JSON (*.json)",
        )
        if not path:
            return
        Path(path).write_text(json.dumps(self.planet.to_dict(), indent=2), encoding="utf-8")

    def _a_load_file(self) -> None:
        path = get_open_file_name(
            self,
            "Charger paramètres planète",
            str(work_subdir("planets")),
            "JSON (*.json);;Tous (*.*)",
        )
        if not path:
            return
        try:
            pl = PlanetParams.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
            self._a_populate(pl)
        except Exception as exc:
            QMessageBox.critical(self, "Chargement", str(exc))

    # ── A. Satellite Data (widget tab_b ; 1ᵉʳ onglet UI) ───────────────────
    def _build_tab_b(self) -> None:
        layout = QVBoxLayout(self.tab_b)
        head = QGroupBox("1. Rechercher des fichiers TESS / Kepler / K2 (lightkurve → MAST)")
        row = QHBoxLayout(head)
        row.addWidget(QLabel("Cible :"))
        self.b_target = QLineEdit("Toi-216")
        row.addWidget(self.b_target)
        row.addWidget(QLabel("Mission :"))
        self.b_mission = QComboBox()
        self.b_mission.addItems(["", "TESS", "Kepler", "K2"])
        row.addWidget(self.b_mission)
        btn = QPushButton("Get List Satellite Files")
        btn.clicked.connect(self._b_search)
        row.addWidget(btn)
        row.addStretch(1)
        layout.addWidget(head)

        list_box = QGroupBox("2. Sélectionner et télécharger")
        list_l = QVBoxLayout(list_box)
        self.b_table = QTableWidget(0, 6)
        self.b_table.setHorizontalHeaderLabels(
            ["ok", "mission", "author", "year", "exptime", "target_name"]
        )
        self.b_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.b_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.b_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.b_table.cellDoubleClicked.connect(self._b_toggle_ok)
        list_l.addWidget(self.b_table)
        layout.addWidget(list_box, stretch=1)

        btn_row = QHBoxLayout()
        btn_all = QPushButton("Tout cocher")
        btn_all.clicked.connect(lambda: self._b_set_all(True))
        btn_none = QPushButton("Tout décocher")
        btn_none.clicked.connect(lambda: self._b_set_all(False))
        btn_dl = QPushButton("Télécharger sélection")
        btn_dl.clicked.connect(self._b_download)
        btn_row.addWidget(btn_all)
        btn_row.addWidget(btn_none)
        btn_row.addWidget(btn_dl)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

    def _b_search(self) -> None:
        target = self.b_target.text().strip()
        mission = self.b_mission.currentText().strip() or None
        if not target:
            QMessageBox.warning(self, "Cible manquante", "Renseignez un nom de cible.")
            return
        self._set_busy(f"Recherche MAST pour « {target} »…")
        self.b_table.setRowCount(0)
        self._sat_rows = []

        def work() -> list[dict[str, Any]]:
            return list_satellite_lightcurves(target, mission=mission)

        pair = run_in_thread(
            work,
            on_finished=self._b_fill,
            on_error=lambda msg: (
                QMessageBox.critical(self, "Recherche MAST", msg),
                self._set_busy("Erreur recherche MAST."),
            ),
            parent=self,
        )
        self._keep_worker(pair)

    def _b_fill(self, rows: list[dict[str, Any]]) -> None:
        self._sat_rows = rows
        self.b_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = (
                "✓" if r.get("ok") else "",
                str(r.get("mission", "")),
                str(r.get("author", "")),
                str(r.get("year", "")),
                str(r.get("exptime", "")),
                str(r.get("target_name", "")),
            )
            for c, v in enumerate(vals):
                self.b_table.setItem(i, c, QTableWidgetItem(v))
        self._set_busy(f"{len(rows)} fichier(s) trouvé(s) sur MAST.")

    def _b_toggle_ok(self, row: int, _col: int) -> None:
        item = self.b_table.item(row, 0)
        if item is None:
            return
        item.setText("" if item.text() else "✓")

    def _b_set_all(self, ok: bool) -> None:
        mark = "✓" if ok else ""
        for r in range(self.b_table.rowCount()):
            item = self.b_table.item(r, 0)
            if item is not None:
                item.setText(mark)

    def _b_download(self) -> None:
        selected: list[int] = []
        for r in range(self.b_table.rowCount()):
            item = self.b_table.item(r, 0)
            if item and item.text():
                if r < len(self._sat_rows):
                    selected.append(int(self._sat_rows[r]["index"]))
                else:
                    selected.append(r)
        if not selected:
            QMessageBox.information(
                self,
                "Aucune sélection",
                "Cochez au moins une ligne (double-clic) puis Télécharger.",
            )
            return
        out_dir = work_subdir("1_RawFiles") / self.b_target.text().strip().replace(" ", "_")

        def work() -> list[str]:
            saved: list[str] = []
            for idx in selected:
                p = download_satellite_lightcurve(idx, out_dir)
                saved.append(str(p))
            return saved

        self._set_busy("Téléchargement MAST…")
        pair = run_in_thread(
            work,
            on_finished=lambda saved: (
                QMessageBox.information(
                    self,
                    "Téléchargement",
                    f"{len(saved)} LC enregistrées :\n{out_dir}",
                ),
                self._set_busy(f"Téléchargements terminés ({len(saved)})."),
            ),
            on_error=lambda msg: QMessageBox.critical(self, "Téléchargement", msg),
            parent=self,
        )
        self._keep_worker(pair)

    # ── B. NASA / AAVSO (widget tab_c ; 2ᵉ onglet UI) ──────────────────────
    def _build_tab_c(self) -> None:
        layout = QVBoxLayout(self.tab_c)
        info = QLabel(
            "Télécharger des observations AAVSO via NASA Exoplanet Watch.\n"
            "Pour le moment, on s'appuie sur les fichiers HOPS-compatibles "
            "(time, flux, flux_err).\n"
            "Téléversez vos propres fichiers ou un export AAVSO/HOPS pour les "
            "inclure dans le pipeline."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        row = QHBoxLayout()
        btn_imp = QPushButton("Importer fichiers HOPS / AAVSO…")
        btn_imp.clicked.connect(self._c_import_files)
        btn_open = QPushButton("Ouvrir le dossier 1_RawFiles…")
        btn_open.clicked.connect(lambda: _open_folder(work_subdir("1_RawFiles")))
        row.addWidget(btn_imp)
        row.addWidget(btn_open)
        row.addStretch(1)
        layout.addLayout(row)
        self.c_imported = QLabel("Aucun fichier importé.")
        self.c_imported.setStyleSheet(muted_label_qss())
        layout.addWidget(self.c_imported)
        layout.addStretch(1)

    def _c_import_files(self) -> None:
        paths = get_open_file_names(
            self,
            "Fichiers AAVSO / HOPS (time flux flux_err)",
            str(work_subdir("1_RawFiles")),
            "HOPS/AAVSO (*.txt *.csv *.dat);;Tous (*.*)",
        )
        if not paths:
            return
        dest = work_subdir("1_RawFiles") / "imports"
        dest.mkdir(parents=True, exist_ok=True)
        n = 0
        for p in paths:
            try:
                lc = read_lightcurve_csv(Path(p))
                out = dest / (Path(p).stem + ".csv")
                arr = np.column_stack([lc["time"], lc["flux"], lc["flux_err"]])
                np.savetxt(
                    out,
                    arr,
                    delimiter=",",
                    header="time_bjd_tdb,flux,flux_err",
                    comments="",
                )
                n += 1
            except Exception as exc:
                logger.exception("Import %s impossible : %s", p, exc)
        self.c_imported.setText(f"{n} fichier(s) importé(s) dans {dest}")

    # ── D. Prepare Data ───────────────────────────────────────────────────
    def _build_tab_d(self) -> None:
        layout = QVBoxLayout(self.tab_d)
        top = QGroupBox("1. Charger une light-curve")
        top_l = QHBoxLayout(top)
        btn = QPushButton("Charger fichier .csv / .txt")
        btn.clicked.connect(self._d_load_lc)
        top_l.addWidget(btn)
        self.d_lc_label = QLabel("Aucun fichier")
        self.d_lc_label.setStyleSheet(muted_label_qss())
        top_l.addWidget(self.d_lc_label)
        top_l.addStretch(1)
        layout.addWidget(top)

        opts = QGroupBox("2. Découpage par cycle (transits attendus)")
        opts_l = QHBoxLayout(opts)
        opts_l.addWidget(QLabel("Demi-fenêtre (heures) :"))
        self.d_window = QDoubleSpinBox()
        self.d_window.setRange(0.5, 48.0)
        self.d_window.setValue(6.0)
        self.d_window.setDecimals(1)
        opts_l.addWidget(self.d_window)
        opts_l.addWidget(QLabel("Ordre polynôme baseline :"))
        self.d_detrend = QSpinBox()
        self.d_detrend.setRange(0, 4)
        self.d_detrend.setValue(2)
        opts_l.addWidget(self.d_detrend)
        btn_slice = QPushButton("Découper en cycles")
        btn_slice.clicked.connect(self._d_slice)
        opts_l.addWidget(btn_slice)
        opts_l.addStretch(1)
        layout.addWidget(opts)

        list_box = QGroupBox("3. Cycles trouvés")
        list_l = QVBoxLayout(list_box)
        self.d_table = QTableWidget(0, 4)
        self.d_table.setHorizontalHeaderLabels(["cycle", "t_expected", "n_points", "file"])
        self.d_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.d_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.d_table.itemSelectionChanged.connect(self._d_plot_selected)
        list_l.addWidget(self.d_table)
        layout.addWidget(list_box, stretch=1)

        btn_open = QPushButton("Ouvrir 2_MidtimesFiles…")
        btn_open.clicked.connect(lambda: _open_folder(work_subdir("2_MidtimesFiles")))
        layout.addWidget(btn_open, alignment=Qt.AlignmentFlag.AlignLeft)

    def _d_load_lc(self) -> None:
        path = get_open_file_name(
            self,
            "Light-curve (time, flux, flux_err)",
            str(work_subdir("1_RawFiles")),
            "CSV/TXT (*.csv *.txt *.dat);;Tous (*.*)",
        )
        if not path:
            return
        try:
            lc = read_lightcurve_csv(Path(path))
            self.raw_lc = lc
            self.raw_lc_path = Path(path)
            self.d_lc_label.setText(Path(path).name)
            self.d_lc_label.setStyleSheet("")
            self._set_busy(f"LC chargée : {len(lc['time'])} points.")
            self._e_show_segment_preview(
                {"cycle": 0, "time": lc["time"], "flux": lc["flux"]},
                title=Path(path).name,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Lecture LC", str(exc))

    def _d_slice(self) -> None:
        if self.raw_lc is None or self.raw_lc_path is None:
            QMessageBox.warning(self, "LC manquante", "Chargez d'abord une light-curve.")
            return
        if not self._a_apply():
            return
        window_h = float(self.d_window.value())
        detrend = int(self.d_detrend.value())
        f, fe = detrend_and_normalize(
            self.raw_lc["time"],
            self.raw_lc["flux"],
            self.raw_lc["flux_err"],
            None,
            poly_order=detrend,
        )
        segments = slice_transits(
            self.raw_lc["time"],
            f,
            fe,
            t0_bjd=self.planet.t0_bjd,
            period_d=self.planet.period_d,
            selection_hours=window_h,
            duration_d=self.planet.duration_d,
        )
        if not segments:
            QMessageBox.information(
                self,
                "Aucun transit",
                "Aucun transit attendu n'a assez de points dans la fenêtre.",
            )
            return
        out_dir = work_subdir("2_MidtimesFiles") / Path(self.raw_lc_path).stem
        out_dir.mkdir(parents=True, exist_ok=True)
        self.segments = segments
        self.segment_paths = []
        self.d_table.setRowCount(0)
        for seg in segments:
            p = save_transit_segment(seg, out_dir)
            self.segment_paths.append(p)
            row = self.d_table.rowCount()
            self.d_table.insertRow(row)
            vals = (
                str(seg["cycle"]),
                f"{seg['t_expected']:.5f}",
                str(len(seg["time"])),
                str(p),
            )
            for c, v in enumerate(vals):
                self.d_table.setItem(row, c, QTableWidgetItem(v))
        self._set_busy(f"{len(segments)} cycle(s) sauvegardé(s) dans {out_dir}")
        if segments:
            self.e_viewer.set_data_segments(segments, select_index=0)

    def _d_plot_selected(self) -> None:
        rows = self.d_table.selectionModel().selectedRows() if self.d_table.selectionModel() else []
        if not rows or not self.segments:
            return
        idx = rows[0].row()
        if 0 <= idx < len(self.segments):
            self.e_viewer.set_data_segments(self.segments, select_index=idx)

    # ── E. Transit Fitter (viewer données / modèle / résidus) ─────────────
    def _build_tab_e(self) -> None:
        layout = QVBoxLayout(self.tab_e)
        cfg = QGroupBox("1. Réglages du fit")
        form = QFormLayout(cfg)
        self.e_filter = QComboBox()
        self.e_filter.addItems(list(SUPPORTED_FILTERS))
        self.e_filter.setCurrentText("TESS")
        form.addRow("Filtre :", self.e_filter)
        self.e_exp = QDoubleSpinBox()
        self.e_exp.setRange(0.0, 3600.0)
        self.e_exp.setDecimals(1)
        form.addRow("Exposition (s) :", self.e_exp)
        self.e_detrend = QSpinBox()
        self.e_detrend.setRange(0, 4)
        self.e_detrend.setValue(1)
        form.addRow("Detrend ordre :", self.e_detrend)
        chk_row = QHBoxLayout()
        self.e_fit_rp = QCheckBox("fit Rp/Rs")
        self.e_fit_rp.setChecked(True)
        self.e_fit_a = QCheckBox("fit a/Rs")
        self.e_fit_inc = QCheckBox("fit inc.")
        chk_row.addWidget(self.e_fit_rp)
        chk_row.addWidget(self.e_fit_a)
        chk_row.addWidget(self.e_fit_inc)
        form.addRow(chk_row)
        self.e_live = QSpinBox()
        self.e_live.setRange(10, 2000)
        self.e_live.setValue(200)
        form.addRow("live points :", self.e_live)
        self.e_dlogz = QDoubleSpinBox()
        self.e_dlogz.setRange(0.01, 5.0)
        self.e_dlogz.setValue(0.5)
        self.e_dlogz.setDecimals(2)
        form.addRow("dlogz :", self.e_dlogz)
        layout.addWidget(cfg)

        row = QHBoxLayout()
        btn_folder = QPushButton("Charger dossier de cycles…")
        btn_folder.clicked.connect(self._e_load_folder)
        btn_run = QPushButton("Lancer fits (batman+ultranest)")
        btn_run.clicked.connect(self._e_run_fits)
        btn_save = QPushButton("Enregistrer mid-times…")
        btn_save.clicked.connect(self._e_save_midtimes)
        row.addWidget(btn_folder)
        row.addWidget(btn_run)
        row.addWidget(btn_save)
        row.addStretch(1)
        layout.addLayout(row)

        split = QSplitter(Qt.Orientation.Vertical)
        list_box = QGroupBox("2. Résultats")
        list_l = QVBoxLayout(list_box)
        self.e_table = QTableWidget(0, 7)
        self.e_table.setHorizontalHeaderLabels(
            ["cycle", "t0_bjd", "err_minus", "err_plus", "rp_over_rs", "chi2_red", "n_points"]
        )
        self.e_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.e_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.e_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.e_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.e_table.itemSelectionChanged.connect(self._e_on_result_select)
        list_l.addWidget(self.e_table)
        split.addWidget(list_box)

        plot_box = QGroupBox("3. Données + modèle + résidus")
        plot_l = QVBoxLayout(plot_box)
        self.e_viewer = TransitFitViewer(title="Transit Fitter")
        self.e_viewer.cycle_changed.connect(self._e_on_viewer_cycle)
        plot_l.addWidget(self.e_viewer)
        split.addWidget(plot_box)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)
        layout.addWidget(split, stretch=1)

    def _e_show_segment_preview(self, seg: dict, *, title: str = "") -> None:
        """Aperçu d'une seule LC (import C) dans le viewer E."""
        payload = {
            "cycle": int(seg.get("cycle", 0)),
            "time": np.asarray(seg["time"], dtype=float),
            "flux": np.asarray(seg["flux"], dtype=float),
        }
        self.e_viewer.set_data_segments([payload], select_index=0)
        if title:
            self.e_viewer.plot_main.setTitle(title)

    def _e_load_folder(self) -> None:
        d = get_existing_directory(
            self, "Dossier des cycles (étape D)", str(work_subdir("2_MidtimesFiles"))
        )
        if not d:
            return
        files = sorted(Path(d).glob("cycle_*.csv"))
        if not files:
            QMessageBox.information(self, "Aucun cycle", f"Aucun cycle_*.csv dans {d}")
            return
        self.segment_paths = files
        self.segments = []
        self.fit_results = []
        self.e_table.setRowCount(0)
        for fp in files:
            try:
                lc = read_lightcurve_csv(fp)
                stem = fp.stem
                try:
                    cycle = int(stem.split("_")[-1])
                except Exception:
                    cycle = 0
                self.segments.append(
                    {
                        "cycle": cycle,
                        "t_expected": float(np.median(lc["time"])),
                        "time": lc["time"],
                        "flux": lc["flux"],
                        "flux_err": lc["flux_err"],
                    }
                )
            except Exception as exc:
                logger.exception("Lecture %s impossible : %s", fp, exc)
        self._set_busy(f"{len(self.segments)} cycle(s) chargé(s) depuis {d}")
        if self.segments:
            self.e_viewer.set_data_segments(self.segments, select_index=0)

    def _e_run_fits(self) -> None:
        if not self.segments:
            QMessageBox.warning(self, "Aucun cycle", "Chargez ou découpez des cycles d'abord.")
            return
        if not self._a_apply():
            return
        filt = self.e_filter.currentText()
        exp_s = float(self.e_exp.value())
        detrend = int(self.e_detrend.value())
        live = int(self.e_live.value())
        dlogz = float(self.e_dlogz.value())
        fit_rp = self.e_fit_rp.isChecked()
        fit_a = self.e_fit_a.isChecked()
        fit_inc = self.e_fit_inc.isChecked()
        planet = self.planet
        segments = list(self.segments)

        self.fit_results = []
        self.e_table.setRowCount(0)
        self._set_busy(f"Fit de {len(segments)} cycle(s) en cours…")

        def work() -> list[TransitFitResult]:
            results: list[TransitFitResult] = []
            for seg in segments:
                res = fit_transit_batman_ultranest(
                    time=seg["time"],
                    flux=seg["flux"],
                    flux_err=seg["flux_err"],
                    planet=planet,
                    cycle=int(seg["cycle"]),
                    filter_ui=filt,
                    fit_rp=fit_rp,
                    fit_a_rs=fit_a,
                    fit_inc=fit_inc,
                    detrend_order=detrend,
                    exp_time_s=exp_s,
                    min_num_live_points=live,
                    dlogz=dlogz,
                )
                results.append(res)
            return results

        pair = run_in_thread(
            work,
            on_finished=self._e_on_fits_done,
            on_error=lambda msg: (
                QMessageBox.critical(self, "Fit", msg),
                self._set_busy("Fit : échec."),
            ),
            parent=self,
        )
        self._keep_worker(pair)

    def _e_on_fits_done(self, results: list[TransitFitResult]) -> None:
        self.fit_results = list(results)
        self.e_table.setRowCount(0)
        for res in self.fit_results:
            self._e_add_row(res)
        self._set_busy(f"Fits terminés : {len(self.fit_results)} résultat(s).")
        if self.fit_results:
            self.e_viewer.set_fit_results(self.fit_results, select_index=0)
            self.e_table.blockSignals(True)
            self.e_table.selectRow(0)
            self.e_table.blockSignals(False)

    def _e_add_row(self, res: TransitFitResult) -> None:
        row = self.e_table.rowCount()
        self.e_table.insertRow(row)
        vals = (
            str(res.cycle),
            f"{res.t0_bjd:.6f}",
            f"{res.t0_err_minus * 24 * 60:.2f}m",
            f"{res.t0_err_plus * 24 * 60:.2f}m",
            f"{res.rp_over_rs:.5f}",
            f"{res.chi2_red:.2f}",
            str(res.n_points),
        )
        for c, v in enumerate(vals):
            self.e_table.setItem(row, c, QTableWidgetItem(v))

    def _e_on_result_select(self) -> None:
        rows = self.e_table.selectionModel().selectedRows() if self.e_table.selectionModel() else []
        if not rows:
            return
        idx = rows[0].row()
        if self.fit_results and 0 <= idx < len(self.fit_results):
            self.e_viewer.select_index(idx)
            return
        if 0 <= idx < len(self.segments):
            self.e_viewer.set_data_segments(self.segments, select_index=idx)

    def _e_on_viewer_cycle(self, index: int) -> None:
        """Synchronise la sélection tableau ↔ combo Cycle N."""
        if not self.fit_results:
            return
        if 0 <= index < self.e_table.rowCount():
            self.e_table.blockSignals(True)
            self.e_table.selectRow(index)
            self.e_table.blockSignals(False)

    def _e_save_midtimes(self) -> None:
        if not self.fit_results:
            return
        out = get_save_file_name(
            self,
            "Enregistrer mid-times",
            str(
                work_subdir("3_MidTimes")
                / f"midtimes_{self.planet.name.replace(' ', '_') or 'planet'}.csv"
            ),
            "CSV (*.csv)",
        )
        if not out:
            return
        save_midtimes(self.fit_results, Path(out))
        self._set_busy(f"{len(self.fit_results)} mid-time(s) enregistrés : {out}")

    # ── I. Phase Curve / Albedo (Welsh et al. 2010) ───────────────────────
    def _build_tab_i(self) -> None:
        layout = QVBoxLayout(self.tab_i)
        note = QLabel(
            "Courbe de phase / albedo (échelle Welsh φ=0.5 = étoile seule). "
            "Ne remplace pas le détrending local des transits (onglet E)."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        layout.addWidget(note)

        top = QHBoxLayout()
        btn_raw = QPushButton("Utiliser LC chargée (A/D)")
        btn_raw.clicked.connect(self._i_use_raw_lc)
        btn_csv = QPushButton("Charger CSV time,flux…")
        btn_csv.clicked.connect(self._i_load_csv)
        btn_upd = QPushButton("Mettre à jour le modèle")
        btn_upd.clicked.connect(self._i_redraw)
        top.addWidget(btn_raw)
        top.addWidget(btn_csv)
        top.addWidget(btn_upd)
        top.addStretch(1)
        layout.addLayout(top)

        opts = QGroupBox("1. Préparation (protocole type Welsh)")
        opts_l = QHBoxLayout(opts)
        self.i_cubic = QCheckBox("Détrend cubique global (masque transit)")
        self.i_cubic.setChecked(True)
        self.i_norm05 = QCheckBox("Normaliser à φ=0.5 (mi-occultation)")
        self.i_norm05.setChecked(True)
        self.i_zoom = QCheckBox("Zoom hors-transit (ppm)")
        self.i_zoom.setChecked(True)
        self.i_nbins = QSpinBox()
        self.i_nbins.setRange(10, 400)
        self.i_nbins.setValue(80)
        for w in (self.i_cubic, self.i_norm05, self.i_zoom):
            w.stateChanged.connect(lambda *_: self._i_redraw())
            opts_l.addWidget(w)
        opts_l.addWidget(QLabel("Bins :"))
        opts_l.addWidget(self.i_nbins)
        opts_l.addStretch(1)
        layout.addWidget(opts)

        params = QGroupBox("2. Paramètres modèle (A_g, redistrib., ellipsoïdal, occultation)")
        form = QGridLayout(params)
        self.i_ag = self._i_make_slider(0.0, 1.0, 0.18, 1000)
        self.i_red = self._i_make_slider(0.0, 1.0, 0.35, 100)
        self.i_ell = self._i_make_slider(0.0, 150.0, 37.3, 10)
        self.i_occ = self._i_make_slider(0.0, 300.0, 85.8, 10)
        self.i_night = self._i_make_slider(0.0, 150.0, 22.1, 10)
        self.i_tr = self._i_make_slider(0.0, 20000.0, 6700.0, 1)
        self.i_offset = self._i_make_slider(-0.15, 0.15, 0.0, 1000)
        rows = [
            ("A_g (albédo géom.)", self.i_ag, "{:.3f}"),
            ("Redistribution", self.i_red, "{:.2f}"),
            ("Ellipsoïdal [ppm]", self.i_ell, "{:.1f}"),
            ("Occultation [ppm]", self.i_occ, "{:.1f}"),
            ("Face nuit [ppm]", self.i_night, "{:.1f}"),
            ("Transit [ppm]", self.i_tr, "{:.0f}"),
            ("Offset hot-spot", self.i_offset, "{:.3f}"),
        ]
        self._i_slider_labels: dict[QSlider, QLabel] = {}
        for r, (lab, slider, fmt) in enumerate(rows):
            form.addWidget(QLabel(lab), r, 0)
            form.addWidget(slider, r, 1)
            val_lbl = QLabel()
            self._i_slider_labels[slider] = val_lbl
            form.addWidget(val_lbl, r, 2)
            slider.valueChanged.connect(
                lambda _v, s=slider, f=fmt: self._i_on_slider(s, f)
            )
            self._i_on_slider(slider, fmt)
        form.setColumnStretch(1, 1)

        decomp = QHBoxLayout()
        decomp.addWidget(QLabel("Décomposition :"))
        self.i_show_total = QCheckBox("Total")
        self.i_show_total.setChecked(True)
        self.i_show_ell = QCheckBox("Ellipsoïdal seul")
        self.i_show_ell.setChecked(True)
        self.i_show_planet = QCheckBox("Phase planétaire")
        self.i_show_planet.setChecked(True)
        for w in (self.i_show_total, self.i_show_ell, self.i_show_planet):
            w.stateChanged.connect(lambda *_: self._i_redraw())
            decomp.addWidget(w)
        decomp.addStretch(1)
        form.addLayout(decomp, len(rows), 0, 1, 3)
        layout.addWidget(params)

        self.i_plot = pg.PlotWidget(title="Phase Curve / Albedo (Welsh-like)")
        self.i_plot.setLabel("bottom", "Phase orbitale (0 = transit, 0.5 = occultation)")
        self.i_plot.setLabel("left", "Flux − 1 [ppm]")
        self.i_plot.addLegend(offset=(10, 10))
        self.i_plot.showGrid(x=True, y=True, alpha=0.2)
        layout.addWidget(self.i_plot, stretch=1)

        self.i_summary = QLabel(
            "Chargez une LC ou ajustez les sliders pour visualiser ellipsoïdal vs phase planétaire."
        )
        self.i_summary.setWordWrap(True)
        self.i_summary.setStyleSheet(muted_label_qss())
        layout.addWidget(self.i_summary)
        self._i_redraw()

    def _i_make_slider(self, vmin: float, vmax: float, value: float, scale: int) -> QSlider:
        s = QSlider(Qt.Orientation.Horizontal)
        s.setMinimum(int(vmin * scale))
        s.setMaximum(int(vmax * scale))
        s.setValue(int(value * scale))
        s.setProperty("scale", scale)
        s.setProperty("vmin", vmin)
        return s

    def _i_slider_value(self, slider: QSlider) -> float:
        scale = int(slider.property("scale") or 1)
        return float(slider.value()) / float(scale)

    def _i_on_slider(self, slider: QSlider, fmt: str) -> None:
        lbl = self._i_slider_labels.get(slider)
        if lbl is not None:
            lbl.setText(fmt.format(self._i_slider_value(slider)))
        self._i_redraw_timer.start()

    def _i_params(self) -> PhaseCurveParams:
        return PhaseCurveParams(
            a_g=self._i_slider_value(self.i_ag),
            redistribution=self._i_slider_value(self.i_red),
            ellipsoidal_ppm=self._i_slider_value(self.i_ell),
            occultation_ppm=self._i_slider_value(self.i_occ),
            nightside_ppm=self._i_slider_value(self.i_night),
            transit_depth_ppm=self._i_slider_value(self.i_tr),
            phase_offset=self._i_slider_value(self.i_offset),
        )

    def _i_use_raw_lc(self) -> None:
        if self.raw_lc is None:
            QMessageBox.warning(
                self,
                "Aucune LC",
                "Chargez d'abord une courbe via l'onglet A (Satellite) ou D (Prepare Data).",
            )
            return
        self._i_time = np.asarray(self.raw_lc["time"], dtype=float)
        self._i_flux_raw = np.asarray(self.raw_lc["flux"], dtype=float).copy()
        fe = self.raw_lc.get("flux_err")
        self._i_flux_err = np.asarray(fe, dtype=float) if fe is not None else None
        self._i_prepare_phase()
        self._set_busy(f"Phase curve : LC workflow ({self._i_time.size} points).")
        self._i_redraw()

    def _i_load_csv(self) -> None:
        path = get_open_file_name(
            self,
            "Courbe de lumière (time, flux [, err])",
            str(default_work_root()),
            "CSV / TXT (*.csv *.txt);;Tous (*.*)",
        )
        if not path:
            return
        try:
            lc = read_lightcurve_csv(Path(path))
        except Exception as exc:
            QMessageBox.critical(self, "Lecture", str(exc))
            return
        self._i_time = lc["time"]
        self._i_flux_raw = np.asarray(lc["flux"], dtype=float).copy()
        self._i_flux_err = lc["flux_err"]
        self._i_prepare_phase()
        self._set_busy(f"Phase curve : {Path(path).name} ({self._i_time.size} points).")
        self._i_redraw()

    def _i_prepare_phase(self) -> None:
        if self._i_time is None or self._i_flux_raw is None:
            self._i_phase = None
            self._i_flux = None
            return
        period = (
            float(self.planet.period_d)
            if self.planet.period_d > 0
            else float(HAT_P_7_WELSH_2010["period_d"])
        )
        t0 = float(self.planet.t0_bjd)
        ph = orbital_phase(self._i_time, t0, period)
        flux = np.asarray(self._i_flux_raw, dtype=float).copy()
        if self.i_cubic.isChecked():
            flux, _ = cubic_detrend_global(self._i_time, flux, ph)
        if self.i_norm05.isChecked():
            flux, scale = normalize_at_phase(flux, ph, target_phase=0.5, half_window=0.02)
            self._i_norm_scale = scale
        else:
            self._i_norm_scale = 1.0
        self._i_phase = ph
        self._i_flux = flux

    def _i_redraw(self) -> None:
        if not hasattr(self, "i_plot"):
            return
        if self._i_time is not None and self._i_flux_raw is not None:
            self._i_prepare_phase()

        params = self._i_params()
        model = model_grid(params, n=900)
        zoom = self.i_zoom.isChecked()

        def _y(arr: np.ndarray) -> np.ndarray:
            a = np.asarray(arr, dtype=float)
            return (a - 1.0) * 1e6 if zoom else a

        self.i_plot.clear()
        self.i_plot.setLabel("left", "Flux − 1 [ppm]" if zoom else "Flux relatif")
        title = self.planet.name or "Phase curve"
        self.i_plot.setTitle(f"{title} — Phase Curve / Albedo (Welsh-like)")

        if self._i_phase is not None and self._i_flux is not None:
            self.i_plot.plot(
                self._i_phase,
                _y(self._i_flux),
                pen=None,
                symbol="o",
                symbolSize=3,
                symbolBrush=(160, 160, 160, 80),
                name="points",
            )
            binned = phase_fold_bin(
                self._i_phase,
                self._i_flux,
                n_bins=int(self.i_nbins.value()),
                flux_err=self._i_flux_err,
            )
            yerr = binned["flux_err"] * (1e6 if zoom else 1.0)
            err = pg.ErrorBarItem(
                x=binned["phase"],
                y=_y(binned["flux"]),
                height=2.0 * yerr,
                beam=0.01,
                pen=pg.mkPen("#1f77b4"),
            )
            self.i_plot.addItem(err)
            self.i_plot.plot(
                binned["phase"],
                _y(binned["flux"]),
                pen=None,
                symbol="o",
                symbolSize=6,
                symbolBrush="#1f77b4",
                name="binned",
            )

        if self.i_show_total.isChecked():
            self.i_plot.plot(
                model["phase"], _y(model["total"]), pen=pg.mkPen("k", width=2), name="modèle total"
            )
        if self.i_show_ell.isChecked():
            self.i_plot.plot(
                model["phase"],
                _y(1.0 + model["ellipsoidal"]),
                pen=pg.mkPen("#d62728", width=1.5, style=Qt.PenStyle.DashLine),
                name="ellipsoïdal (~2P)",
            )
        if self.i_show_planet.isChecked():
            self.i_plot.plot(
                model["phase"],
                _y(1.0 + model["planetary"]),
                pen=pg.mkPen("#2ca02c", width=1.5, style=Qt.PenStyle.DotLine),
                name="phase planétaire",
            )

        self.i_summary.setText(
            f"A_g={params.a_g:.3f} · redistrib.={params.redistribution:.2f} · "
            f"ellipsoïdal={params.ellipsoidal_ppm:.1f} ppm · occultation={params.occultation_ppm:.1f} ppm · "
            f"nuit={params.nightside_ppm:.1f} ppm"
            + (f" · norme φ=0.5 scale={self._i_norm_scale:.6g}" if self.i_norm05.isChecked() else "")
            + "  |  Réf. Welsh et al. 2010 (ne pas confondre avec detrend local E)."
        )


class PhotometryExoplanetsTab(QWidget):
    """Onglet : HOPS (gauche, panneau Qt/QProcess) + ExTTV (droite, A–I)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.data_analysis_tab: ExoplanetPieWorkflowTab | None = None
        self.hops_panel: HopsPanel | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        add_manual_help_header(root, "4-photométrie-exoplanètes", self)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, stretch=1)

        # ── Gauche : HOPS intégré Qt ──────────────────────────────────────
        self.hops_panel = HopsPanel(
            self, npoap_root=Path(__file__).resolve().parent.parent
        )
        splitter.addWidget(self.hops_panel)

        # ── Droite : ExTTV (A–I, dont Phase Curve) ────────────────────────
        right = QWidget()
        right_l = QVBoxLayout(right)
        right_l.setContentsMargins(2, 2, 2, 2)
        workflow_box = QGroupBox(
            "ExTTV — exploration des TTV (batman · UltraNest · ExoTETHyS · Phase Curve)"
        )
        wf_l = QVBoxLayout(workflow_box)
        try:
            self.data_analysis_tab = ExoplanetPieWorkflowTab(workflow_box)
            wf_l.addWidget(self.data_analysis_tab)
        except Exception as exc:
            logger.exception("ExTTV workflow indisponible")
            err = QLabel(f"ExTTV workflow indisponible :\n{exc}")
            err.setWordWrap(True)
            err.setStyleSheet("color: #C45C5C;")
            wf_l.addWidget(err)
        right_l.addWidget(workflow_box)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([420, 780])

    # Compat API (si d'autres modules appellent encore ces noms)
    def launch_hops(self) -> None:
        if self.hops_panel is not None:
            self.hops_panel.launch()

    def reset_hops(self) -> None:
        if self.hops_panel is not None:
            self.hops_panel.reset()

    def install_hops_from_zip(self) -> None:
        if self.hops_panel is not None:
            self.hops_panel.install_from_zip()
