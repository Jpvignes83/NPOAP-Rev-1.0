# -*- coding: utf-8 -*-
"""Occultations Qt (phase 6a) — SORA prédictions, PyMovie, analyse LC.

Remplace le stub ``_PlaceholderTab``. Pas de Tk embarqué. Carte = PNG SORA dans QLabel.
"""

from __future__ import annotations

import json
import logging
import subprocess
import webbrowser
from datetime import timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None  # type: ignore[misc, assignment]

import config
from core.sora_ephemeris import (
    format_prediction_table,
    run_occultation_prediction,
    try_import_sora,
)
from gui_qt.helpers.filedialog import get_existing_directory, get_open_file_name, get_save_file_name
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)


def _open_url(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _default_pymovie_conda_root() -> str:
    return str(Path.home() / ".conda" / "envs" / "pymovie")


def _python_exe_in_conda_env(root: Path) -> Optional[Path]:
    if not root.is_dir():
        return None
    win_py = root / "python.exe"
    if win_py.is_file():
        return win_py
    nix_py = root / "bin" / "python"
    if nix_py.is_file():
        return nix_py
    return None


def _observatory_zoneinfo():
    if ZoneInfo is None:
        return timezone.utc, "UTC (zoneinfo indisponible)"
    o = getattr(config, "OBSERVATORY", None) or {}
    raw = str(o.get("timezone", "") or "").strip()
    if not raw:
        return ZoneInfo("UTC"), "UTC"
    try:
        return ZoneInfo(raw), raw
    except Exception:
        pass
    aliases = {
        "santiago, chili": "America/Santiago",
        "chili": "America/Santiago",
        "chile": "America/Santiago",
    }
    key = raw.lower()
    if key in aliases:
        try:
            return ZoneInfo(aliases[key]), aliases[key]
        except Exception:
            pass
    return ZoneInfo("UTC"), f"UTC (fuseau inconnu : {raw!r})"


def _observatory_snapshot_from_config():
    o = getattr(config, "OBSERVATORY", None) or {}
    name = str(o.get("name", "") or "").strip() or "Site"
    lat = o.get("latitude", o.get("lat", 0.0))
    lon = o.get("longitude", o.get("lon", 0.0))
    elev = o.get("elevation", o.get("elev", 0.0))
    try:
        lat_f = float(lat)
    except (TypeError, ValueError):
        lat_f = 0.0
    try:
        lon_f = float(lon)
    except (TypeError, ValueError):
        lon_f = 0.0
    try:
        elev_f = float(elev)
    except (TypeError, ValueError):
        elev_f = 0.0
    return name, lon_f, lat_f, elev_f


def _ephemeris_error_mas_for_map(row) -> Optional[float]:
    try:
        meta = getattr(getattr(row, "table", None), "meta", None) or {}
        era = meta.get("error_ra")
        ede = meta.get("error_dec")
        if era is None and ede is None:
            return None
        vals = [float(v) for v in (era, ede) if v is not None]
        if not vals:
            return None
        return float(max(vals))
    except Exception:
        return None


def _sharpcap_event_params(row, event_label: str) -> dict:
    ep = row["Epoch"]
    if hasattr(ep, "isscalar") and not ep.isscalar:
        ep = ep[0]
    dt_utc = ep.utc.to_datetime(timezone=timezone.utc)
    tz, tz_note = _observatory_zoneinfo()
    dt_loc = dt_utc.astimezone(tz)
    dt_loc_start = dt_loc - timedelta(minutes=2)
    tbl = getattr(row, "table", None)
    meta = getattr(tbl, "meta", None) or {}
    object_name = str(meta.get("name", "") or "").strip()
    if not object_name and " \u2014 " in event_label:
        object_name = event_label.split(" \u2014 ", 1)[0].strip()
    if not object_name:
        object_name = "Occultation"
    duration_s = 300
    try:
        vel_km_s = abs(float(row["Vel"]))
        rad_km = float(meta.get("radius", 500))
        if vel_km_s > 1e-6:
            maxdur_s = 2.0 * rad_km / vel_km_s
            duration_s = int(max(90, min(3600, maxdur_s * 2.0 + 120.0)))
    except (TypeError, ValueError, KeyError):
        duration_s = 300
    return {
        "object_name": object_name,
        "duration_s": duration_s,
        "iso_utc": dt_utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "iso_loc": dt_loc.strftime("%Y-%m-%d %H:%M:%S"),
        "start_local_hms": dt_loc_start.strftime("%H:%M:%S"),
        "tz_note": tz_note,
    }


class OccultationsTab(QWidget):
    """Occultations : SORA prédictions, PyMovie, analyse LC (phase 6a)."""

    _MAX_PREDICTION_BODIES = 20

    def __init__(
        self,
        parent: QWidget | None = None,
        night_observation_tab=None,
    ) -> None:
        super().__init__(parent)
        self._project_root = Path(__file__).resolve().parent.parent
        self._npoap_dir = Path.home() / ".npoap"
        try:
            self._npoap_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        self._pymovie_settings_path = self._npoap_dir / "occultations_pymovie.json"
        self._pred_map_prefs_path = self._npoap_dir / "sora_prediction_map_prefs.json"
        self._pymovie_conda_root = _default_pymovie_conda_root()
        self._load_pymovie_settings()
        self._pymovie_proc: Optional[subprocess.Popen] = None
        self._pyote_proc: Optional[subprocess.Popen] = None
        self._night_observation_tab = night_observation_tab
        self._pred_occ_labels: list[str] = []
        self._pred_occ_rows: list[Any] = []
        self._pred_last_map_png_path: Optional[Path] = None
        self._pred_thread = None
        self._sora_lc_obj = None
        self._sora_lc_fit = None
        self._sora_lc_detect = None
        self._lc_thread = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "13-occultations-sora-pymovie-analyse", self)
        nb = QTabWidget()
        root.addWidget(nb)

        f_pred = QWidget()
        f_pym = QWidget()
        f_ana = QWidget()
        nb.addTab(f_pred, "1. SORA — Prédictions")
        nb.addTab(f_pym, "2. Photométrie PyMovie")
        nb.addTab(f_ana, "3. Analyse SORA")
        self._build_sora_prediction_panel(f_pred)
        self._build_pymovie_panel(f_pym)
        self._build_sora_analysis_panel(f_ana)

    def set_night_observation_tab(self, tab) -> None:
        self._night_observation_tab = tab

    # ----- helpers -----

    @staticmethod
    def _pred_parse_float(raw: str, default: float) -> float:
        try:
            return float((raw or "").strip().replace(",", "."))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _pred_parse_int(raw: str, default: int) -> int:
        try:
            return int(float((raw or "").strip().replace(",", ".")))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _pred_row_epoch_label(tab, j) -> str:
        try:
            ep = tab["Epoch"][j]
            if hasattr(ep, "iso"):
                s = ep.iso
                if hasattr(s, "value"):
                    s = s.value
                return str(s).replace("T", " ")
            return str(ep)
        except Exception:
            return f"#{j}"

    def _link_row(self, parent_layout: QVBoxLayout, label: str, url: str) -> None:
        row = QHBoxLayout()
        row.addWidget(QLabel(label))
        btn = QPushButton("Ouvrir")
        btn.setMaximumWidth(80)
        btn.clicked.connect(lambda _=False, u=url: _open_url(u))
        row.addWidget(btn)
        row.addStretch(1)
        parent_layout.addLayout(row)

    # ----- prediction panel -----

    def _build_sora_prediction_panel(self, parent: QWidget) -> None:
        lay = QVBoxLayout(parent)
        title = QLabel("SORA — prédictions / éphémérides")
        title.setStyleSheet("font-weight: 600;")
        lay.addWidget(title)

        split = QSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(split, 1)

        left = QWidget()
        left_l = QVBoxLayout(left)
        left_l.setContentsMargins(0, 0, 4, 0)

        if self._night_observation_tab is not None:
            btn_imp = QPushButton("Importer depuis Observation de la Nuit")
            btn_imp.clicked.connect(self._pred_import_from_night)
            left_l.addWidget(btn_imp)

        ff = QGroupBox("Paramètres de prédiction")
        form = QFormLayout(ff)
        self._pred_body = QLineEdit("136199")
        form.addRow("Corps unique (si liste vide)", self._pred_body)
        self._pred_body_list = QPlainTextEdit("136199\nEuropa\nPluto\n")
        self._pred_body_list.setMaximumHeight(100)
        form.addRow("Liste de corps", self._pred_body_list)
        self._pred_t0 = QLineEdit("2026-04-01T00:00:00")
        self._pred_t1 = QLineEdit("2026-04-02T00:00:00")
        form.addRow("Début (UTC, ISO)", self._pred_t0)
        form.addRow("Fin (UTC, ISO)", self._pred_t1)
        self._pred_mag = QLineEdit()
        form.addRow("Mag. limite (optionnel)", self._pred_mag)
        self._pred_step = QLineEdit("60")
        self._pred_divs = QLineEdit("1")
        form.addRow("Pas (s)", self._pred_step)
        form.addRow("Divs", self._pred_divs)
        self._pred_cat = QComboBox()
        self._pred_cat.addItems(["gaiadr3", "gaiaedr3", "gaiadr2", "ucac4"])
        form.addRow("Catalogue", self._pred_cat)

        obs = QGroupBox("Site (config — Accueil)")
        of = QFormLayout(obs)
        self._pred_site_name = QLabel("—")
        self._pred_site_lon = QLabel("—")
        self._pred_site_lat = QLabel("—")
        self._pred_site_h = QLabel("—")
        of.addRow("Nom", self._pred_site_name)
        of.addRow("Longitude (°)", self._pred_site_lon)
        of.addRow("Latitude (°)", self._pred_site_lat)
        of.addRow("Altitude", self._pred_site_h)
        form.addRow(obs)
        left_l.addWidget(ff)

        btn_row = QHBoxLayout()
        btn_run = QPushButton("Lancer la prédiction")
        btn_run.clicked.connect(self._pred_run)
        btn_row.addWidget(btn_run)
        self._pred_map_btn = QPushButton("Voir la carte")
        self._pred_map_btn.clicked.connect(self._pred_show_occ_map)
        btn_row.addWidget(self._pred_map_btn)
        btn_txt = QPushButton("Exporter table (TXT)")
        btn_txt.clicked.connect(self._pred_export_table_txt)
        btn_row.addWidget(btn_txt)
        btn_scs = QPushButton("Exporter SharpCap (.scs)")
        btn_scs.clicked.connect(self._pred_export_sharpcap_scs)
        btn_row.addWidget(btn_scs)
        left_l.addLayout(btn_row)

        self._sora_pred_status = QLabel("")
        self._sora_pred_status.setWordWrap(True)
        self._sora_pred_status.setStyleSheet(muted_label_qss())
        left_l.addWidget(self._sora_pred_status)

        rf = QGroupBox("Résultat")
        rl = QVBoxLayout(rf)
        self._pred_result = QPlainTextEdit()
        self._pred_result.setReadOnly(True)
        self._pred_result.setPlainText("Résultat affiché ici après « Lancer la prédiction ».")
        font = self._pred_result.font()
        font.setFamily("Consolas")
        font.setPointSize(8)
        self._pred_result.setFont(font)
        rl.addWidget(self._pred_result)
        left_l.addWidget(rf, 1)

        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right = QWidget()
        right_l = QVBoxLayout(right)
        map_lf = QGroupBox("Carte d'occultation")
        ml = QVBoxLayout(map_lf)
        ev = QHBoxLayout()
        ev.addWidget(QLabel("Occultation :"))
        self._pred_occ_combo = QComboBox()
        ev.addWidget(self._pred_occ_combo, 1)
        ml.addLayout(ev)

        opt = QGroupBox("Options carte")
        oform = QFormLayout(opt)
        self._pred_map_res = QSpinBox()
        self._pred_map_res.setRange(1, 3)
        self._pred_map_res.setValue(2)
        oform.addRow("Résolution Cartopy", self._pred_map_res)
        self._pred_map_zoom = QLineEdit("4")
        oform.addRow("Zoom", self._pred_map_zoom)
        self._pred_map_states = QCheckBox("Frontières (states)")
        self._pred_map_states.setChecked(True)
        self._pred_map_labels = QCheckBox("Légendes (labels)")
        self._pred_map_labels.setChecked(True)
        oform.addRow(self._pred_map_states)
        oform.addRow(self._pred_map_labels)
        self._pred_map_style = QSpinBox()
        self._pred_map_style.setRange(1, 2)
        self._pred_map_style.setValue(1)
        oform.addRow("Style (1=N&B, 2=couleur)", self._pred_map_style)
        self._pred_map_dpi = QLineEdit("120")
        oform.addRow("DPI", self._pred_map_dpi)
        self._pred_map_fmt = QComboBox()
        self._pred_map_fmt.addItems(["png", "pdf"])
        oform.addRow("Format", self._pred_map_fmt)
        self._pred_map_size_w = QLineEdit("42")
        self._pred_map_size_h = QLineEdit("44")
        sz = QHBoxLayout()
        sz.addWidget(self._pred_map_size_w)
        sz.addWidget(QLabel("×"))
        sz.addWidget(self._pred_map_size_h)
        oform.addRow("Taille (cm)", sz)
        self._pred_map_alpha = QLineEdit("0.2")
        oform.addRow("Alpha ombre", self._pred_map_alpha)
        self._pred_map_meridian = QLineEdit("30")
        self._pred_map_parallels = QLineEdit("30")
        oform.addRow("Méridien (°)", self._pred_map_meridian)
        oform.addRow("Parallèles (°)", self._pred_map_parallels)
        ml.addWidget(opt)

        self._pred_map_placeholder = QLabel(
            "Lancez une prédiction, sélectionnez une occultation, puis « Voir la carte »."
        )
        self._pred_map_placeholder.setWordWrap(True)
        self._pred_map_placeholder.setStyleSheet(muted_label_qss())
        ml.addWidget(self._pred_map_placeholder)
        self._pred_map_image = QLabel()
        self._pred_map_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pred_map_image.setMinimumHeight(280)
        ml.addWidget(self._pred_map_image, 1)
        right_l.addWidget(map_lf)
        right_scroll.setWidget(right)

        split.addWidget(left)
        split.addWidget(right_scroll)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)

        self._pred_load_map_prefs()
        self._refresh_pred_observatory_labels()

    def _refresh_pred_observatory_labels(self) -> None:
        name, lon, lat, h = _observatory_snapshot_from_config()
        self._pred_site_name.setText(name)
        self._pred_site_lon.setText(f"{lon:.6f}")
        self._pred_site_lat.setText(f"{lat:.6f}")
        self._pred_site_h.setText(f"{h:.1f} m")

    def _pred_collect_bodies(self) -> list[str]:
        raw = self._pred_body_list.toPlainText()
        lines = [
            ln.strip()
            for ln in raw.splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        if lines:
            return lines[: self._MAX_PREDICTION_BODIES]
        one = self._pred_body.text().strip()
        return [one] if one else []

    def _pred_import_from_night(self) -> None:
        tab = self._night_observation_tab
        if tab is None:
            self._sora_pred_status.setText("Import nuit : onglet non disponible.")
            return
        try:
            bodies, time_beg, time_end, _, _, _, _ = tab.get_export_bundle_for_sora()
        except Exception as ex:
            logger.error("Import nuit : %s", ex, exc_info=True)
            self._sora_pred_status.setText(f"Import nuit : erreur — {ex}")
            return
        if not bodies:
            self._sora_pred_status.setText(
                "Import nuit : aucun astéroïde ou comète coché (type asteroid/comet)."
            )
            return
        if not time_beg or not time_end:
            self._sora_pred_status.setText("Import nuit : date d'observation invalide.")
            return
        if len(bodies) > self._MAX_PREDICTION_BODIES:
            bodies = bodies[: self._MAX_PREDICTION_BODIES]
        self._pred_body_list.setPlainText("\n".join(bodies) + "\n")
        self._pred_t0.setText(time_beg)
        self._pred_t1.setText(time_end)
        if not self._pred_mag.text().strip():
            self._pred_mag.setText("16")
        self._refresh_pred_observatory_labels()
        self._sora_pred_status.setText(
            f"Import nuit : {len(bodies)} corps, {time_beg} → {time_end}."
        )

    def _pred_run(self) -> None:
        ok, msg = try_import_sora()
        if not ok:
            self._sora_pred_status.setText(
                f"SORA non disponible : {msg}. pip install -r requirements.txt"
            )
            return
        mag_raw = self._pred_mag.text().strip()
        mag_lim = None
        if mag_raw:
            try:
                mag_lim = float(mag_raw.replace(",", "."))
            except ValueError:
                self._sora_pred_status.setText("Mag. limite invalide.")
                return
        try:
            step = float(self._pred_step.text().replace(",", "."))
            divs = int(self._pred_divs.text().strip())
        except ValueError:
            self._sora_pred_status.setText("Pas (s) et divs : valeurs numériques requises.")
            return

        self._refresh_pred_observatory_labels()
        obs_name, lon, lat, h_m = _observatory_snapshot_from_config()
        if lon == 0.0 and lat == 0.0:
            self._sora_pred_status.setText(
                "Coordonnées observatoire (0, 0). Vérifiez l'onglet Accueil."
            )
            return

        bodies = self._pred_collect_bodies()
        if not bodies:
            self._sora_pred_status.setText("Indiquez au moins un corps.")
            return
        t0 = self._pred_t0.text().strip()
        t1 = self._pred_t1.text().strip()
        cat = self._pred_cat.currentText().strip() or "gaiadr3"
        nb = len(bodies)
        self._sora_pred_status.setText(
            f"Prédiction en cours — site : {obs_name}…"
        )
        self._pred_result.setPlainText("Calcul…")
        self._pred_occ_labels = []
        self._pred_occ_rows = []
        self._pred_occ_combo.clear()
        self._clear_pred_map_display()

        def work():
            parts = [
                f"Site : {obs_name} — lon {lon:.6f}°, lat {lat:.6f}°, alt {h_m:.1f} m\n"
                f"Intervalle : {t0}  →  {t1}  |  Catalogue : {cat}\n"
            ]
            stored_rows: list[tuple[str, Any]] = []
            for i, body in enumerate(bodies):
                try:
                    tab = run_occultation_prediction(
                        body,
                        t0,
                        t1,
                        mag_lim=mag_lim,
                        step=step,
                        divs=divs,
                        catalogue=cat,
                        use_geocenter=False,
                        observer_name=obs_name,
                        lon_deg=lon,
                        lat_deg=lat,
                        height_m=h_m,
                        verbose=False,
                    )
                    parts.append(f"\n{'=' * 72}\n  Corps : {body}\n{'=' * 72}\n")
                    parts.append(format_prediction_table(tab))
                    try:
                        nrows = len(tab)
                    except Exception:
                        nrows = 0
                    for j in range(nrows):
                        ep_str = self._pred_row_epoch_label(tab, j)
                        stored_rows.append((f"{body} — {ep_str}", tab[j]))
                except Exception as ex:
                    logger.error("Prediction corps=%s : %s", body, ex, exc_info=True)
                    parts.append(
                        f"\n{'=' * 72}\n  Corps : {body} — ERREUR\n{'=' * 72}\n{ex}\n"
                    )
            return "".join(parts).lstrip("\n"), stored_rows, obs_name, lon, lat, nb

        def on_ok(result):
            txt, stored_rows, oname, olon, olat, nbb = result
            self._pred_occ_labels = [lbl for lbl, _ in stored_rows]
            self._pred_occ_rows = [r for _, r in stored_rows]
            self._pred_occ_combo.clear()
            self._pred_occ_combo.addItems(self._pred_occ_labels)
            self._sora_pred_status.setText(
                f"Terminé : {nbb} prédiction(s) — site : {oname} "
                f"(lon {olon:.4f}°, lat {olat:.4f}°)."
            )
            self._pred_result.setPlainText(txt or "(aucun résultat)")

        def on_err(err: str):
            self._sora_pred_status.setText(f"Erreur : {err[:200]}")
            self._pred_result.setPlainText(err)

        self._pred_thread = run_in_thread(
            work, on_finished=on_ok, on_error=on_err, parent=self
        )

    def _clear_pred_map_display(self) -> None:
        self._pred_last_map_png_path = None
        self._pred_map_image.clear()
        self._pred_map_placeholder.show()

    def _pred_collect_plot_occ_map_kw(self) -> dict:
        zoom = self._pred_parse_float(self._pred_map_zoom.text(), 4.0)
        if zoom <= 0:
            zoom = 4.0
        res = int(self._pred_map_res.value())
        mer = max(1, self._pred_parse_int(self._pred_map_meridian.text(), 30))
        par = max(1, self._pred_parse_int(self._pred_map_parallels.text(), 30))
        dpi = max(30, min(600, self._pred_parse_int(self._pred_map_dpi.text(), 120)))
        ms_w = max(8.0, min(120.0, self._pred_parse_float(self._pred_map_size_w.text(), 42.0)))
        ms_h = max(8.0, min(120.0, self._pred_parse_float(self._pred_map_size_h.text(), 44.0)))
        fmt = (self._pred_map_fmt.currentText() or "png").strip().lower()
        if fmt not in ("png", "pdf", "svg"):
            fmt = "png"
        mstyle = int(self._pred_map_style.value())
        alpha = max(0.0, min(1.0, self._pred_parse_float(self._pred_map_alpha.text(), 0.2)))
        return dict(
            fmt=fmt,
            dpi=int(dpi),
            mapsize=[float(ms_w), float(ms_h)],
            resolution=int(res),
            zoom=float(zoom),
            states=self._pred_map_states.isChecked(),
            labels=self._pred_map_labels.isChecked(),
            meridian=int(mer),
            parallels=int(par),
            mapstyle=int(mstyle),
            alpha=float(alpha),
        )

    def _pred_load_map_prefs(self) -> None:
        try:
            if not self._pred_map_prefs_path.is_file():
                return
            data = json.loads(self._pred_map_prefs_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(data, dict):
            return
        mapping = {
            "resolution": lambda v: self._pred_map_res.setValue(int(v)),
            "zoom": lambda v: self._pred_map_zoom.setText(str(v)),
            "states": lambda v: self._pred_map_states.setChecked(bool(v)),
            "labels": lambda v: self._pred_map_labels.setChecked(bool(v)),
            "meridian": lambda v: self._pred_map_meridian.setText(str(v)),
            "parallels": lambda v: self._pred_map_parallels.setText(str(v)),
            "mapstyle": lambda v: self._pred_map_style.setValue(int(v)),
            "dpi": lambda v: self._pred_map_dpi.setText(str(v)),
            "fmt": lambda v: self._pred_map_fmt.setCurrentText(str(v)),
            "mapsize_w": lambda v: self._pred_map_size_w.setText(str(v)),
            "mapsize_h": lambda v: self._pred_map_size_h.setText(str(v)),
            "alpha": lambda v: self._pred_map_alpha.setText(str(v)),
        }
        for key, setter in mapping.items():
            if key in data:
                try:
                    setter(data[key])
                except Exception:
                    pass

    def _pred_save_map_prefs(self) -> None:
        d = {
            "resolution": int(self._pred_map_res.value()),
            "zoom": self._pred_map_zoom.text(),
            "states": self._pred_map_states.isChecked(),
            "labels": self._pred_map_labels.isChecked(),
            "meridian": self._pred_map_meridian.text(),
            "parallels": self._pred_map_parallels.text(),
            "mapstyle": int(self._pred_map_style.value()),
            "dpi": self._pred_map_dpi.text(),
            "fmt": self._pred_map_fmt.currentText(),
            "mapsize_w": self._pred_map_size_w.text(),
            "mapsize_h": self._pred_map_size_h.text(),
            "alpha": self._pred_map_alpha.text(),
        }
        try:
            self._pred_map_prefs_path.write_text(
                json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass

    def _pred_show_occ_map(self) -> None:
        ok, msg = try_import_sora()
        if not ok:
            self._sora_pred_status.setText(f"Carte : SORA non disponible ({msg}).")
            return
        rows = self._pred_occ_rows or []
        if not rows:
            self._sora_pred_status.setText("Carte : lancez d'abord une prédiction.")
            return
        idx = self._pred_occ_combo.currentIndex()
        if idx < 0 or idx >= len(rows):
            self._sora_pred_status.setText("Carte : sélectionnez une occultation.")
            return
        row = rows[idx]
        self._pred_map_btn.setEnabled(False)
        self._sora_pred_status.setText("Génération de la carte d'occultation (SORA)…")
        try:
            self._pred_plot_occ_map(row)
        finally:
            self._pred_map_btn.setEnabled(True)

    def _pred_plot_occ_map(self, row) -> None:
        err = None
        png_path = None
        try:
            import matplotlib.pyplot as plt

            out_dir = self._project_root / "output" / "sora_occ_maps"
            out_dir.mkdir(parents=True, exist_ok=True)
            obs_name, obs_lon, obs_lat, _ = _observatory_snapshot_from_config()
            site_dict = {
                obs_name: [float(obs_lon), float(obs_lat), 6, 10, "#c62828", "^"],
            }
            err_mas = _ephemeris_error_mas_for_map(row)
            opts = self._pred_collect_plot_occ_map_kw()
            map_kw = dict(
                path=str(out_dir),
                nameimg="npoap_occ_map",
                sites=site_dict,
                centerproj=[float(obs_lon), float(obs_lat)],
                centermap_geo=[float(obs_lon), float(obs_lat)],
                arrow=False,
                sscale=2.4,
                site_box_alpha=0.88,
                **opts,
            )
            if err_mas is not None:
                map_kw["error"] = err_mas
                map_kw["lncolor"] = "darkorange"
            ext = str(map_kw.get("fmt", "png") or "png").lower()
            if ext not in ("png", "pdf"):
                ext = "png"
                map_kw["fmt"] = "png"

            def _attempt(kw: dict, site_nm: bool) -> None:
                row.plot_occ_map(site_name=site_nm, **kw)

            last_exc: Optional[BaseException] = None
            variants = [
                map_kw,
                {k: v for k, v in map_kw.items() if k not in ("meridian", "parallels")},
                {
                    k: v
                    for k, v in map_kw.items()
                    if k
                    not in (
                        "meridian",
                        "parallels",
                        "resolution",
                        "mapstyle",
                        "alpha",
                        "site_box_alpha",
                    )
                },
            ]
            done = False
            for kw_try in variants:
                for site_nm in (True, False):
                    try:
                        _attempt(kw_try, site_nm)
                        done = True
                        break
                    except TypeError as te:
                        last_exc = te
                        try:
                            plt.close("all")
                        except Exception:
                            pass
                if done:
                    break
            if not done and last_exc is not None:
                raise last_exc
            png_path = out_dir / f"npoap_occ_map.{ext}"
            if not png_path.is_file():
                err = f"Fichier carte introuvable : {png_path}"
        except Exception as ex:
            logger.error("plot_occ_map : %s", ex, exc_info=True)
            err = str(ex)

        if err:
            self._sora_pred_status.setText(f"Carte : erreur — {err[:220]}")
            return
        self._pred_save_map_prefs()
        self._pred_last_map_png_path = png_path
        self._sora_pred_status.setText(f"Carte générée : {png_path}")
        if png_path is None or png_path.suffix.lower() != ".png":
            self._pred_map_image.clear()
            return
        self._pred_map_placeholder.hide()
        pix = QPixmap(str(png_path))
        if pix.isNull():
            self._sora_pred_status.setText(f"Carte écrite mais aperçu impossible : {png_path}")
            return
        self._pred_map_image.setPixmap(
            pix.scaled(
                self._pred_map_image.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            if self._pred_map_image.width() > 40
            else pix
        )

    def _pred_get_export_prediction_row(self):
        rows = self._pred_occ_rows or []
        idx = self._pred_occ_combo.currentIndex()
        if idx < 0 or idx >= len(rows):
            return None, ""
        label = self._pred_occ_labels[idx] if idx < len(self._pred_occ_labels) else ""
        return rows[idx], label

    def _pred_export_table_txt(self) -> None:
        txt = self._pred_result.toPlainText().strip()
        if not txt or txt.startswith("Résultat affiché") or txt == "Calcul…":
            QMessageBox.information(self, "Export", "Aucune table à exporter.")
            return
        path = get_save_file_name(
            self,
            "Exporter la table de prédiction",
            str(self._project_root / "output" / "sora_prediction.txt"),
            "Texte (*.txt)",
        )
        if not path:
            return
        Path(path).write_text(txt, encoding="utf-8")
        self._sora_pred_status.setText(f"Table exportée : {path}")

    def _pred_build_sharpcap_scs(self, row, event_label: str) -> str:
        p = _sharpcap_event_params(row, event_label)
        return (
            f"# SharpCap sequence (NPOAP)\n"
            f"# Object: {p['object_name']}\n"
            f"# Event UTC: {p['iso_utc']}\n"
            f"# Local: {p['iso_loc']} ({p['tz_note']})\n"
            f"# Suggested start local: {p['start_local_hms']}\n"
            f"# Duration_s: {p['duration_s']}\n"
        )

    def _pred_export_sharpcap_scs(self) -> None:
        row, label = self._pred_get_export_prediction_row()
        if row is None:
            QMessageBox.information(self, "SharpCap", "Sélectionnez une occultation.")
            return
        path = get_save_file_name(
            self,
            "Exporter SharpCap (.scs)",
            str(self._project_root / "output" / "occultation.scs"),
            "SharpCap (*.scs);;Tous (*.*)",
        )
        if not path:
            return
        Path(path).write_text(self._pred_build_sharpcap_scs(row, label), encoding="utf-8")
        self._sora_pred_status.setText(f"SharpCap exporté : {path}")

    # ----- PyMovie -----

    def _load_pymovie_settings(self) -> None:
        try:
            if not self._pymovie_settings_path.is_file():
                return
            data = json.loads(self._pymovie_settings_path.read_text(encoding="utf-8"))
            p = str(data.get("conda_env_root", "") or "").strip()
            if p:
                self._pymovie_conda_root = p
        except Exception:
            pass

    def _save_pymovie_settings(self) -> None:
        try:
            payload = {"conda_env_root": (self._pymovie_conda_edit.text() or "").strip()}
            self._pymovie_settings_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            self._pymovie_conda_root = payload["conda_env_root"]
        except Exception:
            pass

    def _build_pymovie_panel(self, parent: QWidget) -> None:
        lay = QVBoxLayout(parent)
        section = QGroupBox("PyMovie et PyOTE (IOTA)")
        sl = QVBoxLayout(section)

        install_row = QHBoxLayout()
        btn_inst = QPushButton("Installer l'environnement Conda (PyMovie + PyOTE)…")
        btn_inst.clicked.connect(self._run_pymovie_installer)
        install_row.addWidget(btn_inst)
        hint = QLabel("Console conda create / pip — journal : install_pymovie_env.log")
        hint.setStyleSheet(muted_label_qss())
        hint.setWordWrap(True)
        install_row.addWidget(hint, 1)
        sl.addLayout(install_row)

        env = QGroupBox("Environnement Conda")
        ef = QVBoxLayout(env)
        ef.addWidget(QLabel("Racine du préfixe Conda (dossier contenant python.exe) :"))
        path_row = QHBoxLayout()
        self._pymovie_conda_edit = QLineEdit(self._pymovie_conda_root)
        self._pymovie_conda_edit.editingFinished.connect(self._save_pymovie_settings)
        path_row.addWidget(self._pymovie_conda_edit, 1)
        btn_browse = QPushButton("Parcourir…")
        btn_browse.clicked.connect(self._browse_pymovie_conda_root)
        path_row.addWidget(btn_browse)
        ef.addLayout(path_row)
        btn_row = QHBoxLayout()
        btn_pm = QPushButton("Lancer PyMovie")
        btn_pm.clicked.connect(self._launch_pymovie_external)
        btn_row.addWidget(btn_pm)
        btn_po = QPushButton("Lancer PyOTE")
        btn_po.clicked.connect(self._launch_pyote_external)
        btn_row.addWidget(btn_po)
        btn_row.addStretch(1)
        ef.addLayout(btn_row)
        self._pymovie_launch_status = QLabel(
            "Indiquez le chemin (ex. …\\.conda\\envs\\pymovie) puis lancez."
        )
        self._pymovie_launch_status.setWordWrap(True)
        self._pymovie_launch_status.setStyleSheet(muted_label_qss())
        ef.addWidget(self._pymovie_launch_status)
        sl.addWidget(env)

        links = QGroupBox("Liens utiles")
        ll = QVBoxLayout(links)
        self._link_row(ll, "Page IOTA — PyMovie", "https://occultations.org/observing/software/pymovie/")
        self._link_row(ll, "Manuel PyMovie (PDF)", "https://occultations.org/sw/pymovie/PyMovie-doc.pdf")
        sl.addWidget(links)
        sl.addStretch(1)
        lay.addWidget(section)

    def _browse_pymovie_conda_root(self) -> None:
        cur = (self._pymovie_conda_edit.text() or "").strip()
        initial = cur if cur and Path(cur).is_dir() else str(Path.home())
        d = get_existing_directory(
            self,
            "Racine de l'environnement Conda (ex. …\\.conda\\envs\\pymovie)",
            initial,
        )
        if d:
            self._pymovie_conda_edit.setText(d)
            self._save_pymovie_settings()
            self._pymovie_launch_status.setText("Chemin enregistré.")

    def _pymovie_conda_python(self) -> Optional[Path]:
        root = Path((self._pymovie_conda_edit.text() or "").strip())
        return _python_exe_in_conda_env(root)

    def _launch_pymovie_external(self) -> None:
        py = self._pymovie_conda_python()
        root = Path((self._pymovie_conda_edit.text() or "").strip())
        if not root.is_dir():
            QMessageBox.critical(self, "PyMovie", "Répertoire Conda invalide.")
            return
        if py is None:
            QMessageBox.critical(self, "PyMovie", f"Aucun python.exe dans :\n{root}")
            return
        if self._pymovie_proc is not None and self._pymovie_proc.poll() is None:
            QMessageBox.information(self, "PyMovie", "PyMovie semble déjà lancé.")
            return
        try:
            self._pymovie_proc = subprocess.Popen(
                [str(py), "-c", "from pymovie import main; main.main()"]
            )
            self._pymovie_launch_status.setText(f"PyMovie lancé ({py}).")
            self._save_pymovie_settings()
        except Exception as ex:
            QMessageBox.critical(self, "PyMovie", str(ex))

    def _launch_pyote_external(self) -> None:
        py = self._pymovie_conda_python()
        root = Path((self._pymovie_conda_edit.text() or "").strip())
        if not root.is_dir() or py is None:
            QMessageBox.critical(self, "PyOTE", "Environnement Conda invalide.")
            return
        if self._pyote_proc is not None and self._pyote_proc.poll() is None:
            QMessageBox.information(self, "PyOTE", "PyOTE semble déjà lancé.")
            return
        try:
            self._pyote_proc = subprocess.Popen(
                [str(py), "-c", "from pyote import main; main.main()"]
            )
            self._pymovie_launch_status.setText(f"PyOTE lancé ({py}).")
        except Exception as ex:
            QMessageBox.critical(self, "PyOTE", str(ex))

    def _run_pymovie_installer(self) -> None:
        bat = self._project_root / "install_pymovie_env.bat"
        if not bat.is_file():
            QMessageBox.critical(self, "Installation", f"Script introuvable :\n{bat}")
            return
        try:
            subprocess.Popen(
                f'start "NPOAP - Installation PyMovie" cmd.exe /k call "{bat.resolve()}"',
                cwd=str(self._project_root.resolve()),
                shell=True,
            )
        except Exception as ex:
            QMessageBox.critical(self, "Installation", str(ex))

    # ----- Analyse SORA -----

    def _build_sora_analysis_panel(self, parent: QWidget) -> None:
        outer = QVBoxLayout(parent)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)

        section = QWidget()
        scroll.setWidget(section)
        sl = QVBoxLayout(section)
        sl.setContentsMargins(6, 6, 6, 6)
        sl.setSpacing(8)

        header = QGroupBox("Analyse SORA (IOTA)")
        hl = QVBoxLayout(header)
        install_row = QHBoxLayout()
        btn_inst = QPushButton("Installer / mettre à jour sora-astro…")
        btn_inst.clicked.connect(self._run_sora_analysis_installer)
        install_row.addWidget(btn_inst)
        hint = QLabel("pip dans conda astroenv — journal : install_sora_analysis.log")
        hint.setStyleSheet(muted_label_qss())
        hint.setWordWrap(True)
        install_row.addWidget(hint, 1)
        hl.addLayout(install_row)
        note = QLabel(
            "Colonnes : LightCurve + fit | Résultats | puis Occultation / Cordes / OBJ."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        hl.addWidget(note)
        sl.addWidget(header)

        # --- Rangée 1 : LightCurve (2 sous-colonnes) | Résultats ---
        top = QSplitter(Qt.Orientation.Horizontal)
        sl.addWidget(top, 2)

        lc = QGroupBox("1. Flux LightCurve")
        lc_root = QVBoxLayout(lc)

        path_row = QHBoxLayout()
        self._sora_lc_file = QLineEdit()
        path_row.addWidget(self._sora_lc_file, 1)
        btn_pick = QPushButton("Parcourir…")
        btn_pick.clicked.connect(self._sora_lc_pick_file)
        path_row.addWidget(btn_pick)
        lc_root.addLayout(path_row)

        load_meta = QHBoxLayout()
        self._sora_lc_exptime = QLineEdit("0.1")
        self._sora_lc_usecols = QLineEdit("0,1")
        load_meta.addWidget(QLabel("Exptime"))
        load_meta.addWidget(self._sora_lc_exptime)
        load_meta.addWidget(QLabel("usecols"))
        load_meta.addWidget(self._sora_lc_usecols)
        btn_load = QPushButton("Charger")
        btn_load.clicked.connect(self._sora_lc_load_from_file)
        load_meta.addWidget(btn_load)
        btn_auto = QPushButton("Auto-détection")
        btn_auto.clicked.connect(self._sora_lc_autodetect)
        load_meta.addWidget(btn_auto)
        lc_root.addLayout(load_meta)

        self._sora_lc_vel = QLineEdit("22.0")
        self._sora_lc_dist = QLineEdit("15.0")
        self._sora_lc_dstar = QLineEdit("0.2")
        self._sora_lc_imm = QLineEdit()
        self._sora_lc_eme = QLineEdit()
        self._sora_lc_delta = QLineEdit("0.1")
        self._sora_lc_tmin = QLineEdit()
        self._sora_lc_tmax = QLineEdit()
        self._sora_lc_fmin = QLineEdit("0.0")
        self._sora_lc_fmax = QLineEdit("1.0")
        self._sora_lc_loop = QLineEdit("2000")
        self._sora_lc_threads = QLineEdit("4")
        self._sora_lc_method = QComboBox()
        self._sora_lc_method.addItems(["ls", "de", "chisqr", "fastchi"])

        params_row = QHBoxLayout()
        col_a = QGroupBox("Géométrie / temps")
        fa = QFormLayout(col_a)
        fa.setContentsMargins(6, 6, 6, 6)
        fa.addRow("vel (km/s)", self._sora_lc_vel)
        fa.addRow("dist (AU)", self._sora_lc_dist)
        fa.addRow("d_star (km)", self._sora_lc_dstar)
        fa.addRow("immersion", self._sora_lc_imm)
        fa.addRow("emersion", self._sora_lc_eme)
        fa.addRow("delta_t", self._sora_lc_delta)
        params_row.addWidget(col_a, 1)

        col_b = QGroupBox("Fenêtre / fit")
        fb = QFormLayout(col_b)
        fb.setContentsMargins(6, 6, 6, 6)
        fb.addRow("tmin / tmax", self._pair(self._sora_lc_tmin, self._sora_lc_tmax))
        fb.addRow("flux min/max", self._pair(self._sora_lc_fmin, self._sora_lc_fmax))
        fb.addRow("Méthode", self._sora_lc_method)
        fb.addRow("loops / threads", self._pair(self._sora_lc_loop, self._sora_lc_threads))
        fit_row = QHBoxLayout()
        btn_fit = QPushButton("Lancer occ_lcfit")
        btn_fit.clicked.connect(self._sora_lc_run_fit)
        fit_row.addWidget(btn_fit)
        btn_chi = QPushButton("Afficher χ²")
        btn_chi.clicked.connect(self._sora_lc_plot_chi2)
        fit_row.addWidget(btn_chi)
        fb.addRow(fit_row)
        params_row.addWidget(col_b, 1)
        lc_root.addLayout(params_row)

        self._sora_analysis_status = QLabel("Prêt pour l'analyse LightCurve SORA.")
        self._sora_analysis_status.setWordWrap(True)
        self._sora_analysis_status.setStyleSheet(muted_label_qss())
        lc_root.addWidget(self._sora_analysis_status)
        top.addWidget(lc)

        rf = QGroupBox("Résultats")
        rl = QVBoxLayout(rf)
        self._sora_analysis_result = QPlainTextEdit()
        self._sora_analysis_result.setReadOnly(True)
        self._sora_analysis_result.setPlainText(
            "Workflow LC: 1) Fichier  2) Charger  3) Auto-détection  4) occ_lcfit  5) χ².\n"
            "Puis: créer Occultation → ajouter cordes → OBJ → fit_shape."
        )
        sl_font = self._sora_analysis_result.font()
        sl_font.setFamily("Consolas")
        sl_font.setPointSize(8)
        self._sora_analysis_result.setFont(sl_font)
        rl.addWidget(self._sora_analysis_result)
        top.addWidget(rf)
        top.setStretchFactor(0, 3)
        top.setStretchFactor(1, 2)

        from gui_qt.occultations_chords_panel import OccultationsChordsPanel

        self._chords_panel = OccultationsChordsPanel(
            section,
            project_root=self._project_root,
            get_current_lc=lambda: self._sora_lc_obj,
            append_log=lambda m: self._sora_analysis_result.appendPlainText(m),
            set_status=lambda m: self._sora_analysis_status.setText(m),
        )
        sl.addWidget(self._chords_panel, 1)

        links = QHBoxLayout()
        links.addWidget(QLabel("Liens :"))
        for label, url in (
            ("GitHub SORA", "https://github.com/riogroup/SORA"),
            ("Docs SORA", "https://sora.readthedocs.io/"),
        ):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, u=url: _open_url(u))
            links.addWidget(btn)
        links.addStretch(1)
        sl.addLayout(links)

    @staticmethod
    def _pair(a: QLineEdit, b: QLineEdit) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(a)
        h.addWidget(QLabel("/"))
        h.addWidget(b)
        return w

    def _run_sora_analysis_installer(self) -> None:
        bat = self._project_root / "install_sora_analysis.bat"
        if not bat.is_file():
            QMessageBox.critical(self, "Installation SORA", f"Script introuvable :\n{bat}")
            return
        try:
            subprocess.Popen(
                f'start "NPOAP - Installation SORA" cmd.exe /k call "{bat.resolve()}"',
                cwd=str(self._project_root.resolve()),
                shell=True,
            )
        except Exception as ex:
            QMessageBox.critical(self, "Installation SORA", str(ex))

    def _sora_lc_pick_file(self) -> None:
        base = self._project_root / "output"
        path = get_open_file_name(
            self,
            "Courbe de lumière (temps, flux)",
            str(base if base.is_dir() else self._project_root),
            "Données (*.dat *.txt *.csv);;Tous (*.*)",
        )
        if path:
            self._sora_lc_file.setText(path)

    def _sora_lc_load_from_file(self) -> None:
        path = Path((self._sora_lc_file.text() or "").strip())
        if not path.is_file():
            self._sora_analysis_status.setText("Fichier LC introuvable.")
            return
        exptime = self._pred_parse_float(self._sora_lc_exptime.text(), -1.0)
        if exptime <= 0:
            self._sora_analysis_status.setText("Exptime invalide (> 0).")
            return
        raw_cols = (self._sora_lc_usecols.text() or "0,1").replace(";", ",")
        try:
            usecols = [int(p.strip()) for p in raw_cols.split(",") if p.strip()]
        except ValueError:
            self._sora_analysis_status.setText("usecols invalide (ex: 0,1).")
            return
        if len(usecols) != 2:
            self._sora_analysis_status.setText("usecols : 2 colonnes (temps, flux).")
            return
        try:
            from sora import LightCurve

            lc = LightCurve(
                name=path.stem, file=str(path), exptime=float(exptime), usecols=usecols
            )
        except Exception as ex:
            logger.error("SORA LightCurve load: %s", ex, exc_info=True)
            self._sora_analysis_status.setText(f"Chargement LC impossible: {ex}")
            return
        self._sora_lc_obj = lc
        self._sora_lc_fit = None
        self._sora_analysis_result.setPlainText(
            f"LC chargée: {path.name}\n"
            f"Initial: {getattr(lc, 'initial_time', '?')}\n"
            f"Mean:    {getattr(lc, 'time_mean', '?')}\n"
            f"End:     {getattr(lc, 'end_time', '?')}\n"
            f"Exptime: {getattr(lc, 'exptime', '?')} s\n"
        )
        self._sora_analysis_status.setText("LC chargée. Lancez Auto-détection ou Ajustement.")

    def _sora_lc_autodetect(self) -> None:
        lc = self._sora_lc_obj
        if lc is None:
            self._sora_analysis_status.setText("Chargez d'abord une courbe de lumière.")
            return
        self._sora_analysis_status.setText("Auto-détection en cours (occ_detect)…")

        def work():
            return lc.occ_detect()

        def done(d):
            self._sora_lc_detect = d
            imm = float(d.get("immersion_time"))
            eme = float(d.get("emersion_time"))
            terr = float(d.get("time_err", 0.05))
            self._sora_lc_imm.setText(f"{imm:.6f}")
            self._sora_lc_eme.setText(f"{eme:.6f}")
            self._sora_lc_delta.setText(f"{max(terr * 5.0, 0.001):.6f}")
            self._sora_lc_tmin.setText(f"{imm - 5.0:.6f}")
            self._sora_lc_tmax.setText(f"{eme + 5.0:.6f}")
            extra = "\n".join(f"  {k}: {v}" for k, v in d.items() if k != "occ_mask")
            self._sora_analysis_result.appendPlainText("\nAuto-détection:\n" + extra + "\n")
            self._sora_analysis_status.setText("Auto-détection OK.")

        def on_err(err: str):
            self._sora_analysis_status.setText(f"Auto-détection échouée: {err}")

        self._lc_thread = run_in_thread(work, on_finished=done, on_error=on_err, parent=self)

    def _sora_lc_run_fit(self) -> None:
        lc = self._sora_lc_obj
        if lc is None:
            self._sora_analysis_status.setText("Chargez d'abord une courbe de lumière.")
            return
        vel = self._pred_parse_float(self._sora_lc_vel.text(), 22.0)
        dist = self._pred_parse_float(self._sora_lc_dist.text(), 15.0)
        d_star = self._pred_parse_float(self._sora_lc_dstar.text(), 0.2)
        imm = self._pred_parse_float(self._sora_lc_imm.text(), float("nan"))
        eme = self._pred_parse_float(self._sora_lc_eme.text(), float("nan"))
        delta_t = max(self._pred_parse_float(self._sora_lc_delta.text(), 0.1), 1e-6)
        tmin = self._pred_parse_float(self._sora_lc_tmin.text(), imm - 5.0)
        tmax = self._pred_parse_float(self._sora_lc_tmax.text(), eme + 5.0)
        flux_min = self._pred_parse_float(self._sora_lc_fmin.text(), 0.0)
        flux_max = self._pred_parse_float(self._sora_lc_fmax.text(), 1.0)
        loop = max(100, self._pred_parse_int(self._sora_lc_loop.text(), 2000))
        threads = max(1, self._pred_parse_int(self._sora_lc_threads.text(), 4))
        method = (self._sora_lc_method.currentText() or "ls").strip().lower()
        if method not in ("ls", "de", "chisqr", "fastchi"):
            method = "ls"
        self._sora_analysis_status.setText("Ajustement SORA en cours (occ_lcfit)…")

        def work():
            lc.set_vel(vel=float(vel))
            lc.set_dist(dist=float(dist))
            lc.set_star_diam(d_star=float(d_star))
            return lc.occ_lcfit(
                immersion_time=float(imm),
                emersion_time=float(eme),
                delta_t=float(delta_t),
                flux_min=float(flux_min),
                flux_max=float(flux_max),
                tmin=float(tmin),
                tmax=float(tmax),
                sigma="auto",
                sigma_result=1,
                loop=int(loop),
                method=method,
                threads=int(threads),
            )

        def done(fit):
            self._sora_lc_fit = fit
            self._sora_analysis_result.appendPlainText("\nAjustement:\n" + str(fit) + "\n")
            self._sora_analysis_status.setText("Ajustement terminé.")

        def on_err(err: str):
            self._sora_analysis_status.setText(f"Ajustement échoué: {err}")

        self._lc_thread = run_in_thread(work, on_finished=done, on_error=on_err, parent=self)

    def _sora_lc_plot_chi2(self) -> None:
        fit = self._sora_lc_fit
        if fit is None:
            self._sora_analysis_status.setText("Aucun fit — lancez occ_lcfit.")
            return
        try:
            fit.plot_chi2()
            self._sora_analysis_status.setText("Graphiques χ² générés (fenêtre matplotlib).")
        except Exception as ex:
            self._sora_analysis_status.setText(f"Affichage χ² échoué: {ex}")
