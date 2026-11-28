# -*- coding: utf-8 -*-
"""Étoiles Binaires Qt — CSV LC, périodogramme, PHOEBE (fit / save-load / viewer 3D)."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_open_file_name, get_save_file_name
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import accent_pen, muted_label_qss, style_plot_widget

try:
    from gui_qt.stars.binary_stars_viewer import BinaryStarsViewer

    VIEWER_AVAILABLE = True
except Exception as _viewer_exc:  # pragma: no cover
    BinaryStarsViewer = None  # type: ignore[misc, assignment]
    VIEWER_AVAILABLE = False
    logging.getLogger(__name__).warning("binary_stars_viewer indisponible : %s", _viewer_exc)

logger = logging.getLogger(__name__)

try:
    from core.periodogram_tools import run_bls, run_lomb_scargle, run_plavchan

    PERIODOGRAM_AVAILABLE = True
except Exception as e:
    PERIODOGRAM_AVAILABLE = False
    run_bls = run_lomb_scargle = run_plavchan = None  # type: ignore[misc, assignment]
    logger.warning("periodogram_tools indisponible : %s", e)

# PHOEBE (optionnel) — mock readline sur Windows comme Tk
PHOEBE_AVAILABLE = False
phoebe = None  # type: ignore[assignment]
try:
    if sys.platform == "win32" and "readline" not in sys.modules:
        import types

        _mod = types.ModuleType("readline")

        def _noop(*_a, **_k):
            return None

        for _name in (
            "add_history",
            "read_history_file",
            "write_history_file",
            "set_history_length",
            "set_completer",
            "set_completer_delims",
            "set_completion_display_matches_hook",
            "parse_and_bind",
        ):
            setattr(_mod, _name, _noop)
        _mod.get_history_length = lambda: 0  # type: ignore[attr-defined]
        sys.modules["readline"] = _mod

    import phoebe as _phoebe

    phoebe = _phoebe
    PHOEBE_AVAILABLE = True
except Exception as e:
    PHOEBE_AVAILABLE = False
    logger.warning("PHOEBE2 non disponible : %s", e)


class BinaryStarsTab(QWidget):
    """Modélisation binaires : données CSV + périodogramme + PHOEBE (simplifié)."""

    _PHOEBE_CK2004_LOGG_MAX = 5.0
    _PHOEBE_LD_COEFFS_DEFAULT = [0.6, 0.4]

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        self.lc_time: Optional[np.ndarray] = None
        self.lc_flux: Optional[np.ndarray] = None
        self.lc_error: Optional[np.ndarray] = None
        self.b: Any = None
        self._worker_refs: list = []
        self._viewer: Any = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "8-étoiles-binaires", self)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 4, 0)

        status_g = QGroupBox("1. Statut")
        sg = QVBoxLayout(status_g)
        self.phoebe_status = QLabel()
        self.phoebe_status.setWordWrap(True)
        self.phoebe_status.setStyleSheet(muted_label_qss())
        if PHOEBE_AVAILABLE and phoebe is not None:
            ver = getattr(phoebe, "__version__", "")
            self.phoebe_status.setText(f"PHOEBE2 {ver} installé" if ver else "PHOEBE2 installé")
        else:
            self.phoebe_status.setText(
                "PHOEBE2 non installé — périodogramme disponible ; "
                "modèle PHOEBE désactivé (pip install phoebe)."
            )
        sg.addWidget(self.phoebe_status)
        ll.addWidget(status_g)

        data_g = QGroupBox("2. Charger des données")
        dg = QFormLayout(data_g)
        row = QHBoxLayout()
        self.data_file = QLineEdit()
        row.addWidget(self.data_file, 1)
        b_br = QPushButton("Parcourir")
        b_br.clicked.connect(self._browse_data)
        row.addWidget(b_br)
        rw = QWidget()
        rw.setLayout(row)
        dg.addRow("CSV :", rw)
        hint = QLabel("Colonnes : time/times, flux/fluxes, error/ferrs (optionnel).")
        hint.setStyleSheet(muted_label_qss())
        dg.addRow(hint)
        b_load = QPushButton("Charger les données")
        b_load.clicked.connect(self._load_data)
        dg.addRow(b_load)
        ll.addWidget(data_g)

        perio_g = QGroupBox("3. Périodogramme")
        pg_f = QFormLayout(perio_g)
        self.min_p = QDoubleSpinBox()
        self.min_p.setRange(0.01, 1e4)
        self.min_p.setValue(0.5)
        self.min_p.setDecimals(4)
        self.max_p = QDoubleSpinBox()
        self.max_p.setRange(0.02, 1e4)
        self.max_p.setValue(10.0)
        self.max_p.setDecimals(4)
        self.bls_detrend = QCheckBox("Détrend poly (BLS)")
        self.bls_deg = QSpinBox()
        self.bls_deg.setRange(1, 5)
        self.bls_deg.setValue(2)
        pg_f.addRow("Min P (j) :", self.min_p)
        pg_f.addRow("Max P (j) :", self.max_p)
        pg_f.addRow(self.bls_detrend)
        pg_f.addRow("Degré détrend :", self.bls_deg)
        btn_row = QHBoxLayout()
        for label, algo in (
            ("Lomb-Scargle", "LS"),
            ("BLS", "BLS"),
            ("Plavchan", "PLAV"),
        ):
            b = QPushButton(label)
            b.clicked.connect(lambda checked=False, a=algo: self._run_periodogram(a))
            btn_row.addWidget(b)
        bw = QWidget()
        bw.setLayout(btn_row)
        pg_f.addRow(bw)
        ll.addWidget(perio_g)

        model_g = QGroupBox("4. Bundle PHOEBE + calcul")
        mf = QFormLayout(model_g)
        self.system_type = QComboBox()
        self.system_type.addItem("Binaire à éclipses", "binary")
        self.system_type.addItem("Système de contact", "contact")
        self.period = QLineEdit("1.0")
        self.t0 = QLineEdit("0.0")
        self.incl = QLineEdit("80.0")
        mf.addRow("Type :", self.system_type)
        mf.addRow("Période (j) :", self.period)
        mf.addRow("t0 :", self.t0)
        mf.addRow("Inclinaison (°) :", self.incl)
        b_bundle = QPushButton("Créer bundle")
        b_bundle.clicked.connect(self._create_bundle)
        b_compute = QPushButton("Calculer modèle")
        b_compute.clicked.connect(self._compute_model)
        b_fit = QPushButton("Ajuster les paramètres")
        b_fit.setToolTip("L-BFGS-B : minimise χ² sur période / t0 / inclinaison vs LC observée")
        b_fit.clicked.connect(self._fit_parameters)
        b_viewer = QPushButton("Ouvrir viewer 3D")
        b_viewer.clicked.connect(self._open_viewer)
        mf.addRow(b_bundle)
        mf.addRow(b_compute)
        mf.addRow(b_fit)
        mf.addRow(b_viewer)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        mf.addRow(self.progress)
        self.progress_label = QLabel("")
        self.progress_label.setStyleSheet(muted_label_qss())
        mf.addRow(self.progress_label)
        ll.addWidget(model_g)

        io_g = QGroupBox("5. Sauvegarder / Charger")
        io_l = QVBoxLayout(io_g)
        b_save = QPushButton("Sauvegarder le Bundle (.phoebe)")
        b_save.clicked.connect(self._save_bundle)
        b_load = QPushButton("Charger un Bundle (.phoebe)")
        b_load.clicked.connect(self._load_bundle)
        io_l.addWidget(b_save)
        io_l.addWidget(b_load)
        ll.addWidget(io_g)
        ll.addStretch(1)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        self.plot_lc = pg.PlotWidget(title="Courbe de lumière")
        style_plot_widget(self.plot_lc)
        self.plot_lc.setLabel("bottom", "Temps (JD)")
        self.plot_lc.setLabel("left", "Flux")
        rl.addWidget(self.plot_lc, 1)
        self.plot_perio = pg.PlotWidget(title="Périodogramme")
        style_plot_widget(self.plot_perio)
        self.plot_perio.setLabel("bottom", "Période (j)")
        self.plot_perio.setLabel("left", "Puissance")
        rl.addWidget(self.plot_perio, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)

    def _browse_data(self) -> None:
        path = get_open_file_name(
            self,
            "CSV courbe de lumière",
            directory=str(self.base_dir),
            filter="CSV (*.csv);;Tous (*.*)",
        )
        if path:
            self.data_file.setText(path)

    def _load_data(self) -> None:
        import pandas as pd

        file_path = self.data_file.text().strip()
        if not file_path:
            QMessageBox.warning(self, "Attention", "Sélectionnez d'abord un fichier!")
            return
        try:
            df = pd.read_csv(file_path)
            time_col = "time" if "time" in df.columns else ("times" if "times" in df.columns else None)
            flux_col = "flux" if "flux" in df.columns else ("fluxes" if "fluxes" in df.columns else None)
            if time_col is None or flux_col is None:
                QMessageBox.critical(
                    self,
                    "Erreur",
                    "Colonnes requises : time/times et flux/fluxes.\n"
                    f"Trouvées : {', '.join(map(str, df.columns))}",
                )
                return
            self.lc_time = df[time_col].values.astype(float)
            self.lc_flux = df[flux_col].values.astype(float)
            err_col = "error" if "error" in df.columns else ("ferrs" if "ferrs" in df.columns else None)
            self.lc_error = df[err_col].values.astype(float) if err_col else None

            self.plot_lc.clear()
            if self.lc_error is not None:
                err = pg.ErrorBarItem(
                    x=self.lc_time,
                    y=self.lc_flux,
                    height=2 * self.lc_error,
                    beam=0.0,
                    pen=accent_pen(1.0),
                )
                self.plot_lc.addItem(err)
            self.plot_lc.plot(
                self.lc_time,
                self.lc_flux,
                pen=None,
                symbol="o",
                symbolSize=5,
                symbolBrush=pg.mkBrush(224, 160, 58, 160),
            )
            QMessageBox.information(self, "Succès", f"Données chargées : {len(self.lc_time)} points")
        except Exception as exc:
            logger.exception("Chargement CSV binaires")
            QMessageBox.critical(self, "Erreur", f"Chargement : {exc}")

    def _run_periodogram(self, algo: str) -> None:
        if not PERIODOGRAM_AVAILABLE:
            QMessageBox.critical(self, "Erreur", "Module périodogramme non disponible.")
            return
        if self.lc_time is None or self.lc_flux is None:
            QMessageBox.warning(self, "Attention", "Chargez d'abord des données.")
            return
        min_p = float(self.min_p.value())
        max_p = float(self.max_p.value())
        if min_p >= max_p:
            QMessageBox.critical(self, "Erreur", "Min P doit être < Max P.")
            return
        bls_detrend = self.bls_detrend.isChecked()
        bls_deg = int(self.bls_deg.value())
        t = self.lc_time
        f = self.lc_flux

        def task():
            if algo == "LS":
                return ("Lomb-Scargle",) + run_lomb_scargle(t, f, min_period=min_p, max_period=max_p)
            if algo == "BLS":
                name = "BLS (Transit)"
                if bls_detrend:
                    name = f"{name}, détrend °{bls_deg}"
                res = run_bls(
                    t, f, min_period=min_p, max_period=max_p, detrend=bls_detrend, detrend_degree=bls_deg
                )
                return (name,) + res
            if algo == "PLAV":
                return ("Plavchan",) + run_plavchan(t, f, min_period=min_p, max_period=max_p)
            raise ValueError(f"Algo inconnu : {algo}")

        def done(res):
            if not res:
                return
            name, periods, powers, best = res[0], res[1], res[2], res[3]
            self.plot_perio.clear()
            self.plot_perio.plot(periods, powers, pen=accent_pen(1.2))
            self.plot_perio.addLine(x=best, pen=pg.mkPen((196, 92, 92), width=1.5, style=Qt.PenStyle.DashLine))
            self.plot_perio.setTitle(f"{name} — pic {best:.5f} j")
            self.period.setText(f"{best:.6f}")
            QMessageBox.information(
                self, "Périodogramme", f"Période détectée : {best:.6f} j\nCopiée dans « Période »."
            )

        def err(msg: str):
            QMessageBox.critical(self, "Erreur calcul", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _create_bundle(self) -> None:
        if not PHOEBE_AVAILABLE or phoebe is None:
            QMessageBox.critical(self, "Erreur", "PHOEBE2 n'est pas installé!")
            return
        try:
            st = self.system_type.currentData()
            if st == "contact":
                self.b = phoebe.default_binary(contact_binary=True)
            else:
                self.b = phoebe.default_binary()
            QMessageBox.information(self, "Succès", f"Bundle créé ({st}).")
        except Exception as exc:
            logger.exception("create_bundle")
            QMessageBox.critical(self, "Erreur", str(exc))

    def _configure_phoebe_ld_if_needed(self) -> None:
        if self.b is None:
            return
        b = self.b
        compute = b.computes[0] if len(b.computes) else "phoebe01"
        need = False
        try:
            period = float(b.get_value("period", component="binary"))
            if period < 1.0:
                need = True
        except Exception:
            pass
        for comp in ("primary", "secondary"):
            try:
                logg = float(b.get_value("logg", component=comp))
                if logg > self._PHOEBE_CK2004_LOGG_MAX:
                    need = True
            except Exception:
                pass
        if not need:
            return
        coeffs = list(self._PHOEBE_LD_COEFFS_DEFAULT)
        for comp in ("primary", "secondary"):
            try:
                b.set_value("atm", "blackbody", compute=compute, component=comp)
            except Exception:
                pass
            for ds in b.datasets:
                try:
                    b.set_value("ld_mode", "manual", dataset=ds, component=comp)
                    b.set_value("ld_func", "linear", dataset=ds, component=comp)
                    b.set_value("ld_coeffs", coeffs, dataset=ds, component=comp)
                except Exception:
                    pass

    def _compute_model(self) -> None:
        if not PHOEBE_AVAILABLE or phoebe is None:
            QMessageBox.critical(self, "Erreur", "PHOEBE2 n'est pas installé!")
            return
        if self.b is None:
            QMessageBox.warning(self, "Attention", "Créez d'abord un Bundle!")
            return
        try:
            period = float(self.period.text().replace(",", "."))
            t0 = float(self.t0.text().replace(",", "."))
            incl = float(self.incl.text().replace(",", "."))
        except ValueError:
            QMessageBox.critical(self, "Erreur", "Période / t0 / inclinaison invalides.")
            return

        bundle = self.b
        lc_time = self.lc_time
        lc_flux = self.lc_flux
        self.progress.setVisible(True)

        def task():
            bundle["period@binary"] = period
            bundle["t0@system"] = t0
            bundle["incl@binary"] = incl
            if len(bundle.datasets) == 0:
                if lc_time is not None:
                    bundle.add_dataset("lc", times=lc_time, dataset="lc01")
                else:
                    times = np.linspace(0, period, 100)
                    bundle.add_dataset("lc", times=times, dataset="lc01")
            # LD correctif (appelé hors thread UI mais sur même objet)
            compute = bundle.computes[0] if len(bundle.computes) else "phoebe01"
            try:
                pval = float(bundle.get_value("period", component="binary"))
                need = pval < 1.0
            except Exception:
                need = False
            if need:
                coeffs = [0.6, 0.4]
                for comp in ("primary", "secondary"):
                    try:
                        bundle.set_value("atm", "blackbody", compute=compute, component=comp)
                    except Exception:
                        pass
            bundle.run_compute(compute="phoebe01")
            dataset_labels = bundle.datasets
            if len(dataset_labels) == 0:
                return None
            dataset_label = dataset_labels[0]
            times = bundle[f"value@times@{dataset_label}@model"]
            fluxes = bundle[f"value@fluxes@{dataset_label}@model"]
            fluxes = np.asarray(fluxes, dtype=float)
            if lc_flux is not None and np.nanmedian(fluxes) != 0:
                fluxes = fluxes / np.nanmedian(fluxes) * np.nanmedian(lc_flux)
            return np.asarray(times, dtype=float), fluxes

        def done(res):
            self.progress.setVisible(False)
            if res is None:
                QMessageBox.warning(self, "Modèle", "Aucun dataset modèle.")
                return
            times, fluxes = res
            self.plot_lc.clear()
            if self.lc_time is not None and self.lc_flux is not None:
                self.plot_lc.plot(
                    self.lc_time,
                    self.lc_flux,
                    pen=None,
                    symbol="o",
                    symbolSize=5,
                    symbolBrush=pg.mkBrush(224, 160, 58, 140),
                    name="Obs",
                )
            self.plot_lc.plot(times, fluxes, pen=accent_pen(1.8), name="Modèle")
            QMessageBox.information(self, "Succès", "Modèle PHOEBE calculé.")

        def err(msg: str):
            self.progress.setVisible(False)
            QMessageBox.critical(self, "Erreur", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _fit_parameters(self) -> None:
        """Ajuste période, t0 et inclinaison (L-BFGS-B, χ² vs LC observée)."""
        logger.info("[PHOEBE] fit_parameters demandé")
        if not PHOEBE_AVAILABLE or phoebe is None:
            QMessageBox.critical(self, "Erreur", "PHOEBE2 n'est pas installé!")
            return
        if self.b is None:
            QMessageBox.warning(self, "Attention", "Créez d'abord un Bundle (étape 4).")
            return
        if self.lc_time is None or self.lc_flux is None:
            QMessageBox.warning(self, "Attention", "Chargez des données observées (étape 2).")
            return
        try:
            period0 = float(self.period.text().replace(",", "."))
            t0_0 = float(self.t0.text().replace(",", "."))
            incl0 = float(self.incl.text().replace(",", "."))
        except ValueError:
            QMessageBox.critical(self, "Erreur", "Période / t0 / inclinaison invalides.")
            return

        bundle = self.b
        lc_time = np.asarray(self.lc_time, dtype=float)
        lc_flux = np.asarray(self.lc_flux, dtype=float)
        lc_error = None if self.lc_error is None else np.asarray(self.lc_error, dtype=float)
        ld_max = self._PHOEBE_CK2004_LOGG_MAX
        ld_coeffs = list(self._PHOEBE_LD_COEFFS_DEFAULT)

        if len(bundle.datasets) == 0:
            try:
                bundle.add_dataset("lc", times=lc_time, dataset="lc01")
            except Exception as exc:
                QMessageBox.critical(self, "Erreur", f"Dataset LC : {exc}")
                return

        self.progress.setVisible(True)
        self.progress_label.setText("Ajustement en cours…")

        def _configure_ld(b) -> None:
            compute = b.computes[0] if len(b.computes) else "phoebe01"
            need = False
            try:
                period = float(b.get_value("period", component="binary"))
                if period < 1.0:
                    need = True
            except Exception:
                pass
            for comp in ("primary", "secondary"):
                try:
                    logg = float(b.get_value("logg", component=comp))
                    if logg > ld_max:
                        need = True
                except Exception:
                    pass
            if not need:
                return
            for comp in ("primary", "secondary"):
                try:
                    b.set_value("atm", "blackbody", compute=compute, component=comp)
                except Exception:
                    pass
                for ds in b.datasets:
                    try:
                        b.set_value("ld_mode", "manual", dataset=ds, component=comp)
                        b.set_value("ld_func", "linear", dataset=ds, component=comp)
                        b.set_value("ld_coeffs", ld_coeffs, dataset=ds, component=comp)
                    except Exception:
                        pass

        def objective(x):
            period, t0, incl = float(x[0]), float(x[1]), float(x[2])
            try:
                bundle["period@binary"] = period
                bundle["t0@system"] = t0
                bundle["incl@binary"] = incl
                _configure_ld(bundle)
                bundle.run_compute(compute="phoebe01")
                fmod = np.asarray(bundle["value@fluxes@lc01@model"], dtype=float)
            except Exception:
                return 1e30
            fmax = np.nanmax(fmod)
            if fmax <= 0:
                return 1e30
            fmod_norm = fmod / fmax
            if lc_error is not None and np.all(lc_error > 0):
                return float(np.sum(((lc_flux - fmod_norm) / lc_error) ** 2))
            return float(np.sum((lc_flux - fmod_norm) ** 2))

        def task():
            from scipy.optimize import minimize

            t_min, t_max = float(np.min(lc_time)), float(np.max(lc_time))
            bounds = [
                (max(0.1, period0 * 0.5), min(100.0, period0 * 2.0)),
                (t_min - 2 * period0, t_max + 2 * period0),
                (50.0, 90.0),
            ]
            res = minimize(
                objective,
                x0=[period0, t0_0, incl0],
                method="L-BFGS-B",
                bounds=bounds,
                options=dict(maxfun=80, maxiter=40),
            )
            return (
                float(res.x[0]),
                float(res.x[1]),
                float(res.x[2]),
                float(res.fun),
                bool(res.success),
            )

        def done(res):
            self.progress.setVisible(False)
            self.progress_label.setText("Ajustement terminé.")
            if not res:
                return
            p, t0, incl, chi2, _ok = res
            self.period.setText(f"{p:.6f}")
            self.t0.setText(f"{t0:.6f}")
            self.incl.setText(f"{incl:.2f}")
            logger.info(
                "[PHOEBE] Ajustement: period=%.6f t0=%.6f incl=%.2f chi2=%.2f",
                p,
                t0,
                incl,
                chi2,
            )
            QMessageBox.information(
                self,
                "Ajustement terminé",
                "Paramètres ajustés :\n\n"
                f"Période = {p:.6f} j\n"
                f"t0 = {t0:.6f}\n"
                f"Inclinaison = {incl:.2f}°\n\n"
                f"Chi² = {chi2:.2f}\n\n"
                "Le modèle va être recalculé.",
            )
            self._compute_model()

        def err(msg: str):
            self.progress.setVisible(False)
            self.progress_label.setText("")
            QMessageBox.critical(self, "Erreur", f"Erreur lors de l'ajustement : {msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _save_bundle(self) -> None:
        """Sauvegarde le Bundle PHOEBE2 au format .phoebe."""
        logger.debug("[PHOEBE] save_bundle")
        if not PHOEBE_AVAILABLE or phoebe is None:
            QMessageBox.critical(self, "Erreur", "PHOEBE2 n'est pas installé!")
            return
        if self.b is None:
            QMessageBox.warning(self, "Attention", "Créez d'abord un Bundle!")
            return
        path = get_save_file_name(
            self,
            "Sauvegarder le Bundle PHOEBE",
            directory=str(self.base_dir),
            filter="PHOEBE (*.phoebe);;Tous (*.*)",
        )
        if not path:
            return
        if not path.lower().endswith(".phoebe"):
            path = path + ".phoebe"
        try:
            self.b.save(path)
            logger.info("[PHOEBE] Bundle sauvegardé: %s", path)
            QMessageBox.information(self, "Succès", f"Bundle sauvegardé :\n{path}")
        except Exception as exc:
            logger.exception("save_bundle")
            QMessageBox.critical(self, "Erreur", f"Erreur lors de la sauvegarde : {exc}")

    def _load_bundle(self) -> None:
        """Charge un Bundle PHOEBE2 (.phoebe)."""
        logger.debug("[PHOEBE] load_bundle")
        if not PHOEBE_AVAILABLE or phoebe is None:
            QMessageBox.critical(self, "Erreur", "PHOEBE2 n'est pas installé!")
            return
        path = get_open_file_name(
            self,
            "Charger un Bundle PHOEBE",
            directory=str(self.base_dir),
            filter="PHOEBE (*.phoebe);;Tous (*.*)",
        )
        if not path:
            return
        try:
            self.b = phoebe.open(path)
            logger.info("[PHOEBE] Bundle chargé: %s", path)
            try:
                self.period.setText(f"{float(self.b.get_value('period', component='binary')):.6f}")
            except Exception:
                pass
            try:
                self.t0.setText(f"{float(self.b.get_value('t0', context='system')):.6f}")
            except Exception:
                try:
                    self.t0.setText(f"{float(self.b['t0@system']):.6f}")
                except Exception:
                    pass
            try:
                self.incl.setText(f"{float(self.b.get_value('incl', component='binary')):.2f}")
            except Exception:
                pass
            QMessageBox.information(self, "Succès", f"Bundle chargé :\n{path}")
        except Exception as exc:
            logger.exception("load_bundle")
            QMessageBox.critical(self, "Erreur", f"Erreur lors du chargement : {exc}")

    def _open_viewer(self) -> None:
        """Ouvre la fenêtre de visualisation orbitale 3D (Qt)."""
        logger.debug("[PHOEBE] open_viewer")
        if not VIEWER_AVAILABLE or BinaryStarsViewer is None:
            QMessageBox.critical(
                self,
                "Erreur",
                "Le module de visualisation n'est pas disponible.\n"
                "Assurez-vous que gui_qt/stars/binary_stars_viewer.py existe.",
            )
            return
        try:
            self._viewer = BinaryStarsViewer(self, bundle=self.b)
            self._viewer.show()
            logger.info("[PHOEBE] Fenêtre de visualisation 3D ouverte")
        except Exception as exc:
            logger.exception("open_viewer")
            QMessageBox.critical(
                self, "Erreur", f"Erreur lors de l'ouverture de la visualisation : {exc}"
            )
