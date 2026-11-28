# -*- coding: utf-8 -*-
"""Onglet Qt BEER — fit courbe de phase Beaming / Ellipsoïdal / Réflexion."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.beer_pipeline import (
    HAT_P_7_BEER_PRESET,
    BeerEphemeris,
    BeerFitResult,
    download_lightkurve_lc,
    read_lc_csv,
    run_beer_analysis,
)
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import (
    ACCENT_RGB,
    SERIES_MUTED_RGB,
    SERIES_SECONDARY_RGB,
    accent_label_qss,
    muted_label_qss,
    style_plot_widget,
)

logger = logging.getLogger(__name__)


def _fmt(val: Optional[float], prec: int = 2, unit: str = "") -> str:
    if val is None or not np.isfinite(val):
        return "—"
    u = f" {unit}" if unit else ""
    return f"{val:.{prec}f}{u}"


def _pct(p: float) -> str:
    if not np.isfinite(p):
        return "—"
    return f"{100.0 * float(np.clip(p, 0.0, 1.0)):.0f} %"


class BeerTab(QWidget):
    """Panneau BEER (Ciel profond)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._lc: dict[str, np.ndarray] | None = None
        self._result: BeerFitResult | None = None
        self._thread = None
        self._worker = None
        self._lk_cancel: threading.Event | None = None
        self._build_ui()
        self._apply_hatp7_preset()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "4-photométrie-exoplanètes", self)

        title = QLabel("BEER — Beaming · Ellipsoïdal · Réflexion")
        title.setStyleSheet(accent_label_qss())
        root.addWidget(title)
        hint = QLabel(
            "Fit Fourier hors transit/occultation → A_b, A_e, A_r, Ag effectif, Tb, "
            "test Mp et probabilités de détection."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(muted_label_qss())
        root.addWidget(hint)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_host = QWidget()
        left = QVBoxLayout(left_host)
        left_scroll.setWidget(left_host)
        split.addWidget(left_scroll)

        # --- Données ---
        g_data = QGroupBox("1. Courbe de lumière")
        dform = QFormLayout(g_data)
        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("CSV time, flux[, flux_err]")
        btn_browse = QPushButton("Parcourir…")
        btn_browse.clicked.connect(self._browse_csv)
        row.addWidget(self.path_edit, 1)
        row.addWidget(btn_browse)
        dform.addRow("Fichier", row)

        lk_row = QHBoxLayout()
        self.target_edit = QLineEdit("HAT-P-7")
        self.target_edit.setToolTip(
            "Nom (ex. Kepler-76b, HAT-P-7) ou identifiant MAST (KIC 4570949, TIC …). "
            "Les noms sont résolus via Sesame puis search par coordonnées "
            "(le search MAST par nom seul peut bloquer sous Windows)."
        )
        self.mission_combo = QComboBox()
        self.mission_combo.addItems(["Kepler", "TESS", "K2"])
        self.btn_lk = QPushButton("Télécharger lightkurve")
        self.btn_lk.clicked.connect(self._download_lk)
        self.btn_lk_cancel = QPushButton("Annuler")
        self.btn_lk_cancel.setEnabled(False)
        self.btn_lk_cancel.clicked.connect(self._cancel_lk)
        lk_row.addWidget(self.target_edit, 1)
        lk_row.addWidget(self.mission_combo)
        lk_row.addWidget(self.btn_lk)
        lk_row.addWidget(self.btn_lk_cancel)
        dform.addRow("Cible MAST", lk_row)
        left.addWidget(g_data)

        # --- Éphémérides ---
        g_eph = QGroupBox("2. Éphémérides / géométrie")
        eform = QFormLayout(g_eph)
        self.spins: dict[str, QDoubleSpinBox] = {}

        def spin(key: str, lo: float, hi: float, step: float, decimals: int = 6) -> QDoubleSpinBox:
            w = QDoubleSpinBox()
            w.setRange(lo, hi)
            w.setDecimals(decimals)
            w.setSingleStep(step)
            w.setMaximumWidth(160)
            self.spins[key] = w
            return w

        eform.addRow("P [j]", spin("period_d", 0.1, 100.0, 0.0001, 7))
        eform.addRow("T0 [BJD]", spin("t0_bjd", 2_400_000.0, 2_500_000.0, 0.0001, 5))
        eform.addRow("a/R★", spin("a_over_rs", 1.0, 50.0, 0.01, 3))
        eform.addRow("Rp/R★", spin("rp_over_rs", 0.001, 0.5, 0.001, 4))
        eform.addRow("i [°]", spin("inclination_deg", 50.0, 90.0, 0.1, 2))
        eform.addRow("M★ [M☉]", spin("mstar_msun", 0.1, 3.0, 0.01, 3))
        eform.addRow("Teff [K]", spin("teff_k", 3000.0, 10000.0, 10.0, 0))
        eform.addRow("K RV [m/s]", spin("k_rv_ms", 0.0, 2000.0, 1.0, 1))
        eform.addRow("Mp RV [MJup]", spin("mp_rv_mjup", 0.0, 30.0, 0.01, 3))
        eform.addRow("λ eff. [nm]", spin("lambda_nm", 400.0, 1200.0, 10.0, 0))
        eform.addRow("Demi-largeur transit (φ)", spin("transit_half_phase", 0.005, 0.15, 0.005, 3))
        eform.addRow(
            "Demi-largeur occultation (φ)",
            spin("occultation_half_phase", 0.005, 0.15, 0.005, 3),
        )
        left.addWidget(g_eph)

        # --- Options fit ---
        g_opt = QGroupBox("3. Fit")
        oform = QFormLayout(g_opt)
        self.chk_detrend = QCheckBox("Detrend doux (masque transit + occultation)")
        self.chk_detrend.setChecked(True)
        oform.addRow(self.chk_detrend)
        self.detrend_combo = QComboBox()
        self.detrend_combo.addItems(["auto", "wotan", "poly"])
        oform.addRow("Méthode detrend", self.detrend_combo)
        self.btn_run = QPushButton("Lancer l’analyse BEER")
        self.btn_run.clicked.connect(self._run_fit)
        oform.addRow(self.btn_run)
        left.addWidget(g_opt)

        # --- Résultats texte ---
        g_out = QGroupBox("4. Résultats")
        ov = QVBoxLayout(g_out)
        self.out_text = QTextEdit()
        self.out_text.setReadOnly(True)
        self.out_text.setMinimumHeight(220)
        ov.addWidget(self.out_text)
        self.btn_reset = QPushButton("Reset")
        self.btn_reset.setToolTip(
            "Effacer les résultats et les graphiques pour relancer avec d’autres paramètres."
        )
        self.btn_reset.clicked.connect(self._reset_results)
        ov.addWidget(self.btn_reset)
        left.addWidget(g_out)
        left.addStretch(1)

        # --- Plots ---
        right = QWidget()
        rv = QVBoxLayout(right)
        self.plot_phase = pg.PlotWidget(title="Courbe de phase OOT + modèle BEER")
        style_plot_widget(self.plot_phase)
        self.plot_phase.setLabel("bottom", "Phase orbitale φ")
        self.plot_phase.setLabel("left", "Flux relatif")
        rv.addWidget(self.plot_phase, 2)

        self.plot_comp = pg.PlotWidget(title="Composantes A_b / A_e / A_r")
        style_plot_widget(self.plot_comp)
        self.plot_comp.setLabel("bottom", "Phase orbitale φ")
        self.plot_comp.setLabel("left", "ΔF / F")
        self.plot_comp.addLegend(offset=(10, 10))
        rv.addWidget(self.plot_comp, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([420, 780])

        self.status = QLabel("Prêt.")
        self.status.setStyleSheet(muted_label_qss())
        root.addWidget(self.status)

    def _reset_results(self) -> None:
        """Efface résultats / plots ; conserve LC et champs pour un nouveau fit."""
        self._result = None
        self.out_text.clear()
        self.plot_phase.clear()
        self.plot_comp.clear()
        self.plot_comp.addLegend(offset=(10, 10))
        self.btn_run.setEnabled(True)
        n = len(self._lc["time"]) if self._lc is not None else 0
        if n:
            self.status.setText(
                f"Reset — LC conservée ({n} points). Modifiez les paramètres puis relancez."
            )
        else:
            self.status.setText("Reset — chargez une LC, puis lancez l’analyse.")

    def _apply_hatp7_preset(self) -> None:
        p = HAT_P_7_BEER_PRESET
        mapping = {
            "period_d": p["period_d"],
            "t0_bjd": p["t0_bjd"],
            "a_over_rs": p["a_over_rs"],
            "rp_over_rs": p["rp_over_rs"],
            "inclination_deg": p["inclination_deg"],
            "mstar_msun": p["mstar_msun"],
            "teff_k": p["teff_k"],
            "k_rv_ms": p["k_rv_ms"],
            "mp_rv_mjup": p["mp_rv_mjup"],
            "lambda_nm": p["lambda_nm"],
            "transit_half_phase": p["transit_half_phase"],
            "occultation_half_phase": p["occultation_half_phase"],
        }
        for k, v in mapping.items():
            if k in self.spins:
                self.spins[k].setValue(float(v))
        self.target_edit.setText("HAT-P-7")
        self.status.setText("Préset HAT-P-7 b chargé.")

    def _eph_from_ui(self) -> BeerEphemeris:
        s = self.spins
        k = float(s["k_rv_ms"].value())
        mp = float(s["mp_rv_mjup"].value())
        return BeerEphemeris(
            period_d=float(s["period_d"].value()),
            t0_bjd=float(s["t0_bjd"].value()),
            a_over_rs=float(s["a_over_rs"].value()),
            rp_over_rs=float(s["rp_over_rs"].value()),
            inclination_deg=float(s["inclination_deg"].value()),
            mstar_msun=float(s["mstar_msun"].value()),
            teff_k=float(s["teff_k"].value()),
            transit_half_phase=float(s["transit_half_phase"].value()),
            occultation_half_phase=float(s["occultation_half_phase"].value()),
            k_rv_ms=k if k > 0 else None,
            mp_rv_mjup=mp if mp > 0 else None,
            lambda_nm=float(s["lambda_nm"].value()),
        )

    # ------------------------------------------------------------------ data
    def _browse_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Courbe de lumière CSV",
            "",
            "CSV / TXT (*.csv *.txt *.dat);;Tous (*.*)",
        )
        if not path:
            return
        self.path_edit.setText(path)
        try:
            self._lc = read_lc_csv(path)
            n = len(self._lc["time"])
            self.status.setText(f"CSV chargé : {n} points — {path}")
        except Exception as exc:
            QMessageBox.warning(self, "Lecture CSV", str(exc))

    def _set_lk_busy(self, busy: bool) -> None:
        self.btn_lk.setEnabled(not busy)
        self.btn_lk_cancel.setEnabled(busy)
        self.btn_run.setEnabled(not busy and self._lc is not None)
        if not busy and self._lc is None:
            self.btn_run.setEnabled(True)

    def _cancel_lk(self) -> None:
        if self._lk_cancel is not None:
            self._lk_cancel.set()
            self.status.setText("Annulation demandée…")

    def _download_lk(self) -> None:
        target = self.target_edit.text().strip()
        if not target:
            QMessageBox.information(self, "lightkurve", "Indiquez une cible (ex. HAT-P-7).")
            return
        if self._lk_cancel is not None and not self._lk_cancel.is_set():
            # Un téléchargement est déjà en cours
            if self.btn_lk_cancel.isEnabled():
                QMessageBox.information(
                    self,
                    "lightkurve",
                    "Un téléchargement est déjà en cours. Utilisez Annuler.",
                )
                return
        mission = self.mission_combo.currentText()
        self._lk_cancel = threading.Event()
        self._set_lk_busy(True)
        self.status.setText(f"Téléchargement lightkurve {mission} / {target}…")

        cancel_event = self._lk_cancel

        def work(progress=None, cancel_event=cancel_event) -> dict[str, np.ndarray]:
            return download_lightkurve_lc(
                target,
                mission=mission,
                progress=progress,
                cancel_event=cancel_event,
            )

        self._thread, self._worker = run_in_thread(
            work,
            progress=None,
            cancel_event=cancel_event,
            on_finished=self._on_lk_done,
            on_error=self._on_lk_error,
            on_progress=lambda msg: self.status.setText(str(msg)),
            parent=self,
        )

    def _on_lk_error(self, msg: str) -> None:
        self._set_lk_busy(False)
        self._lk_cancel = None
        if "annul" in msg.lower():
            self.status.setText("Téléchargement annulé.")
            return
        self.status.setText("Erreur lightkurve.")
        QMessageBox.warning(self, "BEER / lightkurve", msg)

    def _on_lk_done(self, lc: dict[str, np.ndarray]) -> None:
        self._set_lk_busy(False)
        self._lk_cancel = None
        self._lc = lc
        self.btn_run.setEnabled(True)
        self.path_edit.setText(f"(lightkurve {self.mission_combo.currentText()})")
        self.status.setText(f"LC lightkurve : {len(lc['time'])} points.")

    # ------------------------------------------------------------------ fit
    def _run_fit(self) -> None:
        if self._lc is None:
            QMessageBox.information(
                self,
                "BEER",
                "Chargez un CSV ou une LC lightkurve.",
            )
            return
        eph = self._eph_from_ui()
        lc = self._lc
        detrend = self.chk_detrend.isChecked()
        method = self.detrend_combo.currentText()
        self.btn_run.setEnabled(False)
        self.status.setText("Fit BEER en cours…")

        def work() -> BeerFitResult:
            return run_beer_analysis(
                lc["time"],
                lc["flux"],
                lc.get("flux_err"),
                eph=eph,
                detrend=detrend,
                detrend_method=method,
            )

        self._thread, self._worker = run_in_thread(
            work,
            on_finished=self._on_fit_done,
            on_error=self._on_error,
            parent=self,
        )

    def _on_error(self, msg: str) -> None:
        self._set_lk_busy(False)
        self.btn_run.setEnabled(True)
        self.status.setText("Erreur.")
        QMessageBox.warning(self, "BEER", msg)

    def _on_fit_done(self, res: BeerFitResult) -> None:
        self.btn_run.setEnabled(True)
        self._result = res
        self._fill_results(res)
        self._plot_results(res)
        self.status.setText(
            f"Fit OK — n={res.n_points}, χ²_red={res.chi2_red:.2f}, "
            f"Ag≈{_fmt(res.ag_eff, 3)}"
        )

    def _fill_results(self, res: BeerFitResult) -> None:
        lines = [
            "=== Amplitudes BEER ===",
            f"A_b (beaming)     = {_fmt(res.a_b_ppm, 2)} ± {_fmt(res.a_b_err_ppm, 2)} ppm   "
            f"SNR={_fmt(res.snr_b, 1)}   P(détect.)={_pct(res.prob_b)}",
            f"A_e (ellipsoïdal) = {_fmt(res.a_e_ppm, 2)} ± {_fmt(res.a_e_err_ppm, 2)} ppm   "
            f"SNR={_fmt(res.snr_e, 1)}   P(détect.)={_pct(res.prob_e)}",
            f"A_r (réflexion)   = {_fmt(res.a_r_ppm, 2)} ± {_fmt(res.a_r_err_ppm, 2)} ppm   "
            f"SNR={_fmt(res.snr_r, 1)}   P(détect.)={_pct(res.prob_r)}",
            f"δ (offset hotspot)= {_fmt(res.delta_deg, 1)} °",
            "",
            "=== Albédo / température ===",
            f"Ag effectif (bande) = {_fmt(res.ag_eff, 3)} ± {_fmt(res.ag_err, 3)}",
            f"Tb jour  ≈ {_fmt(res.tb_day_k, 0, 'K')}   |   Tb nuit ≈ {_fmt(res.tb_night_k, 0, 'K')}",
            "  (Tb : approximation corps noir bande ; Ag effectif = A_r / (Rp/a)²)",
            "",
            "=== Test Mp ===",
            f"Mp (beaming)     = {_fmt(res.mp_beam_mjup, 2)} MJup",
            f"Mp (ellipsoïdal) = {_fmt(res.mp_ellip_mjup, 2)} MJup",
            f"Mp (RV)          = {_fmt(res.mp_rv_mjup, 2)} MJup"
            if res.mp_rv_mjup is not None
            else "Mp (RV)          = —",
        ]
        mt = res.mp_test or {}
        if mt.get("consistent") is True:
            lines.append("Cohérence Mp : OUI (< 50 % d’écart relatif).")
        elif mt.get("consistent") is False:
            lines.append("Cohérence Mp : TENSION — voir notes.")
        for note in mt.get("notes", []):
            lines.append(f"  · {note}")
        if mt.get("k_from_beaming_ms") is not None:
            lines.append(f"K dérivé du beaming ≈ {_fmt(mt['k_from_beaming_ms'], 1)} m/s")
        lines += [
            "",
            f"χ²_red = {_fmt(res.chi2_red, 3)}   (n={res.n_points})",
            "",
            "=== Messages ===",
        ]
        lines.extend(res.messages or ["(aucun)"])
        self.out_text.setPlainText("\n".join(lines))

    def _plot_results(self, res: BeerFitResult) -> None:
        self.plot_phase.clear()
        self.plot_comp.clear()
        self.plot_comp.addLegend(offset=(10, 10))

        if res.phase is not None and res.flux_oot is not None:
            # bin léger pour lisibilité
            phi = np.asarray(res.phase)
            flx = np.asarray(res.flux_oot)
            order = np.argsort(phi)
            self.plot_phase.plot(
                phi[order],
                flx[order],
                pen=None,
                symbol="o",
                symbolSize=3,
                symbolBrush=pg.mkBrush(*SERIES_MUTED_RGB),
                symbolPen=None,
            )
        if res.model_phase is not None and res.model_flux is not None:
            self.plot_phase.plot(
                res.model_phase,
                res.model_flux,
                pen=pg.mkPen(ACCENT_RGB, width=2),
                name="BEER",
            )

        comps = res.components or {}
        colors = {
            "beaming": ACCENT_RGB,
            "ellipsoidal": SERIES_SECONDARY_RGB,
            "reflection": (180, 120, 160),
        }
        labels = {
            "beaming": "Beaming A_b",
            "ellipsoidal": "Ellipsoïdal A_e",
            "reflection": "Réflexion A_r",
        }
        if res.model_phase is not None:
            for key, arr in comps.items():
                self.plot_comp.plot(
                    res.model_phase,
                    arr,
                    pen=pg.mkPen(colors.get(key, ACCENT_RGB), width=2),
                    name=labels.get(key, key),
                )
