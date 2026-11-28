# -*- coding: utf-8 -*-
"""Panneau modélisation courbe de lumière (phase 5a) — pyqtgraph + core.*."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from gui_qt.asteroid_photometry.lc_io import discover_default_lightcurve_path, load_lc_file
from gui_qt.helpers.filedialog import get_open_file_name
from gui_qt.theme import (
    accent_brush,
    accent_pen,
    muted_label_qss,
    secondary_pen,
    style_plot_widget,
    zero_line_pen,
)

logger = logging.getLogger(__name__)

try:
    from core.periodogram_tools import run_lomb_scargle
except ImportError:  # pragma: no cover
    run_lomb_scargle = None  # type: ignore[assignment]

try:
    from core.asteroid_lightcurve_model import (
        fit_harmonic_series_wls,
        fit_light_curve,
        light_curve_model,
    )
except ImportError:  # pragma: no cover
    fit_harmonic_series_wls = None  # type: ignore[assignment]
    fit_light_curve = None  # type: ignore[assignment]
    light_curve_model = None  # type: ignore[assignment]

try:
    from core.alcdef_export import damit_model_flux_at_phase, load_damit_light_curve_model
except ImportError:  # pragma: no cover
    damit_model_flux_at_phase = None  # type: ignore[assignment]
    load_damit_light_curve_model = None  # type: ignore[assignment]

try:
    from core.asteroid_lc_detrend import detrend_asteroid_lc, list_detrend_methods
except ImportError:  # pragma: no cover
    detrend_asteroid_lc = None  # type: ignore[assignment]
    list_detrend_methods = None  # type: ignore[assignment]


class LightcurveModelingPanel(QWidget):
    """Flux principal LC : charge → détrendage → Lomb-Scargle → modèle → graphiques."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.directory: Optional[str] = None
        self.lc_data: dict[str, Any] = {"time": None, "flux": None, "flux_err": None}
        self.lc_raw_data: dict[str, Any] = {"time": None, "flux": None, "flux_err": None}
        self.lc_damit_phase: Optional[np.ndarray] = None
        self.lc_damit_flux: Optional[np.ndarray] = None
        self._lc_phase_obs_cached: Optional[np.ndarray] = None
        self.lc_period_best: dict[str, Any] = {"value": None}
        self.lc_fit_result: dict[str, Any] = {"P": None, "t0": None, "A": None, "F0": None}
        self._lc_detrend_label_to_key: dict[str, str] = {}
        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)

        splitter = QSplitter(Qt.Orientation.Vertical)
        root.addWidget(splitter)

        top = QWidget()
        top_l = QVBoxLayout(top)
        top_l.setContentsMargins(0, 0, 0, 0)
        top_l.addWidget(self._build_file_group())
        top_l.addWidget(self._build_damit_group())
        mid = QHBoxLayout()
        mid.addWidget(self._build_periodogram_group(), stretch=1)
        mid.addWidget(self._build_model_group(), stretch=1)
        top_l.addLayout(mid)
        splitter.addWidget(top)

        plots = QGroupBox("4. Graphiques (temps / phase / Lomb-Scargle)")
        plots_l = QVBoxLayout(plots)
        self.plot_per = pg.PlotWidget(title="Lomb-Scargle")
        self.plot_lc = pg.PlotWidget(title="Courbe de lumière (temps)")
        self.plot_ph = pg.PlotWidget(title="Courbe de phase")
        for pw in (self.plot_per, self.plot_lc, self.plot_ph):
            style_plot_widget(pw)
        self.plot_per.setMaximumHeight(140)
        plots_l.addWidget(self.plot_per)
        plots_l.addWidget(self.plot_lc, stretch=1)
        plots_l.addWidget(self.plot_ph, stretch=1)
        splitter.addWidget(plots)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

        self._clear_plots()

    def _build_file_group(self) -> QGroupBox:
        box = QGroupBox("1. Fichier courbe de lumière et détrendage")
        layout = QVBoxLayout(box)

        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("light_curve.txt ou results.csv…")
        row.addWidget(self.path_edit, stretch=1)
        btn_browse = QPushButton("Parcourir…")
        btn_browse.clicked.connect(self._browse_lc)
        row.addWidget(btn_browse)
        btn_load = QPushButton("Charger")
        btn_load.clicked.connect(self.load_file)
        row.addWidget(btn_load)
        layout.addLayout(row)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet(muted_label_qss())
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        dt = QHBoxLayout()
        dt.addWidget(QLabel("Détrendage :"))
        self.detrend_combo = QComboBox()
        methods = list_detrend_methods() if list_detrend_methods is not None else [("none", "Aucun")]
        self._lc_detrend_label_to_key = {lab: key for key, lab in methods}
        for _key, lab in methods:
            self.detrend_combo.addItem(lab)
        dt.addWidget(self.detrend_combo, stretch=1)
        dt.addWidget(QLabel("SG pts:"))
        self.savgol_edit = QLineEdit()
        self.savgol_edit.setMaximumWidth(56)
        dt.addWidget(self.savgol_edit)
        dt.addWidget(QLabel("Wōtan j:"))
        self.wotan_edit = QLineEdit()
        self.wotan_edit.setMaximumWidth(64)
        dt.addWidget(self.wotan_edit)
        btn_dt = QPushButton("Appliquer")
        btn_dt.clicked.connect(self._apply_detrend_clicked)
        dt.addWidget(btn_dt)
        layout.addLayout(dt)

        self.detrend_status = QLabel("")
        self.detrend_status.setStyleSheet(muted_label_qss())
        self.detrend_status.setWordWrap(True)
        layout.addWidget(self.detrend_status)
        return box

    def _build_damit_group(self) -> QGroupBox:
        box = QGroupBox("1b. Modèle DAMIT (surimpression phase)")
        layout = QVBoxLayout(box)
        row1 = QHBoxLayout()
        btn_load = QPushButton("Charger light_curve.txt (DAMIT)…")
        btn_load.clicked.connect(self._load_damit)
        row1.addWidget(btn_load)
        btn_clear = QPushButton("Effacer modèle")
        btn_clear.clicked.connect(self._clear_damit)
        row1.addWidget(btn_clear)
        self.damit_show = QCheckBox("Afficher")
        self.damit_show.setChecked(True)
        self.damit_show.toggled.connect(lambda _c: self._redraw_model())
        row1.addWidget(self.damit_show)
        row1.addStretch(1)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Déphasage [0–1] :"))
        self.damit_shift = QLineEdit("0")
        self.damit_shift.setMaximumWidth(80)
        row2.addWidget(self.damit_shift)
        btn_align = QPushButton("Auto (aligner)")
        btn_align.clicked.connect(self._auto_align_damit)
        row2.addWidget(btn_align)
        self.damit_scale_auto = QCheckBox("Échelle auto")
        self.damit_scale_auto.setChecked(True)
        self.damit_scale_auto.toggled.connect(lambda _c: self._redraw_model())
        row2.addWidget(self.damit_scale_auto)
        row2.addWidget(QLabel("Facteur :"))
        self.damit_scale = QLineEdit("1.0")
        self.damit_scale.setMaximumWidth(64)
        row2.addWidget(self.damit_scale)
        row2.addStretch(1)
        layout.addLayout(row2)

        self.damit_status = QLabel("")
        self.damit_status.setStyleSheet(muted_label_qss())
        layout.addWidget(self.damit_status)
        return box

    def _build_periodogram_group(self) -> QGroupBox:
        box = QGroupBox("2. Périodogramme (Lomb-Scargle)")
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        row.addWidget(QLabel("P min (j):"))
        self.min_per = QLineEdit("0.05")
        self.min_per.setMaximumWidth(72)
        row.addWidget(self.min_per)
        row.addWidget(QLabel("P max (j):"))
        self.max_per = QLineEdit("20.0")
        self.max_per.setMaximumWidth(72)
        row.addWidget(self.max_per)
        btn = QPushButton("Lancer Lomb-Scargle")
        btn.clicked.connect(self.run_periodogram)
        row.addWidget(btn)
        row.addStretch(1)
        layout.addLayout(row)
        self.per_result = QLabel("")
        self.per_result.setStyleSheet(muted_label_qss())
        self.per_result.setWordWrap(True)
        layout.addWidget(self.per_result)
        return box

    def _build_model_group(self) -> QGroupBox:
        box = QGroupBox("3. Modèle (Fourier / cosinus)")
        layout = QVBoxLayout(box)
        grid = QGridLayout()
        self.p_edit = QLineEdit("0.5")
        self.t0_edit = QLineEdit()
        self.a_edit = QLineEdit("0.1")
        self.f0_edit = QLineEdit("1.0")
        grid.addWidget(QLabel("P (j)"), 0, 0)
        grid.addWidget(self.p_edit, 0, 1)
        grid.addWidget(QLabel("t0 (JD)"), 0, 2)
        grid.addWidget(self.t0_edit, 0, 3)
        grid.addWidget(QLabel("A"), 1, 0)
        grid.addWidget(self.a_edit, 1, 1)
        grid.addWidget(QLabel("F0"), 1, 2)
        grid.addWidget(self.f0_edit, 1, 3)
        layout.addLayout(grid)

        opts = QHBoxLayout()
        self.harmonic_cb = QCheckBox("Série de Fourier + offset (P fixe)")
        self.harmonic_cb.setChecked(True)
        opts.addWidget(self.harmonic_cb)
        opts.addWidget(QLabel("N"))
        self.n_harm = QSpinBox()
        self.n_harm.setRange(1, 8)
        self.n_harm.setValue(3)
        opts.addWidget(self.n_harm)
        self.drift_cb = QCheckBox("Dérive linéaire")
        opts.addWidget(self.drift_cb)
        opts.addStretch(1)
        layout.addLayout(opts)

        btns = QHBoxLayout()
        btn_model = QPushButton("Calculer le modèle")
        btn_model.clicked.connect(lambda: self.compute_model(False))
        btns.addWidget(btn_model)
        btn_fit = QPushButton("Ajuster (inversion)")
        btn_fit.clicked.connect(self.run_fit)
        btns.addWidget(btn_fit)
        btns.addStretch(1)
        layout.addLayout(btns)

        self.fit_status = QLabel("")
        self.fit_status.setStyleSheet(muted_label_qss())
        self.fit_status.setWordWrap(True)
        layout.addWidget(self.fit_status)
        return box

    # ------------------------------------------------------------------ API publique
    def set_working_directory(self, directory: str | None) -> None:
        self.directory = directory or None
        if not self.path_edit.text().strip():
            default = discover_default_lightcurve_path(self.directory)
            if default:
                self.path_edit.setText(default)

    def try_autoload(self) -> None:
        default = discover_default_lightcurve_path(self.directory)
        if default and Path(default).is_file():
            self.path_edit.setText(default)
            self.load_file(silent=True)

    # ------------------------------------------------------------------ I/O
    def _initial_dir(self) -> str:
        raw = self.path_edit.text().strip()
        if raw:
            pr = Path(raw)
            if pr.is_dir():
                return str(pr)
            if pr.parent.is_dir():
                return str(pr.parent)
        return self.directory or ""

    def _browse_lc(self) -> None:
        path = get_open_file_name(
            self,
            "Choisir un fichier de courbe de lumière",
            self._initial_dir(),
            "Courbes (*.txt *.csv);;Tous (*.*)",
        )
        if path:
            self.path_edit.setText(path)

    def load_file(self, silent: bool = False) -> None:
        path_str = self.path_edit.text().strip()
        if not path_str or not Path(path_str).is_file():
            path = get_open_file_name(
                self,
                "Choisir le fichier de courbe à charger",
                self._initial_dir(),
                "Courbes (*.txt *.csv);;Tous (*.*)",
            )
            if not path:
                return
            self.path_edit.setText(path)
            path_str = path
        try:
            t, fl, fe = load_lc_file(path_str)
            self._commit_raw_series(t, fl, fe)
            n = len(self.lc_data["time"])
            self.status_lbl.setText(f"Chargé : {n} points — {Path(path_str).name}")
            self._refresh_plots_after_load()
        except Exception as exc:
            logger.exception("Chargement courbe: %s", exc)
            if not silent:
                QMessageBox.critical(self, "Erreur", f"Impossible de charger :\n{exc}")

    def _commit_raw_series(
        self,
        t: np.ndarray,
        fl: np.ndarray,
        fe: Optional[np.ndarray],
    ) -> None:
        t = np.asarray(t, dtype=float)
        fl = np.asarray(fl, dtype=float)
        fe_a = np.asarray(fe, dtype=float) if fe is not None else None
        self.lc_raw_data = {"time": t.copy(), "flux": fl.copy(), "flux_err": fe_a.copy() if fe_a is not None else None}
        self._apply_detrend_to_working()

    def _apply_detrend_clicked(self) -> None:
        if self.lc_raw_data["time"] is None:
            QMessageBox.warning(self, "Détrendage", "Chargez d'abord une courbe de lumière.")
            return
        self._apply_detrend_to_working()
        self._refresh_plots_after_load()

    def _apply_detrend_to_working(self) -> None:
        if self.lc_raw_data["time"] is None:
            return
        label = self.detrend_combo.currentText() or "Aucun"
        method_key = self._lc_detrend_label_to_key.get(label, "none")
        wl_sg = None
        raw_sg = self.savgol_edit.text().strip()
        if raw_sg:
            try:
                wl_sg = int(raw_sg)
            except ValueError:
                wl_sg = None
        wl_w = None
        raw_w = self.wotan_edit.text().strip()
        if raw_w:
            try:
                wl_w = float(raw_w)
            except ValueError:
                wl_w = None
        if detrend_asteroid_lc is None:
            self.lc_data = {
                "time": self.lc_raw_data["time"].copy(),
                "flux": self.lc_raw_data["flux"].copy(),
                "flux_err": self.lc_raw_data["flux_err"].copy()
                if self.lc_raw_data["flux_err"] is not None
                else None,
            }
            self.detrend_status.setText("Module détrendage indisponible — données brutes.")
            return
        try:
            t, f, fe, msg = detrend_asteroid_lc(
                self.lc_raw_data["time"],
                self.lc_raw_data["flux"],
                self.lc_raw_data["flux_err"],
                method_key,
                savgol_window_points=wl_sg,
                wotan_window_days=wl_w,
            )
        except Exception as exc:
            logger.exception("Détrendage LC: %s", exc)
            t = self.lc_raw_data["time"].copy()
            f = self.lc_raw_data["flux"].copy()
            fe = self.lc_raw_data["flux_err"].copy() if self.lc_raw_data["flux_err"] is not None else None
            msg = f"Erreur — données brutes ({exc})."
        self.lc_data = {"time": t, "flux": f, "flux_err": fe}
        self.detrend_status.setText(msg)

    # ------------------------------------------------------------------ Plots
    def _clear_plots(self) -> None:
        self.plot_per.clear()
        self.plot_lc.clear()
        self.plot_ph.clear()
        self.plot_per.setLabel("bottom", "P (j)")
        self.plot_per.setLabel("left", "Puiss.")
        self.plot_lc.setLabel("bottom", "Temps (JD)")
        self.plot_lc.setLabel("left", "Flux")
        self.plot_ph.setLabel("bottom", "Phase (0–1)")
        self.plot_ph.setLabel("left", "Flux")

    def _refresh_plots_after_load(self) -> None:
        if self.lc_data["time"] is None:
            return
        t_med = float(np.median(self.lc_data["time"]))
        if not self.t0_edit.text().strip():
            self.t0_edit.setText(f"{t_med:.6f}")
        # Auto Lomb-Scargle + modèle (comme refresh_lightcurve_graphs Tk)
        self._auto_period_and_model()

    def _auto_period_and_model(self) -> None:
        t_obs = np.asarray(self.lc_data["time"], dtype=float)
        y_obs = np.asarray(self.lc_data["flux"], dtype=float)
        y_err = self.lc_data["flux_err"]
        if y_err is not None:
            y_err = np.asarray(y_err, dtype=float)

        min_per, max_per = 0.05, 20.0
        span = float(np.ptp(t_obs)) if len(t_obs) else 0.0
        max_per_use = max_per
        if span > 0:
            cap = max(min_per * 1.01, min(max_per, span * 3.0))
            if cap < max_per - 1e-9:
                max_per_use = cap

        best = None
        if run_lomb_scargle is not None:
            try:
                period, power, best = run_lomb_scargle(
                    t_obs, y_obs, min_period=min_per, max_period=max_per_use
                )
                self.lc_period_best["value"] = best
                self._draw_periodogram(period, power, best)
                if best is not None and np.isfinite(best):
                    self.p_edit.setText(f"{float(best):.6f}")
                    self.per_result.setText(f"Période (auto) : {best:.6f} j")
            except Exception as exc:
                logger.exception("Lomb-Scargle auto: %s", exc)
                self.lc_period_best["value"] = None

        if best is not None and np.isfinite(best) and best > 0:
            p_use = float(best)
        elif span > 0:
            p_use = float(max(0.05, min(20.0, span * 0.3)))
        else:
            p_use = 0.5
        self.p_edit.setText(f"{p_use:.6f}")
        self.compute_model(force_manual=False, silent=True)

    def _draw_periodogram(self, period, power, best) -> None:
        self.plot_per.clear()
        self.plot_per.plot(
            np.asarray(period, dtype=float),
            np.asarray(power, dtype=float),
            pen=accent_pen(1.2),
        )
        if best is not None and np.isfinite(best):
            line = pg.InfiniteLine(pos=float(best), angle=90, pen=zero_line_pen(1.2))
            self.plot_per.addItem(line)
        self.plot_per.setLabel("bottom", "P (j)")
        self.plot_per.setLabel("left", "Puiss.")

    def run_periodogram(self) -> None:
        if self.lc_data["time"] is None or self.lc_data["flux"] is None:
            QMessageBox.warning(self, "Attention", "Chargez d'abord un fichier.")
            return
        try:
            min_per = float(self.min_per.text())
            max_per = float(self.max_per.text())
        except ValueError:
            QMessageBox.warning(self, "Attention", "P min et P max doivent être des nombres.")
            return
        if min_per <= 0 or max_per <= 0 or min_per >= max_per:
            QMessageBox.warning(self, "Attention", "P min doit être > 0 et < P max.")
            return
        t_obs = np.asarray(self.lc_data["time"], dtype=float)
        span = float(np.ptp(t_obs)) if len(t_obs) else 0.0
        max_per_use = max_per
        note = ""
        if span > 0:
            cap = max(min_per * 1.01, min(max_per, span * 3.0))
            if cap < max_per - 1e-9:
                max_per_use = cap
                note = f" (P max réduit à {max_per_use:.4f} j, durée ≈ {span:.4f} j)"
        if run_lomb_scargle is None:
            QMessageBox.critical(
                self,
                "Lomb-Scargle",
                "Module core.periodogram_tools absent.",
            )
            return
        try:
            period, power, best = run_lomb_scargle(
                self.lc_data["time"],
                self.lc_data["flux"],
                min_period=min_per,
                max_period=max_per_use,
            )
        except Exception as exc:
            logger.exception("Lomb-Scargle: %s", exc)
            QMessageBox.critical(self, "Lomb-Scargle", f"Échec :\n{exc}")
            return
        self.lc_period_best["value"] = best
        self.per_result.setText(f"Période retenue : {best:.6f} j{note}")
        self.p_edit.setText(f"{best:.6f}")
        self._draw_periodogram(period, power, best)

    def compute_model(self, force_manual: bool = False, silent: bool = False) -> None:
        if self.lc_data["time"] is None or self.lc_data["flux"] is None:
            if not silent:
                QMessageBox.warning(self, "Attention", "Chargez d'abord un fichier.")
            return
        try:
            p_val = float(self.p_edit.text())
        except ValueError:
            if not silent:
                QMessageBox.warning(self, "Attention", "P invalide.")
            return
        if not np.isfinite(p_val) or p_val <= 0:
            if not silent:
                QMessageBox.warning(self, "Attention", "P doit être > 0.")
            return
        t_obs = np.asarray(self.lc_data["time"], dtype=float)
        y_obs = np.asarray(self.lc_data["flux"], dtype=float)
        y_err = self.lc_data["flux_err"]
        if y_err is not None:
            y_err = np.asarray(y_err, dtype=float)

        f_mod = None
        phase = None
        try:
            if self.harmonic_cb.isChecked() and not force_manual:
                if fit_harmonic_series_wls is None:
                    if not silent:
                        QMessageBox.critical(self, "Modèle", "fit_harmonic_series_wls indisponible.")
                    return
                n_h = max(1, min(8, int(self.n_harm.value())))
                res_ls = fit_harmonic_series_wls(
                    t_obs, y_obs, y_err, p_val, n_harmonics=n_h, linear_drift=self.drift_cb.isChecked()
                )
                if not res_ls.get("success"):
                    if not silent:
                        QMessageBox.critical(self, "Modèle", res_ls.get("message", "Échec."))
                    # fallback phase only
                    t0_med = float(np.median(t_obs))
                    phase = np.mod(t_obs - t0_med, p_val) / p_val
                    self._draw_lc_phase(t_obs, y_obs, y_err, None, phase)
                    return
                f_mod = np.asarray(res_ls["y_model"], dtype=float)
                t_ref = res_ls["t_ref"]
                omega = res_ls["omega"]
                alpha = res_ls["phase_shift_alpha"]
                phi = omega * (t_obs - t_ref)
                phase = np.mod(phi - alpha, 2.0 * np.pi) / (2.0 * np.pi)
                t0_eq = res_ls["t0_equiv"]
                med_fl = float(np.median(y_obs))
                denom = max(abs(med_fl), 1e-9)
                amp_r = res_ls["amplitude_R"]
                a_approx = float(np.clip(amp_r / denom, 0.0, 20.0))
                self.t0_edit.setText(f"{t0_eq:.6f}")
                self.a_edit.setText(f"{a_approx:.4f}")
                self.f0_edit.setText(f"{med_fl:.6f}")
                ddl = res_ls["n_dof"]
                chi2s = f"χ² = {res_ls['chi2']:.2f}" + (f" ({ddl} ddl)" if ddl else "")
                self.fit_status.setText(
                    f"Fourier (N={res_ls.get('n_harmonics', n_h)}): {chi2s} — {res_ls.get('message', '')}"
                )
                self.lc_fit_result.update(
                    {
                        "P": p_val,
                        "t0": t0_eq,
                        "A": a_approx,
                        "F0": med_fl,
                        "chi2": res_ls["chi2"],
                        "n_dof": ddl,
                        "success": True,
                        "message": "Moindres carrés harmonique",
                    }
                )
            else:
                try:
                    t0 = (
                        float(self.t0_edit.text())
                        if self.t0_edit.text().strip()
                        else float(np.median(t_obs))
                    )
                    a_val = float(self.a_edit.text())
                    f0_val = float(self.f0_edit.text())
                except ValueError:
                    if not silent:
                        QMessageBox.warning(self, "Attention", "Paramètres A, F0 ou t0 invalides.")
                    return
                if light_curve_model is None:
                    if not silent:
                        QMessageBox.critical(self, "Modèle", "light_curve_model indisponible.")
                    return
                f_mod = light_curve_model(t_obs, p_val, t0, a_val, f0_val)
                phase = np.mod(t_obs - t0, p_val) / p_val
                self.t0_edit.setText(f"{t0:.6f}")
                self.fit_status.setText("Modèle manuel (paramètres saisis).")
                self.lc_fit_result.update(
                    {
                        "P": p_val,
                        "t0": t0,
                        "A": a_val,
                        "F0": f0_val,
                        "success": True,
                        "message": "Modèle cosinus manuel",
                    }
                )
        except Exception as exc:
            logger.exception("compute_model: %s", exc)
            if not silent:
                QMessageBox.critical(self, "Modèle", f"Impossible de tracer :\n{exc}")
            return

        self._lc_phase_obs_cached = np.asarray(phase, dtype=float).copy()
        self._draw_lc_phase(t_obs, y_obs, y_err, f_mod, phase)

    def _draw_lc_phase(
        self,
        t_obs: np.ndarray,
        y_obs: np.ndarray,
        y_err: Optional[np.ndarray],
        f_mod: Optional[np.ndarray],
        phase: np.ndarray,
    ) -> None:
        self.plot_lc.clear()
        self.plot_ph.clear()
        err_item = None
        if y_err is not None:
            # Scatter + optional error bars via ErrorBarItem when finite
            ok = np.isfinite(y_err)
            if np.any(ok):
                err_item = pg.ErrorBarItem(
                    x=t_obs[ok],
                    y=y_obs[ok],
                    height=2.0 * np.abs(y_err[ok]),
                    beam=0.0,
                    pen=secondary_pen(0.8),
                )
                self.plot_lc.addItem(err_item)
        self.plot_lc.plot(
            t_obs,
            y_obs,
            pen=None,
            symbol="o",
            symbolSize=6,
            symbolBrush=accent_brush(200),
            symbolPen=None,
            name="Observations",
        )
        if f_mod is not None:
            self.plot_lc.plot(t_obs, f_mod, pen=secondary_pen(2.0), name="Modèle")
        self.plot_lc.setLabel("bottom", "Temps (JD)")
        self.plot_lc.setLabel("left", "Flux")
        self.plot_lc.addLegend(offset=(10, 10))

        if y_err is not None:
            okp = np.isfinite(y_err)
            if np.any(okp):
                self.plot_ph.addItem(
                    pg.ErrorBarItem(
                        x=phase[okp],
                        y=y_obs[okp],
                        height=2.0 * np.abs(y_err[okp]),
                        beam=0.0,
                        pen=secondary_pen(0.8),
                    )
                )
        self.plot_ph.plot(
            phase,
            y_obs,
            pen=None,
            symbol="o",
            symbolSize=6,
            symbolBrush=accent_brush(200),
            symbolPen=None,
            name="Observations",
        )
        if f_mod is not None:
            o_ph = np.argsort(phase)
            self.plot_ph.plot(phase[o_ph], f_mod[o_ph], pen=secondary_pen(2.0), name="Modèle")
        self._plot_damit_on_phase(phase, y_obs)
        self.plot_ph.setLabel("bottom", "Phase (0–1)")
        self.plot_ph.setLabel("left", "Flux")
        self.plot_ph.addLegend(offset=(10, 10))

    def _redraw_model(self) -> None:
        if self.lc_data["time"] is not None:
            self.compute_model(silent=True)

    # ------------------------------------------------------------------ DAMIT
    def _load_damit(self) -> None:
        if load_damit_light_curve_model is None:
            QMessageBox.critical(self, "DAMIT", "load_damit_light_curve_model indisponible.")
            return
        path = get_open_file_name(
            self,
            "Fichier light_curve.txt (export DAMIT)",
            self._initial_dir(),
            "Courbe DAMIT (*.txt);;Tous (*.*)",
        )
        if not path:
            return
        try:
            ph, fl = load_damit_light_curve_model(path)
            self.lc_damit_phase = ph
            self.lc_damit_flux = fl
            self.damit_status.setText(f"Chargé : {Path(path).name} ({len(ph)} pts)")
        except Exception as exc:
            logger.exception("Chargement DAMIT: %s", exc)
            QMessageBox.critical(self, "DAMIT", str(exc))
            return
        self._redraw_model()

    def _clear_damit(self) -> None:
        self.lc_damit_phase = None
        self.lc_damit_flux = None
        self.damit_status.setText("")
        self._redraw_model()

    def _damit_flux_scale(self, phase_obs, y_obs, shift: float) -> float:
        if self.lc_damit_phase is None or self.lc_damit_flux is None or damit_model_flux_at_phase is None:
            return 1.0
        ph = np.asarray(phase_obs, dtype=float)
        y = np.asarray(y_obs, dtype=float)
        m = damit_model_flux_at_phase(ph, self.lc_damit_phase, self.lc_damit_flux, shift)
        ok = np.isfinite(ph) & np.isfinite(y) & np.isfinite(m) & (np.abs(m) > 1e-12)
        if not np.any(ok):
            return 1.0
        if self.damit_scale_auto.isChecked():
            return float(np.median(y[ok]) / np.median(m[ok]))
        try:
            v = float(self.damit_scale.text())
        except ValueError:
            return 1.0
        if np.isfinite(v) and v > 0:
            return float(v)
        return 1.0

    def _plot_damit_on_phase(self, phase_obs, y_obs) -> None:
        if (
            self.lc_damit_phase is None
            or self.lc_damit_flux is None
            or not self.damit_show.isChecked()
            or damit_model_flux_at_phase is None
            or len(self.lc_damit_phase) < 2
        ):
            return
        try:
            shift = float(self.damit_shift.text()) % 1.0
        except ValueError:
            shift = 0.0
        x = np.linspace(0.0, 1.0, 720)
        m = damit_model_flux_at_phase(x, self.lc_damit_phase, self.lc_damit_flux, shift)
        scale = self._damit_flux_scale(phase_obs, y_obs, shift)
        self.plot_ph.plot(
            x,
            m * scale,
            pen=pg.mkPen((204, 85, 0), width=1.8, style=Qt.PenStyle.DashLine),
            name="DAMIT",
        )

    def _auto_align_damit(self) -> None:
        if self.lc_damit_phase is None or self.lc_damit_flux is None or damit_model_flux_at_phase is None:
            QMessageBox.warning(self, "DAMIT", "Chargez d'abord un fichier modèle DAMIT.")
            return
        ph = self._lc_phase_obs_cached
        if ph is None or self.lc_data["flux"] is None:
            QMessageBox.warning(self, "DAMIT", "Affichez d'abord la courbe de phase.")
            return
        y = np.asarray(self.lc_data["flux"], dtype=float)
        ph = np.asarray(ph, dtype=float)
        ok0 = np.isfinite(ph) & np.isfinite(y)
        if np.count_nonzero(ok0) < 3:
            QMessageBox.warning(self, "DAMIT", "Pas assez de points valides.")
            return
        ph = ph[ok0]
        y = y[ok0]
        best_s, best_cost = 0.0, float("inf")
        for s in np.linspace(0.0, 1.0, 360, endpoint=False):
            m = damit_model_flux_at_phase(ph, self.lc_damit_phase, self.lc_damit_flux, float(s))
            ok = np.isfinite(m) & (np.abs(m) > 1e-15)
            if np.count_nonzero(ok) < 3:
                continue
            a = float(np.dot(m[ok], y[ok]) / max(np.dot(m[ok], m[ok]), 1e-18))
            resid = y[ok] - a * m[ok]
            cost = float(np.mean(resid**2))
            if cost < best_cost:
                best_cost, best_s = cost, float(s)
        self.damit_shift.setText(f"{best_s:.6f}")
        self.damit_scale_auto.setChecked(True)
        self._redraw_model()

    def run_fit(self) -> None:
        if self.lc_data["time"] is None or self.lc_data["flux"] is None:
            QMessageBox.warning(self, "Attention", "Chargez d'abord un fichier.")
            return
        if fit_light_curve is None:
            QMessageBox.critical(self, "Ajustement", "fit_light_curve indisponible.")
            return
        try:
            p_init = float(self.p_edit.text())
            t0_init = (
                float(self.t0_edit.text())
                if self.t0_edit.text().strip()
                else float(np.median(self.lc_data["time"]))
            )
            a_init = float(self.a_edit.text())
            f0_init = float(self.f0_edit.text())
        except ValueError:
            p_init = self.lc_period_best["value"] or 0.5
            t0_init = float(np.median(self.lc_data["time"]))
            a_init = 0.1
            f0_init = float(np.median(self.lc_data["flux"]))
        res = fit_light_curve(
            self.lc_data["time"],
            self.lc_data["flux"],
            self.lc_data["flux_err"],
            P_init=p_init,
            t0_init=t0_init,
            A_init=a_init,
            F0_init=f0_init,
        )
        self.lc_fit_result.update(res)
        self.p_edit.setText(f"{res['P']:.6f}")
        self.t0_edit.setText(f"{res['t0']:.6f}")
        self.a_edit.setText(f"{res['A']:.4f}")
        self.f0_edit.setText(f"{res['F0']:.6f}")
        chi2_str = f"χ² = {res['chi2']:.2f}" + (f" ({res['n_dof']} ddl)" if res.get("n_dof") else "")
        msg_fit = str(res.get("message", "")) if not res["success"] else "OK"
        self.fit_status.setText(f"Ajustement: {chi2_str} — {msg_fit}")
        self.compute_model(force_manual=True)
