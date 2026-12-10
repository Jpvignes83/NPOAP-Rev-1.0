# -*- coding: utf-8 -*-
"""Détection de sources SPDE / LCA — port Qt de gui.source_detection_tab."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import (
    get_existing_directory,
    get_open_file_name,
    get_save_file_name,
)
from gui_qt.helpers.plot_widget import PlotWidget
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

try:
    from core.spde_pipeline import SPDEPipeline

    SPDE_AVAILABLE = True
except ImportError as exc:  # pragma: no cover
    SPDEPipeline = None  # type: ignore[misc, assignment]
    SPDE_AVAILABLE = False
    logger.warning("SPDE non disponible : %s", exc)

try:
    from core.lca_analysis import LCAAnalysis

    LCA_AVAILABLE = True
except ImportError as exc:  # pragma: no cover
    LCAAnalysis = None  # type: ignore[misc, assignment]
    LCA_AVAILABLE = False
    logger.warning("LCA non disponible : %s", exc)


class _UiBridge(QObject):
    log = Signal(str)


class SourceDetectionTab(QWidget):
    """Onglet détection automatique de sources + courbes de lumière (SPDE / LCA)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pipeline = None
        self.results: dict[str, Any] | None = None
        self.light_curves: dict[str, Any] = {}
        self.lca_analysis = None
        self.classifications: dict[str, Any] | None = None
        self.star_coordinates: dict[str, Any] = {}
        self._busy = False
        self._worker_pair: tuple[Any, Any] | None = None

        self._bridge = _UiBridge(self)
        self._bridge.log.connect(self._append_log)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "3-réduction-de-données", self)

        note = QLabel(
            "Pipeline SPDE (Dai et al. 2023) + analyse LCA : détection, "
            "classification, courbes et rapport. Logique métier dans core."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        root.addWidget(note)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, stretch=1)

        left = QWidget()
        left_l = QVBoxLayout(left)
        left_l.setContentsMargins(4, 4, 4, 4)
        left_l.setSpacing(6)

        files = QGroupBox("1. Sélection des fichiers")
        files_l = QVBoxLayout(files)
        row = QHBoxLayout()
        self.fits_folder_edit = QLineEdit()
        row.addWidget(self.fits_folder_edit, stretch=1)
        btn = QPushButton("Parcourir")
        btn.clicked.connect(self._browse_fits_folder)
        row.addWidget(btn)
        files_l.addWidget(QLabel("Dossier des images FITS :"))
        files_l.addLayout(row)
        left_l.addWidget(files)

        calib = QGroupBox("2. Calibration (optionnel)")
        calib_l = QVBoxLayout(calib)
        self.apply_dark_cb = QCheckBox("Appliquer soustraction de dark")
        calib_l.addWidget(self.apply_dark_cb)
        dark_row = QHBoxLayout()
        self.dark_path_edit = QLineEdit()
        dark_row.addWidget(self.dark_path_edit, stretch=1)
        btn_d = QPushButton("…")
        btn_d.setFixedWidth(36)
        btn_d.clicked.connect(self._browse_dark)
        dark_row.addWidget(btn_d)
        calib_l.addWidget(QLabel("Fichier dark :"))
        calib_l.addLayout(dark_row)
        self.apply_flat_cb = QCheckBox("Appliquer correction de flat-field")
        calib_l.addWidget(self.apply_flat_cb)
        flat_row = QHBoxLayout()
        self.flat_path_edit = QLineEdit()
        flat_row.addWidget(self.flat_path_edit, stretch=1)
        btn_f = QPushButton("…")
        btn_f.setFixedWidth(36)
        btn_f.clicked.connect(self._browse_flat)
        flat_row.addWidget(btn_f)
        calib_l.addWidget(QLabel("Fichier flat :"))
        calib_l.addLayout(flat_row)
        left_l.addWidget(calib)

        params = QGroupBox("3. Paramètres SPDE")
        form = QFormLayout(params)
        hint = QLabel(
            "5 étapes : Classification, Pre-processing, Quality justification, "
            "Matching, Photométrie."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(muted_label_qss())
        form.addRow(hint)
        self.sigma_spin = QDoubleSpinBox()
        self.sigma_spin.setRange(1.0, 10.0)
        self.sigma_spin.setSingleStep(0.5)
        self.sigma_spin.setValue(3.0)
        self.sigma_spin.setToolTip(
            "σ clipping Background2D (DAOPHOT). Typique : 3.0."
        )
        form.addRow("Sigma (fond) :", self.sigma_spin)
        self.fwhm_spin = QDoubleSpinBox()
        self.fwhm_spin.setRange(1.0, 10.0)
        self.fwhm_spin.setSingleStep(0.5)
        self.fwhm_spin.setValue(3.0)
        self.fwhm_spin.setToolTip("FWHM (px) pour DAOStarFinder — voir seeing.")
        form.addRow("FWHM (pixels) :", self.fwhm_spin)
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(1.0, 50.0)
        self.threshold_spin.setSingleStep(1.0)
        self.threshold_spin.setValue(5.0)
        self.threshold_spin.setToolTip("Seuil = threshold × σ_bruit.")
        form.addRow("Seuil de détection :", self.threshold_spin)
        self.n_brightest_spin = QSpinBox()
        self.n_brightest_spin.setRange(10, 200)
        self.n_brightest_spin.setSingleStep(10)
        self.n_brightest_spin.setValue(50)
        self.n_brightest_spin.setToolTip("N étoiles brillantes pour le matching.")
        form.addRow("N étoiles brillantes :", self.n_brightest_spin)
        left_l.addWidget(params)

        lca = QGroupBox("4. Paramètres LCA")
        lca_form = QFormLayout(lca)
        lca_hint = QLabel(
            "Détection / classification des variables (périodiques, transitoires, particulières)."
        )
        lca_hint.setWordWrap(True)
        lca_hint.setStyleSheet(muted_label_qss())
        lca_form.addRow(lca_hint)
        self.st_spin = QDoubleSpinBox()
        self.st_spin.setRange(0.001, 0.1)
        self.st_spin.setDecimals(3)
        self.st_spin.setSingleStep(0.001)
        self.st_spin.setValue(0.01)
        self.st_spin.setToolTip("St = σ(flux)/μ(flux). St > seuil → variable.")
        lca_form.addRow("Seuil St :", self.st_spin)
        self.amp_spin = QDoubleSpinBox()
        self.amp_spin.setRange(0.001, 0.1)
        self.amp_spin.setDecimals(3)
        self.amp_spin.setSingleStep(0.001)
        self.amp_spin.setValue(0.005)
        self.amp_spin.setToolTip("Amplitude relative minimale.")
        lca_form.addRow("Amplitude minimale :", self.amp_spin)
        left_l.addWidget(lca)

        for text, slot in (
            ("Lancer pipeline SPDE", self.run_pipeline),
            ("Analyser courbes (LCA)", self.run_lca_analysis),
            ("Exporter résultats", self.export_results),
            ("Sauvegarder image référence", self.save_reference_image),
        ):
            b = QPushButton(text)
            b.clicked.connect(slot)
            left_l.addWidget(b)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        left_l.addWidget(self.progress)
        left_l.addStretch(1)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        left_scroll.setMinimumWidth(380)
        left_scroll.setWidget(left)
        splitter.addWidget(left_scroll)

        right = QTabWidget()
        log_page = QWidget()
        log_l = QVBoxLayout(log_page)
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        log_l.addWidget(self.log_text)
        right.addTab(log_page, "Logs")

        lc_page = QWidget()
        lc_l = QVBoxLayout(lc_page)
        lc_ctrl = QHBoxLayout()
        lc_ctrl.addWidget(QLabel("Étoile :"))
        self.star_combo = QComboBox()
        self.star_combo.currentTextChanged.connect(self.plot_light_curve)
        lc_ctrl.addWidget(self.star_combo, stretch=1)
        btn_all = QPushButton("Afficher toutes")
        btn_all.clicked.connect(self.plot_all_light_curves)
        lc_ctrl.addWidget(btn_all)
        lc_l.addLayout(lc_ctrl)
        self.lc_plot = PlotWidget(self)
        lc_l.addWidget(self.lc_plot, stretch=1)
        right.addTab(lc_page, "Courbes de lumière")

        vars_page = QWidget()
        vars_l = QVBoxLayout(vars_page)
        vf = QHBoxLayout()
        vf.addWidget(QLabel("Type :"))
        self.var_filter = QComboBox()
        self.var_filter.addItems(
            ["Toutes", "Périodiques", "Transitoires", "Particulières"]
        )
        self.var_filter.currentTextChanged.connect(self.update_variables_list)
        vf.addWidget(self.var_filter)
        vf.addStretch(1)
        vars_l.addLayout(vf)
        self.vars_list = QListWidget()
        self.vars_list.currentTextChanged.connect(self._on_variable_text)
        vars_l.addWidget(self.vars_list, stretch=1)
        right.addTab(vars_page, "Variables")

        report_page = QWidget()
        report_l = QVBoxLayout(report_page)
        self.report_text = QPlainTextEdit()
        self.report_text.setReadOnly(True)
        report_l.addWidget(self.report_text)
        right.addTab(report_page, "Rapport")

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([400, 700])

    # ------------------------------------------------------------------
    def _browse_fits_folder(self) -> None:
        folder = get_existing_directory(self, "Dossier des images FITS")
        if folder:
            self.fits_folder_edit.setText(folder)

    def _browse_dark(self) -> None:
        path = get_open_file_name(
            self, "Fichier dark", filter="FITS (*.fits *.fit *.fts);;Tous (*.*)"
        )
        if path:
            self.dark_path_edit.setText(path)

    def _browse_flat(self) -> None:
        path = get_open_file_name(
            self, "Fichier flat", filter="FITS (*.fits *.fit *.fts);;Tous (*.*)"
        )
        if path:
            self.flat_path_edit.setText(path)

    def log_message(self, message: str) -> None:
        self._bridge.log.emit(message)

    def _append_log(self, message: str) -> None:
        self.log_text.appendPlainText(message)
        logger.info(message)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.progress.setVisible(busy)

    def _run_task(self, fn, on_finished=None) -> None:
        if self._busy:
            QMessageBox.warning(self, "Occupé", "Une tâche est déjà en cours.")
            return
        self._set_busy(True)

        def _done(result: Any) -> None:
            self._set_busy(False)
            self._worker_pair = None
            if on_finished is not None:
                on_finished(result)

        def _err(msg: str) -> None:
            self._set_busy(False)
            self._worker_pair = None
            self.log_message(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", msg)

        self._worker_pair = run_in_thread(
            fn, on_finished=_done, on_error=_err, parent=self
        )

    # ------------------------------------------------------------------
    def run_pipeline(self) -> None:
        folder = self.fits_folder_edit.text().strip()
        if not folder:
            QMessageBox.critical(self, "Erreur", "Sélectionnez un dossier d'images FITS.")
            return
        fits_files = sorted(Path(folder).glob("*.fits"))
        if not fits_files:
            QMessageBox.critical(self, "Erreur", "Aucun fichier FITS dans le dossier.")
            return
        if not SPDE_AVAILABLE:
            QMessageBox.critical(self, "Erreur", "Module SPDE indisponible.")
            return

        sigma = float(self.sigma_spin.value())
        fwhm = float(self.fwhm_spin.value())
        threshold = float(self.threshold_spin.value())
        n_bright = int(self.n_brightest_spin.value())
        apply_dark = self.apply_dark_cb.isChecked()
        apply_flat = self.apply_flat_cb.isChecked()
        dark = self.dark_path_edit.text().strip()
        flat = self.flat_path_edit.text().strip()

        def task():
            self.log_message(f"Démarrage SPDE sur {len(fits_files)} fichiers…")
            pipeline = SPDEPipeline(
                sigma=sigma,
                fwhm=fwhm,
                threshold=threshold,
                n_max_brightest=n_bright,
            )
            dark_path = Path(dark) if apply_dark and dark else None
            flat_path = Path(flat) if apply_flat and flat else None
            results = pipeline.run_full_pipeline(
                fits_files,
                apply_dark=apply_dark,
                apply_flat=apply_flat,
                dark_path=dark_path,
                flat_path=flat_path,
            )
            return pipeline, results

        def done(payload):
            if not payload:
                return
            self.pipeline, self.results = payload
            self.light_curves = self.results.get("light_curves", {})
            n_stars = self.results.get("n_stars", len(self.light_curves))
            n_images = self.results.get("n_images", len(fits_files))
            self.log_message(f"Pipeline terminé : {n_stars} courbes extraites")
            ids = list(self.light_curves.keys())
            self.star_combo.blockSignals(True)
            self.star_combo.clear()
            self.star_combo.addItems(ids)
            self.star_combo.blockSignals(False)
            if ids:
                self.star_combo.setCurrentIndex(0)
                self.plot_light_curve()
            QMessageBox.information(
                self,
                "Succès",
                f"SPDE terminé.\n- {n_images} images\n- {n_stars} courbes",
            )

        self._run_task(task, on_finished=done)

    def plot_light_curve(self, *_args) -> None:
        star_id = self.star_combo.currentText()
        if not star_id or star_id not in self.light_curves:
            return
        lc = self.light_curves[star_id]
        self.lc_plot.set_data(lc["time"], lc["flux"])
        self.lc_plot.plot.setLabel("bottom", "Temps (JD)")
        self.lc_plot.plot.setLabel("left", "Flux (ADU)")
        self.lc_plot.plot.setTitle(f"Courbe de lumière : {star_id}")

    def plot_all_light_curves(self) -> None:
        if not self.light_curves:
            QMessageBox.warning(self, "Avertissement", "Aucune courbe disponible.")
            return
        self.lc_plot.clear()
        for star_id, lc in self.light_curves.items():
            flux = np.asarray(lc["flux"], dtype=float)
            time = np.asarray(lc["time"], dtype=float)
            std = float(np.std(flux))
            flux_n = (flux - np.mean(flux)) / std if std > 0 else flux
            self.lc_plot.plot.plot(time, flux_n, pen=None, symbol="o", symbolSize=3)
        self.lc_plot.plot.setLabel("bottom", "Temps (JD)")
        self.lc_plot.plot.setLabel("left", "Flux normalisé")
        self.lc_plot.plot.setTitle("Toutes les courbes de lumière")

    def run_lca_analysis(self) -> None:
        if not self.light_curves:
            QMessageBox.critical(self, "Erreur", "Exécutez d'abord le pipeline SPDE.")
            return
        if not LCA_AVAILABLE:
            QMessageBox.critical(self, "Erreur", "Module LCA indisponible.")
            return

        st_th = float(self.st_spin.value())
        min_amp = float(self.amp_spin.value())
        light_curves = dict(self.light_curves)
        results = self.results

        def task():
            self.log_message("Démarrage analyse LCA…")
            lca = LCAAnalysis(st_threshold=st_th, min_amplitude=min_amp)
            variables = lca.detect_variability(light_curves)
            self.log_message(f"{len(variables)} variables détectées")
            classifications = lca.classify_variables(light_curves, variables)
            star_coordinates: dict[str, Any] = {}
            if results and "reference_stars" in results:
                ref_stars = results["reference_stars"]
                for var in variables:
                    star_id = var["star_id"]
                    try:
                        star_idx = int(star_id.split("_")[1])
                        if star_idx < len(ref_stars):
                            star = ref_stars[star_idx]
                            if "ra" in star.colnames and "dec" in star.colnames:
                                star_coordinates[star_id] = {
                                    "ra": float(star["ra"]),
                                    "dec": float(star["dec"]),
                                }
                    except (ValueError, IndexError, AttributeError):
                        pass
            report = lca.generate_report(
                light_curves, classifications, star_coordinates=star_coordinates
            )
            return lca, classifications, report, star_coordinates

        def done(payload):
            if not payload:
                return
            lca, classifications, report, star_coordinates = payload
            self.lca_analysis = lca
            self.classifications = classifications
            self.star_coordinates = star_coordinates or {}
            self.report_text.setPlainText(report)
            self.update_variables_list()
            self.log_message("Analyse LCA terminée")
            QMessageBox.information(self, "Succès", "Analyse LCA terminée.")

        self._run_task(task, on_finished=done)

    def update_variables_list(self, *_args) -> None:
        self.vars_list.clear()
        if not self.classifications:
            return
        filt = self.var_filter.currentText()
        if filt == "Toutes":
            all_vars = (
                self.classifications.get("periodic", [])
                + self.classifications.get("transient", [])
                + self.classifications.get("peculiar", [])
            )
        elif filt == "Périodiques":
            all_vars = self.classifications.get("periodic", [])
        elif filt == "Transitoires":
            all_vars = self.classifications.get("transient", [])
        elif filt == "Particulières":
            all_vars = self.classifications.get("peculiar", [])
        else:
            all_vars = []
        for var in all_vars:
            star_id = var["star_id"]
            st = var["st"]
            amp = var["amplitude"]
            var_type = var.get("type", "unknown")
            period = var.get("period")
            if period:
                text = (
                    f"{star_id} | {var_type} | St={st:.4f} | Amp={amp:.4f} | P={period:.2f}j"
                )
            else:
                text = f"{star_id} | {var_type} | St={st:.4f} | Amp={amp:.4f}"
            self.vars_list.addItem(text)

    def _on_variable_text(self, text: str) -> None:
        if not text:
            return
        star_id = text.split(" | ")[0]
        if star_id in self.light_curves:
            idx = self.star_combo.findText(star_id)
            if idx >= 0:
                self.star_combo.setCurrentIndex(idx)

    def export_results(self) -> None:
        if not self.results:
            QMessageBox.critical(self, "Erreur", "Aucun résultat à exporter.")
            return
        path = get_save_file_name(
            self,
            "Exporter les résultats",
            filter="NumPy archive (*.npz);;Tous (*.*)",
        )
        if not path:
            return
        if not path.lower().endswith(".npz"):
            path = path + ".npz"
        try:
            np.savez_compressed(
                path, light_curves=self.light_curves, results=self.results
            )
            QMessageBox.information(self, "Succès", f"Exporté vers {path}")
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", f"Export : {exc}")

    def save_reference_image(self) -> None:
        if not self.pipeline or not self.results:
            QMessageBox.critical(self, "Erreur", "Exécutez d'abord le pipeline SPDE.")
            return
        path = get_save_file_name(
            self,
            "Image de référence annotée",
            filter="FITS (*.fits);;Tous (*.*)",
        )
        if not path:
            return
        if not path.lower().endswith((".fits", ".fit", ".fts")):
            path = path + ".fits"
        try:
            variable_star_ids: list[str] = []
            if self.classifications:
                for key in ("periodic", "transient", "peculiar"):
                    for var in self.classifications.get(key, []):
                        variable_star_ids.append(var["star_id"])
            ref_image_path = self.results.get("reference_image")
            if not ref_image_path:
                QMessageBox.critical(self, "Erreur", "Image de référence indisponible.")
                return
            self.pipeline.save_annotated_reference_image(
                Path(path),
                reference_image_path=Path(ref_image_path),
                variable_star_ids=variable_star_ids or None,
                mark_all_stars=True,
            )
            QMessageBox.information(
                self,
                "Succès",
                f"Image annotée sauvegardée :\n{path}",
            )
        except Exception as exc:
            logger.exception("Sauvegarde image référence")
            QMessageBox.critical(self, "Erreur", str(exc))
