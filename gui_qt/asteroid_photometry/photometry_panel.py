# -*- coding: utf-8 -*-
"""Espace de travail photométrie (phase 5a + 5b1/5b2 SET-UP / batch / ouvertures)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from gui_qt.asteroid_photometry.lc_io import (
    discover_default_lightcurve_path,
    write_light_curve_from_results_csv,
)
from gui_qt.asteroid_photometry.lc_panel import LightcurveModelingPanel
from gui_qt.asteroid_photometry.session import AsteroidSession
from gui_qt.helpers.filedialog import get_existing_directory, get_open_file_name
from gui_qt.helpers.fits_image_viewer import list_fits_files
from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

try:
    from gui_qt.target_selector import TargetSelectorDialog
except ImportError:  # pragma: no cover
    TargetSelectorDialog = None  # type: ignore[misc, assignment]

try:
    from core.photometry_pipeline_asteroids import process_photometry_series
except ImportError:  # pragma: no cover
    process_photometry_series = None  # type: ignore[assignment]

try:
    from core.alcdef_gaia_comparators import (
        build_alcdef_comparator_metadata_lines,
        resolve_comparator_gaia_dr3,
        serializable_dict_list,
    )
except ImportError:  # pragma: no cover
    build_alcdef_comparator_metadata_lines = None  # type: ignore[assignment]
    resolve_comparator_gaia_dr3 = None  # type: ignore[assignment]
    serializable_dict_list = None  # type: ignore[assignment]


class PhotometryWorkspacePanel(QWidget):
    """Colonne gauche (dossier / SET-UP / batch) + panneau LC pyqtgraph à droite."""

    directory_changed = Signal(str)
    publication_ready = Signal()

    def __init__(
        self,
        session: AsteroidSession,
        parent: QWidget | None = None,
        *,
        on_directory: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.directory: str | None = None
        self._on_directory = on_directory
        self._worker_pair = None
        self._setup_dialog = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        left_host = QScrollArea()
        left_host.setWidgetResizable(True)
        left_host.setMinimumWidth(280)
        left_host.setMaximumWidth(440)
        left = QWidget()
        left_l = QVBoxLayout(left)

        nav = QGroupBox("Dossier d'observation")
        nav_l = QVBoxLayout(nav)
        btn_folder = QPushButton("Charger dossier…")
        btn_folder.clicked.connect(self._pick_folder)
        nav_l.addWidget(btn_folder)
        self.dir_lbl = QLabel("Aucun dossier")
        self.dir_lbl.setWordWrap(True)
        self.dir_lbl.setStyleSheet(muted_label_qss())
        nav_l.addWidget(self.dir_lbl)
        left_l.addWidget(nav)

        ids = QGroupBox("Cible")
        form = QFormLayout(ids)
        self.asteroid_id = QLineEdit()
        self.asteroid_id.setPlaceholderText("ex. 2024 AB1")
        form.addRow("ID astéroïde", self.asteroid_id)
        self.obs_code = QLineEdit()
        self.obs_code.setPlaceholderText("code MPC")
        form.addRow("Observatoire", self.obs_code)
        left_l.addWidget(ids)

        setup = QGroupBox("SET-UP + batch (5b1)")
        setup_l = QVBoxLayout(setup)
        note = QLabel(
            "SET-UP : TargetSelector Qt (T1 + comps Gaia). "
            "Batch : ``process_photometry_series`` (sans dialogue Tk d'ouvertures)."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        setup_l.addWidget(note)
        btn_setup = QPushButton("SET-UP T1 + comparateurs…")
        btn_setup.clicked.connect(self._run_setup)
        setup_l.addWidget(btn_setup)
        self.setup_status = QLabel("SET-UP : non fait")
        self.setup_status.setWordWrap(True)
        self.setup_status.setStyleSheet(muted_label_qss())
        setup_l.addWidget(self.setup_status)
        btn_ap = QPushButton("Régler ouvertures (Qt)…")
        btn_ap.clicked.connect(self._edit_apertures)
        setup_l.addWidget(btn_ap)
        btn_batch = QPushButton("Lancer batch photométrie")
        btn_batch.clicked.connect(self._run_batch)
        setup_l.addWidget(btn_batch)
        btn_one = QPushButton("Photométrie image (réf.)")
        btn_one.clicked.connect(self._run_single_image)
        setup_l.addWidget(btn_one)
        self.batch_log = QPlainTextEdit()
        self.batch_log.setReadOnly(True)
        self.batch_log.setMaximumHeight(100)
        setup_l.addWidget(self.batch_log)
        left_l.addWidget(setup)

        trans = QGroupBox("Coefficients transformation")
        tf = QFormLayout(trans)
        self.use_trans = QCheckBox("Utiliser a, b pour mag_ref = a·m_inst + b")
        tf.addRow(self.use_trans)
        self.trans_slope = QDoubleSpinBox()
        self.trans_slope.setDecimals(6)
        self.trans_slope.setRange(-10.0, 10.0)
        self.trans_slope.setValue(1.0)
        self.trans_intercept = QDoubleSpinBox()
        self.trans_intercept.setDecimals(6)
        self.trans_intercept.setRange(-50.0, 50.0)
        self.trans_intercept.setValue(0.0)
        self.trans_band = QLineEdit("G")
        tf.addRow("a (slope)", self.trans_slope)
        tf.addRow("b (intercept)", self.trans_intercept)
        tf.addRow("ref_band_id", self.trans_band)
        note_t = QLabel(
            "Optionnel — issus de l'onglet Réduction / journal. "
            "Passés à ``process_photometry_series`` et à la photom. image."
        )
        note_t.setWordWrap(True)
        note_t.setStyleSheet(muted_label_qss())
        tf.addRow(note_t)
        left_l.addWidget(trans)

        actions = QGroupBox("Photométrie → courbe")
        act_l = QVBoxLayout(actions)
        btn_discover = QPushButton("Découvrir & charger courbe")
        btn_discover.clicked.connect(self._discover_and_load)
        act_l.addWidget(btn_discover)
        btn_from_csv = QPushButton("Régénérer light_curve.txt depuis results.csv")
        btn_from_csv.clicked.connect(self._regen_from_results)
        act_l.addWidget(btn_from_csv)
        btn_open_csv = QPushButton("Ouvrir results.csv / light_curve…")
        btn_open_csv.clicked.connect(self._open_lc_file)
        act_l.addWidget(btn_open_csv)
        btn_pub = QPushButton("Valider pour publication…")
        btn_pub.clicked.connect(self._validate_publication)
        act_l.addWidget(btn_pub)
        left_l.addWidget(actions)
        left_l.addStretch(1)
        left_host.setWidget(left)
        splitter.addWidget(left_host)

        self.lc_panel = LightcurveModelingPanel(self)
        splitter.addWidget(self.lc_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

    def _sync_ids(self) -> None:
        self.session.asteroid_id = self.asteroid_id.text().strip()
        self.session.observatory_code = self.obs_code.text().strip().upper()

    def _trans_snapshot(self) -> Optional[dict[str, Any]]:
        if not self.use_trans.isChecked():
            self.session.transformation_coeff = None
            return None
        snap = {
            "slope": float(self.trans_slope.value()),
            "intercept": float(self.trans_intercept.value()),
            "ref_band_id": self.trans_band.text().strip() or "G",
        }
        self.session.transformation_coeff = snap
        return snap

    def _edit_apertures(self) -> None:
        if not self.session.selections:
            QMessageBox.warning(
                self,
                "Ouvertures",
                "Faites d'abord le SET-UP (T1 + comparateurs).",
            )
            return
        ref = self._ref_fits()
        if ref is None:
            QMessageBox.warning(self, "Ouvertures", "Aucun FITS de référence.")
            return
        from gui_qt.asteroid_photometry.aperture_dialog import ApertureEditorDialog

        def on_done(sels: list[dict[str, Any]]) -> None:
            self.session.selections = list(sels)
            t1 = next((s for s in sels if str(s.get("label", "")).upper() == "T1"), None)
            if t1 is not None:
                self.session.target_coord = t1.get("coord")
            self.session.comps = [
                s.get("coord")
                for s in sels
                if str(s.get("label", "")).upper() != "T1" and s.get("coord") is not None
            ]
            n = len(sels)
            self.setup_status.setText(
                f"Ouvertures Qt OK — {n} cible(s). Ref : {ref.name}"
            )
            self.batch_log.appendPlainText(f"Ouvertures mises à jour ({n}).")

        dlg = ApertureEditorDialog(
            ref,
            list(self.session.selections),
            parent=self,
            on_finish=on_done,
        )
        dlg.exec()

    def _pick_folder(self) -> None:
        path = get_existing_directory(self, "Dossier d'images / photométrie", self.directory or "")
        if not path:
            return
        self.set_directory(path)

    def set_directory(self, path: str) -> None:
        self.directory = path
        self.session.directory = path
        self.dir_lbl.setText(path)
        self.lc_panel.set_working_directory(path)
        self.directory_changed.emit(path)
        if self._on_directory:
            self._on_directory(path)
        self.lc_panel.try_autoload()

    def _ref_fits(self) -> Optional[Path]:
        if not self.directory:
            return None
        files = list_fits_files(Path(self.directory))
        if not files:
            return None
        if self.session.ref_image and Path(self.session.ref_image).is_file():
            return Path(self.session.ref_image)
        return files[0]

    def _run_setup(self) -> None:
        if TargetSelectorDialog is None:
            QMessageBox.warning(self, "SET-UP", "gui_qt.target_selector indisponible.")
            return
        if not self.directory:
            self._pick_folder()
            if not self.directory:
                return
        ref = self._ref_fits()
        if ref is None:
            QMessageBox.warning(self, "SET-UP", "Aucun FITS dans le dossier.")
            return

        def on_done(fits_path, target_data, final_comps):
            coord = target_data.get("coord") if isinstance(target_data, dict) else target_data
            self.session.target_coord = coord
            self.session.comps = list(final_comps or [])
            self.session.setup_comp_skycoords = list(final_comps or [])
            self.session.ref_image = str(fits_path)
            sels = []
            if coord is not None:
                entry: dict[str, Any] = {"label": "T1", "coord": coord, "r_ap": 8, "r_in": 12, "r_out": 18}
                if isinstance(target_data, dict) and target_data.get("fwhm") is not None:
                    entry["fwhm"] = target_data["fwhm"]
                sels.append(entry)
            for i, c in enumerate(final_comps or [], start=1):
                sels.append({"label": f"C{i}", "coord": c, "r_ap": 8, "r_in": 12, "r_out": 18})
            self.session.selections = sels
            n_c = len(final_comps or [])
            self.setup_status.setText(
                f"SET-UP OK — T1 + {n_c} comps (ouvertures défaut 8/12/18). Ref : {Path(fits_path).name}"
            )
            self.batch_log.appendPlainText(f"SET-UP : {n_c} comparateurs.")

        dlg = TargetSelectorDialog(
            ref,
            parent=self,
            on_selection_done=on_done,
            is_asteroid=True,
            ephemeris_data=self.session.ephemeris_data,
            max_comps=15,
        )
        if getattr(dlg, "_abort_init", False):
            dlg.deleteLater()
            return
        self._setup_dialog = dlg
        dlg.exec()

    def _run_batch(self) -> None:
        self._sync_ids()
        if process_photometry_series is None:
            QMessageBox.warning(self, "Batch", "core.photometry_pipeline_asteroids indisponible.")
            return
        if not self.directory:
            QMessageBox.warning(self, "Batch", "Chargez un dossier.")
            return
        if self.session.target_coord is None:
            QMessageBox.warning(self, "Batch", "Faites d'abord le SET-UP (T1 manquant).")
            return
        has_track = bool(
            self.session.astrometry_positions
            or self.session.ephemeris_data is not None
            or (self.session.manual_t1_anchor_first and self.session.manual_t1_anchor_last)
        )
        if not has_track:
            QMessageBox.warning(
                self,
                "Batch",
                "Sans positions ADES/ZA, éphémérides ou ancres first/last, "
                "le suivi T1 restera fixe. Configurez l'onglet Astrométrie.",
            )
            # on continue quand même si l'utilisateur confirme ? Pour 5b1 on bloque.
            return

        folder = self.directory
        target = self.session.target_coord
        comps = list(self.session.comps)
        ref = self.session.ref_image or str(self._ref_fits())
        selections = list(self.session.selections) if self.session.selections else None
        eph = self.session.ephemeris_data
        apos = dict(self.session.astrometry_positions) if self.session.astrometry_positions else None
        anchors = None
        if self.session.manual_t1_anchor_first and self.session.manual_t1_anchor_last:
            anchors = {
                "first": self.session.manual_t1_anchor_first,
                "last": self.session.manual_t1_anchor_last,
            }
        trans = self._trans_snapshot()

        self.batch_log.appendPlainText("Batch démarré…")
        if trans:
            self.batch_log.appendPlainText(
                f"Coeff. transformation a={trans['slope']}, b={trans['intercept']}."
            )

        def work():
            return process_photometry_series(
                folder=folder,
                target_coord=target,
                comps=comps,
                ref_image=ref,
                selections=selections,
                progress_callback=None,
                ephemeris_data=eph,
                astrometry_positions=apos,
                manual_t1_anchors=anchors,
                transformation_coeff=trans,
                # pas de callback Tk d'ouvertures manuelles
            )

        def ok(_results):
            results_csv = Path(folder) / "photometrie" / "results.csv"
            self.batch_log.appendPlainText(f"Batch terminé. results.csv : {results_csv.exists()}")
            if results_csv.is_file():
                try:
                    out = results_csv.parent / "light_curve.txt"
                    write_light_curve_from_results_csv(results_csv, out)
                    self.lc_panel.path_edit.setText(str(out.resolve()))
                    self.lc_panel.load_file()
                    self.batch_log.appendPlainText(f"Courbe : {out}")
                except Exception as exc:
                    logger.exception("LC post-batch")
                    self.batch_log.appendPlainText(f"Courbe non générée : {exc}")
            QMessageBox.information(self, "Batch", "Photométrie série terminée.")

        def err(msg: str):
            self.batch_log.appendPlainText(f"Erreur : {msg}")
            QMessageBox.critical(self, "Batch", msg)

        self._worker_pair = run_in_thread(work, on_finished=ok, on_error=err, parent=self)

    def _run_single_image(self) -> None:
        """Photométrie d'ouverture sur l'image de référence (slice 5b2, sans Tk)."""
        self._sync_ids()
        if not self.session.selections:
            QMessageBox.warning(self, "Photométrie image", "Faites d'abord le SET-UP.")
            return
        ref = self._ref_fits()
        if ref is None:
            QMessageBox.warning(self, "Photométrie image", "Aucun FITS.")
            return
        try:
            from astropy.io import fits
            from astropy.wcs import WCS
            from photutils.aperture import (
                ApertureStats,
                CircularAnnulus,
                CircularAperture,
                aperture_photometry,
            )
        except ImportError as exc:
            QMessageBox.warning(
                self,
                "Photométrie image",
                f"Dépendance manquante (astropy / photutils) : {exc}",
            )
            return
        try:
            from core.photometry_pipeline import refine_centroid
        except ImportError:
            refine_centroid = None  # type: ignore[assignment]

        trans = self._trans_snapshot()
        selections = list(self.session.selections)

        def work():
            import numpy as np

            with fits.open(ref) as hdul:
                data = np.asarray(hdul[0].data, dtype=float)
                if data.ndim > 2:
                    data = np.squeeze(data)
                if data.ndim > 2:
                    data = data[0]
                header = hdul[0].header
                wcs = WCS(header)
            gain = float(header.get("GAIN", 1.0) or 1.0) or 1.0
            lines = [f"Image : {ref.name}"]
            flux_t1 = None
            for sel in selections:
                label = str(sel.get("label", "?"))
                coord = sel.get("coord")
                if coord is None:
                    continue
                r_ap = float(sel.get("r_ap", 8))
                r_in = float(sel.get("r_in", 12))
                r_out = float(sel.get("r_out", 18))
                if not (r_ap > 0 and r_in > r_ap and r_out > r_in):
                    lines.append(f"{label}: ouvertures invalides, ignoré")
                    continue
                try:
                    px, py = wcs.world_to_pixel(coord)
                except Exception as exc:
                    lines.append(f"{label}: WCS {exc}")
                    continue
                if refine_centroid is not None:
                    px, py = refine_centroid(data, float(px), float(py), box_size=25)
                ap = CircularAperture((float(px), float(py)), r=r_ap)
                an = CircularAnnulus((float(px), float(py)), r_in=r_in, r_out=r_out)
                stats = ApertureStats(data, an)
                bkg = float(stats.mean) if stats.mean is not None else 0.0
                phot = aperture_photometry(data, ap)
                raw = float(phot["aperture_sum"][0])
                net = raw - bkg * float(ap.area)
                lines.append(
                    f"{label}: x={px:.1f} y={py:.1f} flux_net={net:.3f} "
                    f"(ap={r_ap:.1f}/{r_in:.1f}/{r_out:.1f}, gain={gain})"
                )
                if label.upper() == "T1":
                    flux_t1 = net
            if flux_t1 is not None and flux_t1 > 0:
                import math

                m_inst = -2.5 * math.log10(flux_t1)
                lines.append(f"T1 m_inst = {m_inst:.4f}")
                if trans is not None:
                    mag_ref = float(trans["slope"]) * m_inst + float(trans["intercept"])
                    lines.append(
                        f"mag_ref ({trans.get('ref_band_id', 'G')}) = {mag_ref:.4f} "
                        f"(a={trans['slope']}, b={trans['intercept']})"
                    )
                else:
                    lines.append(
                        "Pas de coeff. transformation — mag absolue non calibrée "
                        "(cochez « Utiliser a, b » ou utilisez les comps Gaia en batch)."
                    )
            return "\n".join(lines)

        def ok(text: str):
            self.batch_log.appendPlainText(text)
            QMessageBox.information(self, "Photométrie image", text)

        def err(msg: str):
            self.batch_log.appendPlainText(f"Erreur image : {msg}")
            QMessageBox.critical(self, "Photométrie image", msg)

        self.batch_log.appendPlainText("Photométrie image démarrée…")
        self._worker_pair = run_in_thread(work, on_finished=ok, on_error=err, parent=self)

    def _validate_publication(self) -> None:
        self._sync_ids()
        data = self.lc_panel.lc_data
        t = data.get("time")
        fl = data.get("flux")
        if t is None or fl is None or len(t) == 0:
            QMessageBox.warning(self, "Publication", "Chargez / analysez d'abord une courbe.")
            return
        import numpy as np

        t_a = np.asarray(t, dtype=float)
        fl_a = np.asarray(fl, dtype=float)
        fe = data.get("flux_err")
        fe_a = np.asarray(fe, dtype=float) if fe is not None else None
        aid = self.asteroid_id.text().strip() or self.session.asteroid_id or "asteroid"
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in aid)
        out_dir = Path(self.directory or ".") / "photometrie"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{safe}_asteroid_model.txt"
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
        fit = dict(self.lc_panel.lc_fit_result or {})
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"# NPOAP asteroid model validated {ts}\n")
                f.write(f"# detrend={self.lc_panel.detrend_combo.currentText()}\n")
                if fe_a is not None:
                    for i in range(len(t_a)):
                        f.write(f"{t_a[i]:.9f} {fl_a[i]:.9g} {fe_a[i]:.9g}\n")
                else:
                    for i in range(len(t_a)):
                        f.write(f"{t_a[i]:.9f} {fl_a[i]:.9g}\n")
        except OSError as exc:
            QMessageBox.critical(self, "Publication", str(exc))
            return

        gaia_records = []
        alcdef_meta: list[str] = []
        if resolve_comparator_gaia_dr3 is not None and self.session.setup_comp_skycoords:
            for c in self.session.setup_comp_skycoords[:10]:
                try:
                    rec = resolve_comparator_gaia_dr3(c)
                    if rec is not None:
                        gaia_records.append(rec)
                except Exception as exc:
                    logger.debug("Gaia comp : %s", exc)
            if gaia_records and build_alcdef_comparator_metadata_lines is not None:
                alcdef_meta = build_alcdef_comparator_metadata_lines(gaia_records)

        self.session.publication_snapshot = {
            "time": t_a.copy(),
            "flux": fl_a.copy(),
            "flux_err": fe_a.copy() if fe_a is not None else None,
            "fit": fit,
            "model_path": str(path),
            "validated_at": ts,
            "detrend_label": self.lc_panel.detrend_combo.currentText(),
            "gaia_comparators": serializable_dict_list(gaia_records) if serializable_dict_list and gaia_records else [],
            "alcdef_comparator_metadata_lines": list(alcdef_meta),
        }
        self.publication_ready.emit()
        msg = f"Courbe validée.\n\n{path}"
        if gaia_records:
            msg += f"\n\nComparateurs Gaia DR3 : {len(gaia_records)}."
        QMessageBox.information(self, "Publication", msg)

    def _discover_and_load(self) -> None:
        if not self.directory:
            self._pick_folder()
            if not self.directory:
                return
        found = discover_default_lightcurve_path(self.directory)
        if not found:
            QMessageBox.information(
                self,
                "Courbe",
                "Aucune courbe trouvée (photometrie/light_curve.txt ou results.csv).\n"
                "Choisissez un fichier manuellement.",
            )
            self._open_lc_file()
            return
        self.lc_panel.path_edit.setText(found)
        self.lc_panel.load_file()

    def _regen_from_results(self) -> None:
        if not self.directory:
            QMessageBox.warning(self, "Dossier", "Chargez d'abord un dossier.")
            return
        results = Path(self.directory) / "photometrie" / "results.csv"
        if not results.is_file():
            alt = get_open_file_name(
                self,
                "Choisir results.csv",
                self.directory,
                "CSV (*.csv);;Tous (*.*)",
            )
            if not alt:
                return
            results = Path(alt)
        out = results.parent / "light_curve.txt"
        try:
            write_light_curve_from_results_csv(results, out)
        except Exception as exc:
            logger.exception("Régénération light_curve: %s", exc)
            QMessageBox.critical(self, "Erreur", f"Impossible de générer light_curve.txt :\n{exc}")
            return
        self.lc_panel.path_edit.setText(str(out.resolve()))
        self.lc_panel.load_file()
        QMessageBox.information(self, "OK", f"Écrit :\n{out}")

    def _open_lc_file(self) -> None:
        path = get_open_file_name(
            self,
            "Courbe de lumière",
            self.directory or "",
            "Courbes (*.txt *.csv);;Tous (*.*)",
        )
        if not path:
            return
        self.lc_panel.path_edit.setText(path)
        self.lc_panel.load_file()
