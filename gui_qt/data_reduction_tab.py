# -*- coding: utf-8 -*-
"""Réduction de données — CCDProc Qt + qualité + coef. transformation.

Parité avec ``gui.data_reduction_tab.CCDProcGUI`` :
calibration, astrométrie, alignement, empilement, visualisation FITS
(overlays VizieR/IMCCE), redimensionnement, analyse qualité, coefficients
Gaia/APASS. SPDE / TargetSelector = modules Qt séparés.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.image_processor import ImageProcessor, PipelineControl
from core.transformation_coefficients import (
    REFERENCE_BAND_CHOICES,
    append_coefficient_record,
    append_median_2sigma_aggregate_row_to_pair_csv,
    compute_instrumental_and_catalog,
    fit_transformation,
    query_ebv_irsa_for_fits_center,
    read_obs_filter_from_header,
    transformation_storage_dir,
)
from gui_qt.helpers.filedialog import (
    get_existing_directory,
    get_open_file_name,
    get_open_file_names,
    get_save_file_name,
)
from gui_qt.helpers.fits_image_viewer import FitsImageViewerDialog
from gui_qt.helpers.plot_widget import PlotWidget
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

try:
    from astropy.io import fits
except ImportError:  # pragma: no cover
    fits = None  # type: ignore[assignment]

try:
    from core.photometry_pipeline import estimate_fwhm_marginal
except ImportError:  # pragma: no cover
    estimate_fwhm_marginal = None  # type: ignore[assignment]

try:
    from scipy.ndimage import maximum_filter
except ImportError:  # pragma: no cover
    maximum_filter = None  # type: ignore[assignment]


class _UiBridge(QObject):
    """Pont thread-safe journal / progression (signaux Qt)."""

    log = Signal(str, str)  # message, level
    progress = Signal(float)


class DataReductionTab(QWidget):
    """Onglet Réduction de Données (CCDProc) sous PySide6."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self.processor: ImageProcessor | None = None
        self.files: list[str] = []
        self.bias_files: list[str] = []
        self.dark_files: list[str] = []
        self.flat_files: list[str] = []
        self.output_dir: Path | None = None
        self.viewer_directory: Path | None = None
        self.resize_directory: Path | None = None
        self.viewer_current_fits_path: Path | None = None
        self.pipeline_control = PipelineControl()
        self.progress_prefix = "Progression :"
        self._progress_floor = 0.0
        self._progress_monotone = False
        self._busy = False
        self._worker_pair: tuple[Any, Any] | None = None
        self._viewer_dialog: FitsImageViewerDialog | None = None
        self.quality_rows: list[dict[str, Any]] = []
        self._quality_sort_desc: dict[str, bool] = {}
        self._trans_mag_inst = None
        self._trans_mag_cat = None
        self._trans_mag_der = None
        self._trans_slope = None
        self._trans_intercept = None
        self._trans_rms = None
        self._trans_n_fit = None

        localappdata = os.environ.get("LOCALAPPDATA")
        if not localappdata:
            localappdata = os.path.join(
                os.environ.get("USERPROFILE", ""),
                "Local Settings",
                "Application Data",
            )
        self.bash_path = os.path.join(localappdata, "cygwin_ansvr", "bin", "bash.exe")

        self._bridge = _UiBridge(self)
        self._bridge.log.connect(self._append_log)
        self._bridge.progress.connect(self._apply_progress)

        self._build_ui()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "3-réduction-de-données", self)

        note = QLabel(
            "CCDProc : calibration, astrométrie, alignement, empilement, "
            "qualité images, coefficients Gaia/APASS, viewer FITS (overlays). "
            "SPDE = sous-onglet dédié ; TargetSelector = dialog Visualisation."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        root.addWidget(note)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, stretch=1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_host = QWidget()
        left = QVBoxLayout(left_host)
        left.setContentsMargins(4, 4, 4, 4)
        left.setSpacing(6)
        left_scroll.setWidget(left_host)
        splitter.addWidget(left_scroll)

        # --- 1. Fichiers & Calibration ---
        calib = QGroupBox("1. Fichiers & Calibration")
        calib_l = QVBoxLayout(calib)
        for text, slot in (
            ("Définir répertoire", self.set_output_directory),
            ("Charger Lights", self.load_files),
            ("Charger Bias", self.load_bias),
            ("Charger Darks", self.load_darks),
            ("Charger Flats", self.load_flats),
        ):
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            calib_l.addWidget(btn)
        self.scale_darks_cb = QCheckBox(
            "Scaler les darks au temps d'exposition des lights (si différent)"
        )
        calib_l.addWidget(self.scale_darks_cb)
        run_cal = QPushButton("Lancer Calibration")
        run_cal.clicked.connect(self.run_calibration)
        calib_l.addWidget(run_cal)
        self.calib_counts = QLabel("Lights: 0 · Bias: 0 · Darks: 0 · Flats: 0")
        self.calib_counts.setStyleSheet(muted_label_qss())
        calib_l.addWidget(self.calib_counts)
        left.addWidget(calib)

        # --- 2. Astrométrie ---
        astro = QGroupBox("2. Astrométrie (Plate Solving)")
        astro_l = QVBoxLayout(astro)
        self._add_pipeline_row(astro_l, "Via Astrometry.net (NOVA)", self.run_astrometry_nova)
        self._add_pipeline_row(astro_l, "Astrométrie locale (WSL)", self.run_astrometry_local)
        left.addWidget(astro)

        # --- 3. Post-traitement ---
        post = QGroupBox("3. Post-Traitement")
        post_l = QVBoxLayout(post)
        self._add_pipeline_row(post_l, "Aligner images (WCS)", self.start_alignment)
        self._add_pipeline_row(post_l, "Empiler images (Stack)", self.start_stacking)
        quality = QGroupBox("Qualité des images (science ou calibrées)")
        quality_l = QVBoxLayout(quality)
        btn_q = QPushButton("Analyser la qualité des images")
        btn_q.clicked.connect(self.analyze_image_quality)
        quality_l.addWidget(btn_q)
        self.quality_table = QTableWidget(0, 6)
        self.quality_table.setHorizontalHeaderLabels(
            ["Nom", "FWHM [px]", "Ellipticité", "Fond médian", "SNR pic", "Stars"]
        )
        self.quality_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.quality_table.setMaximumHeight(140)
        self.quality_table.horizontalHeader().sectionClicked.connect(
            self._on_quality_header_clicked
        )
        quality_l.addWidget(self.quality_table)
        post_l.addWidget(quality)
        left.addWidget(post)

        # --- 4. Visualisation ---
        viz = QGroupBox("4. Visualisation")
        viz_l = QVBoxLayout(viz)
        btn_vd = QPushButton("Définir répertoire images")
        btn_vd.clicked.connect(self._set_viewer_directory)
        viz_l.addWidget(btn_vd)
        btn_vo = QPushButton("Ouvrir visualisation")
        btn_vo.clicked.connect(self._open_image_viewer)
        viz_l.addWidget(btn_vo)
        btn_ts = QPushButton("Ouvrir TargetSelector (T1 / comps)")
        btn_ts.clicked.connect(self._open_target_selector)
        viz_l.addWidget(btn_ts)
        self.viewer_dir_label = QLabel("Répertoire : (non défini)")
        self.viewer_dir_label.setWordWrap(True)
        self.viewer_dir_label.setStyleSheet(muted_label_qss())
        viz_l.addWidget(self.viewer_dir_label)
        left.addWidget(viz)

        # --- 5. Édition ---
        edit = QGroupBox("5. Édition des images")
        edit_l = QVBoxLayout(edit)
        btn_rd = QPushButton("Définir dossier à redimensionner")
        btn_rd.clicked.connect(self._set_resize_directory)
        edit_l.addWidget(btn_rd)
        size_form = QFormLayout()
        self.resize_width_edit = QLineEdit("1024")
        self.resize_height_edit = QLineEdit("1024")
        size_form.addRow("Largeur (px)", self.resize_width_edit)
        size_form.addRow("Hauteur (px)", self.resize_height_edit)
        edit_l.addLayout(size_form)
        btn_rz = QPushButton("Redimensionner en batch (centré)")
        btn_rz.clicked.connect(self._start_resize_batch)
        edit_l.addWidget(btn_rz)
        left.addWidget(edit)

        left.addStretch(1)

        # --- Droite : coef. transformation + journal ---
        right = QWidget()
        right_l = QVBoxLayout(right)
        right_l.setContentsMargins(4, 4, 4, 4)
        self._build_transformation_panel(right_l)

        right_l.addWidget(QLabel("Journal des événements"))
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        right_l.addWidget(self.log_text, stretch=1)

        self.progress_label = QLabel("Progression : 0%")
        right_l.addWidget(self.progress_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        right_l.addWidget(self.progress_bar)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([340, 760])

    def _add_pipeline_row(self, layout: QVBoxLayout, text: str, slot) -> None:
        row = QHBoxLayout()
        action = QPushButton(text)
        action.clicked.connect(slot)
        row.addWidget(action, stretch=1)
        for label, handler in (
            ("Pause", self.pipeline_pause),
            ("Reprise", self.pipeline_resume),
            ("Stop", self.pipeline_stop),
        ):
            b = QPushButton(label)
            b.setFixedWidth(72)
            b.clicked.connect(handler)
            row.addWidget(b)
        layout.addLayout(row)

    # ------------------------------------------------------------------
    # Pipeline control
    # ------------------------------------------------------------------
    def _reset_pipeline_for_new_task(self) -> None:
        self.pipeline_control.reset()
        self._progress_floor = 0.0
        self._progress_monotone = False

    def pipeline_pause(self) -> None:
        self.pipeline_control.pause()
        self.log_message("Pipeline en pause (reprise possible).")

    def pipeline_resume(self) -> None:
        self.pipeline_control.resume()
        self.log_message("Pipeline repris.")

    def pipeline_stop(self) -> None:
        self.pipeline_control.stop()
        self.log_message(
            "Arrêt demandé : fin de l'étape en cours, puis arrêt entre fichiers."
        )

    # ------------------------------------------------------------------
    # Journal / progression
    # ------------------------------------------------------------------
    def log_message(self, message: str, level: str = "info") -> None:
        self._bridge.log.emit(message, level)

    def _append_log(self, message: str, level: str) -> None:
        self.log_text.appendPlainText(message)
        if level == "warning":
            logger.warning(message)
        elif level == "error":
            logger.error(message)
        else:
            logger.info(message)

    def update_progress(self, percent: float | int) -> None:
        self._bridge.progress.emit(float(percent))

    def _apply_progress(self, percent: float) -> None:
        try:
            p = max(0.0, min(100.0, float(percent)))
        except Exception:
            p = 0.0
        if self._progress_monotone:
            p = max(self._progress_floor, p)
            self._progress_floor = p
        self.progress_bar.setValue(int(round(p)))
        self.progress_label.setText(f"{self.progress_prefix} {p:.0f}%")

    def _refresh_counts(self) -> None:
        self.calib_counts.setText(
            f"Lights: {len(self.files)} · Bias: {len(self.bias_files)} · "
            f"Darks: {len(self.dark_files)} · Flats: {len(self.flat_files)}"
        )

    def _showerror(self, title: str, message: str) -> None:
        QMessageBox.critical(self, title, message)

    def _showwarning(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    def _showinfo(self, title: str, message: str) -> None:
        QMessageBox.information(self, title, message)

    # ------------------------------------------------------------------
    # Workers
    # ------------------------------------------------------------------
    def _run_task(self, fn, *args, on_finished=None, **kwargs) -> None:
        if self._busy:
            self._showwarning("Occupé", "Une tâche est déjà en cours.")
            return
        self._busy = True

        def _done(result: Any) -> None:
            self._busy = False
            self._worker_pair = None
            if on_finished is not None:
                on_finished(result)

        def _err(msg: str) -> None:
            self._busy = False
            self._worker_pair = None
            self.log_message(f"Erreur : {msg}", "error")
            self.update_progress(0)

        self._worker_pair = run_in_thread(
            fn,
            *args,
            on_finished=_done,
            on_error=_err,
            parent=self,
            **kwargs,
        )

    # ------------------------------------------------------------------
    # Fichiers
    # ------------------------------------------------------------------
    def _pick_fits(self, caption: str) -> list[str]:
        return get_open_file_names(
            self,
            caption=caption,
            filter="FITS (*.fits *.fit *.fts);;Tous (*.*)",
        )

    def load_files(self) -> None:
        files = self._pick_fits("Charger Lights")
        if files:
            self.files = list(files)
            self.log_message(f"{len(self.files)} fichiers d'images chargés.")
            self._refresh_counts()

    def load_bias(self) -> None:
        files = self._pick_fits("Charger Bias")
        if files:
            self.bias_files = list(files)
            self.log_message(f"{len(self.bias_files)} fichiers Bias chargés.")
            self._refresh_counts()

    def load_darks(self) -> None:
        files = self._pick_fits("Charger Darks")
        if files:
            self.dark_files = list(files)
            self.log_message(f"{len(self.dark_files)} fichiers Dark chargés.")
            self._refresh_counts()

    def load_flats(self) -> None:
        files = self._pick_fits("Charger Flats")
        if files:
            self.flat_files = list(files)
            self.log_message(f"{len(self.flat_files)} fichiers Flat chargés.")
            self._refresh_counts()

    def set_output_directory(self) -> None:
        directory = get_existing_directory(self, "Sélectionner le répertoire de travail")
        if directory:
            self.output_dir = Path(directory)
            self.processor = ImageProcessor(base_dir=self.output_dir)
            self.log_message(f"Répertoire de travail défini : {self.output_dir}")

    # ------------------------------------------------------------------
    # Calibration
    # ------------------------------------------------------------------
    def run_calibration(self) -> None:
        if not self.files or not self.output_dir or self.processor is None:
            self._showerror(
                "Erreur",
                "Aucune image ou répertoire de travail non spécifié.",
            )
            return
        self.progress_prefix = "Calibration :"
        self.update_progress(0)
        scale_darks = bool(self.scale_darks_cb.isChecked())
        processor = self.processor
        files = list(self.files)
        bias = list(self.bias_files)
        darks = list(self.dark_files)
        flats = list(self.flat_files)

        def task():
            self.log_message("Début de la calibration...")
            filter_warn = processor.process_calibration(
                files,
                bias,
                darks,
                flats,
                progress_callback=self.update_progress,
                scale_darks=scale_darks,
            )
            return filter_warn

        def done(filter_warn):
            self.update_progress(100)
            if filter_warn:
                self.log_message(str(filter_warn), "warning")
            self.log_message("Calibration terminée. Lancez l'astrométrie maintenant.")

        self._run_task(task, on_finished=done)

    # ------------------------------------------------------------------
    # Astrométrie
    # ------------------------------------------------------------------
    def _ensure_calibrated(self) -> bool:
        if self.processor is None:
            self._showerror(
                "Erreur",
                "Aucun répertoire de travail défini.\n"
                "Veuillez d'abord choisir le répertoire et lancer la calibration.",
            )
            return False
        calibrated_dir = self.processor.calibrated_dir
        if not list(calibrated_dir.glob("*.fits")):
            self._showerror(
                "Erreur",
                f"Aucune image calibrée trouvée dans le dossier :\n{calibrated_dir}",
            )
            return False
        return True

    def run_astrometry_local(self) -> None:
        if not self._ensure_calibrated():
            return
        self.progress_prefix = "Astrométrie locale :"
        self._reset_pipeline_for_new_task()
        self._progress_monotone = True
        self.update_progress(0)
        self._run_task(self._astrometry_task, "LOCAL", on_finished=self._astrometry_done)

    def run_astrometry_nova(self) -> None:
        if not self._ensure_calibrated():
            return
        self.progress_prefix = "Astrométrie NOVA :"
        self._reset_pipeline_for_new_task()
        self._progress_monotone = True
        self.update_progress(0)
        self._run_task(self._astrometry_task, "NOVA", on_finished=self._astrometry_done)

    def _astrometry_task(self, method: str = "LOCAL") -> bool:
        self.log_message(f"Démarrage de l'astrométrie méthode {method}...")
        if self.processor is None:
            self.log_message("ImageProcessor non initialisé.", "error")
            return False
        calibrated_dir = self.processor.calibrated_dir
        if not list(calibrated_dir.glob("*.fits")):
            self.log_message(
                f"Aucun fichier calibré trouvé dans le dossier {calibrated_dir}.",
                "warning",
            )
            return False
        method = method.upper()
        success = False
        try:
            if method == "LOCAL":
                self.processor.bash_path = self.bash_path
                self.processor.process_astrometry(
                    method="LOCAL",
                    progress_callback=self.update_progress,
                    pipeline_control=self.pipeline_control,
                )
            elif method == "NOVA":
                self.processor.process_astrometry(
                    method="NOVA",
                    progress_callback=self.update_progress,
                    pipeline_control=self.pipeline_control,
                )
            else:
                self.log_message(f"Méthode inconnue : {method}", "error")
                return False
            if self.pipeline_control.should_stop():
                self.log_message(
                    f"Astrométrie {method} interrompue (Stop).", "warning"
                )
            else:
                self.log_message(f"Astrométrie {method} terminée.")
                success = True
        except Exception as exc:
            self.log_message(f"Erreur durant l'astrométrie {method} : {exc}", "error")
            self.update_progress(0)
            return False
        finally:
            self._progress_monotone = False
            self._progress_floor = 0.0
        return success

    def _astrometry_done(self, success: bool) -> None:
        if success:
            self.log_message("Astrométrie terminée.")
            self.update_progress(100)

    # ------------------------------------------------------------------
    # Alignement / empilement
    # ------------------------------------------------------------------
    def start_alignment(self) -> None:
        if self.processor is None:
            self._showwarning("Attention", "Définissez d'abord le répertoire de travail.")
            return
        self.progress_prefix = "Alignement :"
        self._reset_pipeline_for_new_task()
        self._run_task(self._run_alignment, on_finished=lambda _r: None)

    def _run_alignment(self) -> None:
        assert self.processor is not None
        input_dir = self.processor.science_dir
        output_dir = self.processor.aligned_dir
        if not list(input_dir.glob("*.fits")):
            self.log_message(f"Aucune image dans {input_dir.name}", "warning")
            return
        try:
            self.processor.process_alignment_wcs(
                input_dir=input_dir,
                output_dir=output_dir,
                progress_callback=self.update_progress,
                pipeline_control=self.pipeline_control,
            )
            if self.pipeline_control.should_stop():
                self.log_message("Alignement interrompu (Stop).", "warning")
            else:
                self.log_message(f"Images alignées dans : {output_dir}")
        except Exception as exc:
            self.log_message(f"Erreur alignement : {exc}", "error")
        finally:
            self.update_progress(0)

    def start_stacking(self) -> None:
        if self.processor is None:
            self._showwarning("Attention", "Définissez d'abord le répertoire de travail.")
            return
        initial_dir = self.processor.aligned_dir
        if not initial_dir.exists():
            initial_dir = self.processor.science_dir
        files = get_open_file_names(
            self,
            caption="Sélectionnez les images à empiler",
            directory=str(initial_dir),
            filter="FITS (*.fits *.fit *.fts);;Tous (*.*)",
        )
        if not files:
            return
        save_path = get_save_file_name(
            self,
            caption="Enregistrer le Master sous...",
            directory=str(Path(self.processor.science_dir) / "Master_Stacked.fits"),
            filter="FITS (*.fits)",
        )
        if not save_path:
            return
        self.progress_prefix = "Empilement :"
        self._reset_pipeline_for_new_task()
        paths = [Path(f) for f in files]
        out = Path(save_path)

        def task():
            assert self.processor is not None
            self.processor.process_stacking(
                input_files=paths,
                output_path=out,
                progress_callback=self.update_progress,
                pipeline_control=self.pipeline_control,
            )
            return out

        def done(result):
            if result is not None:
                self.log_message(f"Master créé : {Path(result).name}")
                self._showinfo("Succès", "Empilement terminé.")
            self.update_progress(0)

        self._run_task(task, on_finished=done)

    # ------------------------------------------------------------------
    # Visualisation
    # ------------------------------------------------------------------
    def _set_viewer_directory(self) -> None:
        directory = get_existing_directory(self, "Répertoire des images à visualiser")
        if directory:
            self.viewer_directory = Path(directory)
            self.viewer_dir_label.setText(f"Répertoire : {self.viewer_directory}")
            self.log_message(f"Répertoire visualisation : {self.viewer_directory}")

    def _open_image_viewer(self) -> None:
        directory = self.viewer_directory
        if directory is None or not Path(directory).exists():
            picked = get_existing_directory(self, "Choisir le répertoire des images")
            if not picked:
                return
            directory = Path(picked)
            self.viewer_directory = directory
            self.viewer_dir_label.setText(f"Répertoire : {directory}")

        def _on_path(path: Path) -> None:
            self.viewer_current_fits_path = path

        self._viewer_dialog = FitsImageViewerDialog(
            directory, parent=self, on_current_path=_on_path
        )
        self._viewer_dialog.show()

    # ------------------------------------------------------------------
    # Redimensionnement
    # ------------------------------------------------------------------
    def _set_resize_directory(self) -> None:
        directory = get_existing_directory(
            self, "Répertoire des images à redimensionner"
        )
        if directory:
            self.resize_directory = Path(directory)
            self.log_message(f"Répertoire redimensionnement : {self.resize_directory}")

    def _start_resize_batch(self) -> None:
        try:
            target_width = int(self.resize_width_edit.text().strip())
            target_height = int(self.resize_height_edit.text().strip())
            if target_width <= 0 or target_height <= 0:
                raise ValueError
        except Exception:
            self._showerror(
                "Redimensionnement",
                "Largeur et hauteur doivent être des entiers strictement positifs.",
            )
            return
        self._run_task(
            self._run_resize_batch,
            target_width,
            target_height,
            on_finished=lambda _r: None,
        )

    def _run_resize_batch(self, target_width: int, target_height: int) -> None:
        from astropy.io import fits
        import numpy as np

        if self.resize_directory is None or not self.resize_directory.exists():
            self.log_message(
                "Veuillez d'abord définir un dossier source.", "warning"
            )
            return

        fits_files = sorted(
            [
                *self.resize_directory.glob("*.fits"),
                *self.resize_directory.glob("*.fit"),
                *self.resize_directory.glob("*.fts"),
            ]
        )
        if not fits_files:
            self.log_message(
                f"Aucun fichier FITS trouvé dans : {self.resize_directory}",
                "warning",
            )
            return

        output_dir = self.resize_directory / "resized"
        output_dir.mkdir(parents=True, exist_ok=True)
        self.progress_prefix = "Redimensionnement :"
        self.update_progress(0)
        self.log_message(
            f"Redimensionnement batch de {len(fits_files)} images vers "
            f"{target_width}x{target_height} px (sortie: {output_dir})"
        )

        done = 0
        skipped = 0
        total = len(fits_files)
        for idx, src_path in enumerate(fits_files, start=1):
            try:
                with fits.open(src_path) as hdul:
                    data = hdul[0].data
                    header = hdul[0].header.copy()
                if data is None:
                    raise ValueError("données absentes")
                data = np.asarray(data)
                if data.ndim != 2:
                    raise ValueError(f"dimension non supportée ({data.ndim}D)")
                ny, nx = data.shape
                if target_width > nx or target_height > ny:
                    raise ValueError(
                        f"taille demandée {target_width}x{target_height} "
                        f"supérieure à {nx}x{ny}"
                    )
                cx, cy = nx // 2, ny // 2
                x0 = cx - (target_width // 2)
                y0 = cy - (target_height // 2)
                cropped = data[y0 : y0 + target_height, x0 : x0 + target_width]
                if cropped.shape != (target_height, target_width):
                    raise ValueError("échec du découpage centré")
                header["NAXIS1"] = target_width
                header["NAXIS2"] = target_height
                fits.PrimaryHDU(data=cropped, header=header).writeto(
                    output_dir / src_path.name, overwrite=True
                )
                done += 1
            except Exception as exc:
                skipped += 1
                self.log_message(f"Ignorée {src_path.name} : {exc}", "warning")
            self.update_progress(100.0 * idx / total)

        self.log_message(
            f"Redimensionnement terminé : {done} image(s) écrite(s), "
            f"{skipped} ignorée(s), dossier : {output_dir}"
        )
        self.update_progress(0)

    # ------------------------------------------------------------------
    # TargetSelector
    # ------------------------------------------------------------------
    def _open_target_selector(self) -> None:
        path = self.viewer_current_fits_path
        if path is None or not Path(path).is_file():
            picked = get_open_file_name(
                self,
                "Image FITS pour TargetSelector",
                filter="FITS (*.fits *.fit *.fts);;Tous (*.*)",
            )
            if not picked:
                return
            path = Path(picked)
            self.viewer_current_fits_path = path
        from gui_qt.target_selector import launch_target_selection

        def _done(fits_path, target_data, comps):
            n = len(comps) if comps else 0
            self.log_message(
                f"TargetSelector validé : {Path(fits_path).name} — "
                f"T1 + {n} comparateur(s)."
            )

        self._target_selector_dlg = launch_target_selection(
            path, on_selection_done=_done, parent=self
        )

    # ------------------------------------------------------------------
    # Qualité des images
    # ------------------------------------------------------------------
    def _image_quality_source_dir(self) -> Path | None:
        if self.processor is None:
            return self.viewer_directory
        aligned = getattr(self.processor, "aligned_dir", None)
        science = getattr(self.processor, "science_dir", None)
        if aligned is not None and aligned.exists() and list(aligned.glob("*.fits")):
            return aligned
        if science is not None and science.exists() and list(science.glob("*.fits")):
            return science
        return self.viewer_directory

    def analyze_image_quality(self) -> None:
        directory = self._image_quality_source_dir()
        if directory is None or not Path(directory).exists():
            self._showwarning(
                "Qualité images",
                "Aucun répertoire d'images trouvé (science/aligned ou visualisation).",
            )
            return
        files = sorted(Path(directory).glob("*.fits"))
        if not files:
            self._showwarning(
                "Qualité images", f"Aucune image FITS trouvée dans : {directory}"
            )
            return
        self.log_message(
            f"Analyse qualité sur {len(files)} images dans {directory}"
        )
        self.quality_rows = []
        self.quality_table.setRowCount(0)
        self.progress_prefix = "Qualité :"
        self.update_progress(0)

        def task():
            rows: list[dict[str, Any]] = []
            total = len(files)
            for idx, fpath in enumerate(files, start=1):
                row = self._compute_image_quality_metrics(fpath)
                if row is not None:
                    rows.append(row)
                self.update_progress(100.0 * idx / total)
            return rows

        def done(rows):
            self.quality_rows = rows or []
            for row in self.quality_rows:
                self._insert_quality_row(row)
            self.log_message("Analyse de qualité terminée.")
            self.update_progress(0)

        self._run_task(task, on_finished=done)

    def _estimate_ellipticity(
        self, data: np.ndarray, x: int, y: int, box_size: int = 25
    ) -> float:
        half = box_size // 2
        ny, nx = data.shape
        if y - half < 0 or y + half + 1 > ny or x - half < 0 or x + half + 1 > nx:
            return float("nan")
        sub = data[y - half : y + half + 1, x - half : x + half + 1].astype(float)
        if sub.size == 0 or not np.isfinite(sub).any():
            return float("nan")
        sub = sub - np.nanmin(sub)
        mask = np.isfinite(sub) & (sub > 0)
        if not mask.any():
            return float("nan")
        yy, xx = np.indices(sub.shape)
        w = sub[mask]
        xw, yw = xx[mask], yy[mask]
        w_sum = float(np.sum(w))
        if w_sum <= 0:
            return float("nan")
        x_mean = float(np.sum(xw * w) / w_sum)
        y_mean = float(np.sum(yw * w) / w_sum)
        dx, dy = xw - x_mean, yw - y_mean
        cov = np.array(
            [
                [float(np.sum(w * dx * dx) / w_sum), float(np.sum(w * dx * dy) / w_sum)],
                [float(np.sum(w * dx * dy) / w_sum), float(np.sum(w * dy * dy) / w_sum)],
            ]
        )
        try:
            vals, _ = np.linalg.eigh(cov)
        except np.linalg.LinAlgError:
            return float("nan")
        vals = np.sort(vals)[::-1]
        if vals[0] <= 0 or vals[1] < 0:
            return float("nan")
        a = np.sqrt(vals[0])
        b = np.sqrt(max(vals[1], 0.0))
        if a <= 0:
            return float("nan")
        if b > a:
            a, b = b, a
        return float(1.0 - (b / a))

    def _compute_image_quality_metrics(self, path: Path) -> dict[str, Any] | None:
        if fits is None:
            return None
        try:
            with fits.open(path) as hdul:
                data = hdul[0].data
        except Exception as exc:
            logger.warning("Lecture FITS impossible pour %s: %s", path, exc)
            return None
        if data is None:
            return None
        data = np.asarray(data, dtype=float)
        if data.size == 0 or not np.isfinite(data).any():
            return None
        finite = np.isfinite(data)
        vals = data[finite]
        background = float(np.median(vals))
        noise = float(np.std(vals))
        peak = float(np.max(vals))
        snr_peak = float((peak - background) / noise) if noise > 0 else float("nan")
        try:
            ny, nx = data.shape
            flat_index = int(np.nanargmax(data))
            y = flat_index // nx
            x = flat_index % nx
            if estimate_fwhm_marginal is not None:
                fwhm_val, _, _ = estimate_fwhm_marginal(data, x, y, box_size=25)
                fwhm = float(fwhm_val) if fwhm_val is not None else float("nan")
            else:
                fwhm = float("nan")
            ellipticity = self._estimate_ellipticity(data, x, y, box_size=25)
        except Exception:
            fwhm = float("nan")
            ellipticity = float("nan")
        try:
            if maximum_filter is None:
                stars = 0
            else:
                thresh = background + 3.0 * noise
                sig = np.where(np.isfinite(data), data, background)
                data_max = maximum_filter(sig, size=5, mode="nearest")
                peaks = (sig == data_max) & (sig > thresh)
                stars = int(np.clip(peaks.sum(), 0, 9999))
        except Exception:
            stars = 0
        return {
            "name": path.name,
            "fwhm": fwhm,
            "ellipticity": ellipticity,
            "background": background,
            "snr": snr_peak,
            "stars": stars,
        }

    def _insert_quality_row(self, row: dict[str, Any]) -> None:
        def fmt(v):
            if isinstance(v, (int, np.integer)):
                return str(int(v))
            return "" if (isinstance(v, float) and np.isnan(v)) else f"{v:.2f}"

        r = self.quality_table.rowCount()
        self.quality_table.insertRow(r)
        values = (
            row["name"],
            fmt(row["fwhm"]),
            fmt(row["ellipticity"]),
            fmt(row["background"]),
            fmt(row["snr"]),
            fmt(row["stars"]),
        )
        for c, val in enumerate(values):
            self.quality_table.setItem(r, c, QTableWidgetItem(val))

    def _on_quality_header_clicked(self, section: int) -> None:
        cols = ["name", "fwhm", "ellipticity", "background", "snr", "stars"]
        if section < 0 or section >= len(cols):
            return
        col = cols[section]
        descending = not self._quality_sort_desc.get(col, False)
        self._quality_sort_desc[col] = descending
        if not self.quality_rows:
            return
        if col == "name":
            self.quality_rows.sort(key=lambda r: r["name"], reverse=descending)
        else:
            self.quality_rows.sort(
                key=lambda r: (np.isnan(r[col]), r[col]), reverse=descending
            )
        self.quality_table.setRowCount(0)
        for row in self.quality_rows:
            self._insert_quality_row(row)

    # ------------------------------------------------------------------
    # Coefficients de transformation
    # ------------------------------------------------------------------
    def _build_transformation_panel(self, parent_layout: QVBoxLayout) -> None:
        box = QGroupBox(
            "Coefficients de transformation (Gaia DR3 ; Johnson B,V,Rc via APASS DR9)"
        )
        lay = QVBoxLayout(box)

        r0 = QHBoxLayout()
        r0.addWidget(QLabel("Image FITS :"))
        self._trans_fits_edit = QLineEdit()
        r0.addWidget(self._trans_fits_edit, stretch=1)
        btn_b = QPushButton("Parcourir…")
        btn_b.clicked.connect(self._trans_browse_fits)
        r0.addWidget(btn_b)
        btn_v = QPushButton("Depuis visualisation")
        btn_v.clicked.connect(self._trans_use_viewer_fits)
        r0.addWidget(btn_v)
        lay.addLayout(r0)

        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Filtre observateur :"))
        self._trans_obs_filter_edit = QLineEdit()
        r1.addWidget(self._trans_obs_filter_edit)
        btn_h = QPushButton("Lire en-tête")
        btn_h.clicked.connect(self._trans_read_filter_from_header)
        r1.addWidget(btn_h)
        lay.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Bande de référence :"))
        self._trans_ref_combo = QComboBox()
        for lab, _bid in REFERENCE_BAND_CHOICES:
            self._trans_ref_combo.addItem(lab)
        r2.addWidget(self._trans_ref_combo, stretch=1)
        r2.addWidget(QLabel("E(B-V) :"))
        self._trans_ebv_edit = QLineEdit("0.0")
        self._trans_ebv_edit.setFixedWidth(72)
        r2.addWidget(self._trans_ebv_edit)
        lay.addLayout(r2)

        r3 = QHBoxLayout()
        for text, slot in (
            ("Calcul des magnitudes", self._trans_run_calculate),
            ("Afficher la courbe", self._trans_show_fit_plot),
            ("Sauvegarder le coefficient", self._trans_save_coefficients),
            ("Coefficient médian", self._trans_append_median),
        ):
            b = QPushButton(text)
            b.clicked.connect(slot)
            r3.addWidget(b)
        lay.addLayout(r3)
        storage = QLabel(f"Dossier : {transformation_storage_dir()}")
        storage.setStyleSheet(muted_label_qss())
        storage.setWordWrap(True)
        lay.addWidget(storage)

        self._trans_table = QTableWidget(0, 4)
        self._trans_table.setHorizontalHeaderLabels(
            ["#", "m_inst", "m_cat", "m_cat (ext.)"]
        )
        self._trans_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self._trans_table.setMaximumHeight(150)
        lay.addWidget(self._trans_table)
        self._trans_fit_label = QLabel("Ajustement : —")
        lay.addWidget(self._trans_fit_label)
        parent_layout.addWidget(box)

    def _trans_ref_band_id(self) -> str:
        label = self._trans_ref_combo.currentText()
        for lab, bid in REFERENCE_BAND_CHOICES:
            if lab == label:
                return bid
        return REFERENCE_BAND_CHOICES[0][1]

    def _trans_browse_fits(self) -> None:
        p = get_open_file_name(
            self,
            "Image FITS pour transformation",
            filter="FITS (*.fits *.fit *.fts);;Tous (*.*)",
        )
        if p:
            self._trans_fits_edit.setText(p)

    def _trans_use_viewer_fits(self) -> None:
        p = self.viewer_current_fits_path
        if p is None or not Path(p).is_file():
            self._showwarning(
                "Visualisation",
                "Ouvrez la visualisation (section 4) et affichez une image.",
            )
            return
        self._trans_fits_edit.setText(str(p))

    def _trans_read_filter_from_header(self) -> None:
        path = self._trans_fits_edit.text().strip()
        if not path or not Path(path).is_file() or fits is None:
            self._showwarning("FITS", "Choisissez d'abord un fichier FITS valide.")
            return
        try:
            with fits.open(path, memmap=False) as hdul:
                h = hdul[0].header
            f = read_obs_filter_from_header(h)
            self._trans_obs_filter_edit.setText(f or "(non trouvé — saisie manuelle)")
            self.log_message(f"Filtre lu dans l'en-tête : {f or 'aucune clé standard'}")
        except Exception as exc:
            self._showerror("FITS", str(exc))

    def _trans_run_calculate(self) -> None:
        path = self._trans_fits_edit.text().strip()
        if not path or not Path(path).is_file():
            self._showwarning(
                "FITS", "Choisissez une image FITS (ou « Depuis visualisation »)."
            )
            return
        ebv_fallback_str = self._trans_ebv_edit.text().strip()
        ref_id = self._trans_ref_band_id()
        self.log_message(
            "Calcul magnitudes (E(B-V) IRSA au centre du champ si possible)…"
        )

        def task():
            ebv_irsa_error = None
            ebv = 0.0
            try:
                ebv_auto, prov = query_ebv_irsa_for_fits_center(Path(path))
                ebv = float(ebv_auto)
                self.log_message(f"E(B-V) IRSA = {ebv:.4f} — {prov}")
            except Exception as ex:
                ebv_irsa_error = str(ex)
                raw = (ebv_fallback_str or "").strip().replace(",", ".", 1)
                if not raw:
                    ebv = 0.0
                else:
                    try:
                        v = float(raw)
                        ebv = 0.0 if v < 0.0 else v
                    except ValueError:
                        ebv = 0.0
                cause = str(ex)
                if len(cause) > 220:
                    cause = cause[:217] + "..."
                self.log_message(
                    f"E(B-V) IRSA indisponible — retenu = {ebv:.4f}. Cause : {cause}",
                    "warning",
                )
            xs, ys, mi, mc, md, fl = compute_instrumental_and_catalog(
                Path(path), ref_id, ebv
            )
            a, b, rms, n = fit_transformation(mi, md)
            return {
                "path": path,
                "mi": mi,
                "mc": mc,
                "md": md,
                "a": a,
                "b": b,
                "rms": rms,
                "n": n,
                "ebv_err": ebv_irsa_error,
                "ebv": ebv,
            }

        def done(payload):
            if not payload:
                return
            self._trans_ebv_edit.setText(f"{float(payload['ebv']):.4f}")
            self._trans_apply_calculate_result(payload)

        self._run_task(task, on_finished=done)

    def _trans_apply_calculate_result(self, payload: dict[str, Any]) -> None:
        mi = payload["mi"]
        mc = payload["mc"]
        md = payload["md"]
        a, b, rms, n = payload["a"], payload["b"], payload["rms"], payload["n"]
        self._trans_mag_inst = mi
        self._trans_mag_cat = mc
        self._trans_mag_der = md
        self._trans_slope = a
        self._trans_intercept = b
        self._trans_rms = rms
        self._trans_n_fit = n
        self._trans_table.setRowCount(0)
        if payload.get("ebv_err"):
            msg = payload["ebv_err"]
            if len(msg) > 200:
                msg = msg[:200] + "…"
            self._trans_table.insertRow(0)
            for c, val in enumerate(
                [
                    "!",
                    "—",
                    "—",
                    f"E(B-V) IRSA échec. {msg} — effectif : {float(payload['ebv']):.4f}.",
                ]
            ):
                self._trans_table.setItem(0, c, QTableWidgetItem(val))
        lim = min(200, len(mi))
        for i in range(lim):
            r = self._trans_table.rowCount()
            self._trans_table.insertRow(r)
            for c, val in enumerate(
                (str(i + 1), f"{mi[i]:.4f}", f"{mc[i]:.4f}", f"{md[i]:.4f}")
            ):
                self._trans_table.setItem(r, c, QTableWidgetItem(val))
        if len(mi) > lim:
            r = self._trans_table.rowCount()
            self._trans_table.insertRow(r)
            self._trans_table.setItem(r, 0, QTableWidgetItem("…"))
            self._trans_table.setItem(r, 1, QTableWidgetItem(f"+{len(mi) - lim}"))
        self._trans_fit_label.setText(
            f"Ajustement (m_cat,der = a × m_inst + b) : "
            f"a = {a:.5f}, b = {b:.4f}, RMS = {rms:.4f}, N = {n}"
        )
        self.log_message(
            f"Transformation : {n} points, RMS={rms:.4f} "
            f"(image {Path(payload['path']).name})"
        )

    def _trans_show_fit_plot(self) -> None:
        if self._trans_mag_inst is None or self._trans_slope is None:
            self._showwarning("Courbe", "Lancez d'abord « Calcul des magnitudes ».")
            return
        mi = np.asarray(self._trans_mag_inst, dtype=float)
        md = np.asarray(self._trans_mag_der, dtype=float)
        a, b = float(self._trans_slope), float(self._trans_intercept)
        win = QDialog(self)
        win.setWindowTitle("Transformation photométrique")
        win.resize(640, 520)
        lay = QVBoxLayout(win)
        plot = PlotWidget(win, title=self._trans_ref_combo.currentText())
        plot.plot.plot(
            mi, md, pen=None, symbol="o", symbolSize=5, symbolBrush=(224, 160, 58)
        )
        x0, x1 = float(np.nanmin(mi)), float(np.nanmax(mi))
        xs = np.linspace(x0, x1, 50)
        plot.plot.plot(xs, a * xs + b, pen=(196, 92, 92))
        plot.plot.setLabel("bottom", "magnitude instrumentale")
        plot.plot.setLabel("left", "magnitude catalogue (extinction)")
        lay.addWidget(plot)
        btn = QPushButton("Fermer")
        btn.clicked.connect(win.accept)
        lay.addWidget(btn)
        win.exec()

    def _trans_save_coefficients(self) -> None:
        if self._trans_slope is None or self._trans_mag_inst is None:
            self._showwarning("Sauvegarde", "Lancez d'abord « Calcul des magnitudes ».")
            return
        obs = self._trans_obs_filter_edit.text().strip() or "UNKNOWN"
        ref_label = self._trans_ref_combo.currentText()
        ref_id = self._trans_ref_band_id()
        try:
            ebv = float(self._trans_ebv_edit.text().replace(",", "."))
        except ValueError:
            ebv = 0.0
        path = self._trans_fits_edit.text().strip() or ""
        try:
            out = append_coefficient_record(
                obs,
                ref_label,
                ref_id,
                self._trans_slope,
                self._trans_intercept,
                self._trans_rms,
                self._trans_n_fit,
                ebv,
                path,
            )
            self.log_message(f"Coefficient enregistré (append) : {out}")
            self._showinfo("Sauvegarde", f"Ligne ajoutée dans :\n{out}")
        except Exception as exc:
            self._showerror("Sauvegarde", str(exc))

    def _trans_append_median(self) -> None:
        obs = self._trans_obs_filter_edit.text().strip() or "UNKNOWN"
        ref_label = self._trans_ref_combo.currentText()
        ref_id = self._trans_ref_band_id()
        try:
            out = append_median_2sigma_aggregate_row_to_pair_csv(
                obs, ref_id, ref_band_label=ref_label
            )
            self.log_message(f"Coefficient médian écrit : {out}")
            self._showinfo(
                "CSV paire",
                f"Fichier mis à jour (coefficient médian 2σ) :\n{out}",
            )
        except FileNotFoundError as exc:
            self._showwarning("CSV paire", str(exc))
        except ValueError as exc:
            self._showwarning("Agrégation", str(exc))
        except Exception as exc:
            self._showerror("Agrégation", str(exc))
