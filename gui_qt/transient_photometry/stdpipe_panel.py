# -*- coding: utf-8 -*-
"""Panneau STDPipe Qt — workflow image (science / réf / soustraction / détection / photo)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_open_file_name, get_save_file_name
from gui_qt.helpers.image_view import NpoapImageView
from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import muted_label_qss
from gui_qt.transient_photometry.sncosmo_panel import SncosmoPanel

logger = logging.getLogger(__name__)

try:
    from core.stdpipe_wrapper import STDPIPE_AVAILABLE, STDPIPE_ERROR, STDPipeWrapper
except Exception as e:  # pragma: no cover
    STDPIPE_AVAILABLE = False
    STDPIPE_ERROR = f"Impossible d'importer stdpipe_wrapper: {type(e).__name__}: {e}"
    STDPipeWrapper = None  # type: ignore[misc, assignment]


class StdpipePanel(QWidget):
    """Workflow STDPipe à gauche + SncosmoPanel à droite."""

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        self.target_coord = None
        self.science_image_path: Optional[str] = None
        self.reference_image_path: Optional[str] = None
        self.subtracted_image_path: Optional[str] = None
        self.transients_table = None
        self.stdpipe_wrapper = None
        self._worker_refs: list = []

        if STDPIPE_AVAILABLE and STDPipeWrapper is not None:
            try:
                self.stdpipe_wrapper = STDPipeWrapper()
            except Exception as exc:
                logger.error("Erreur initialisation STDPipe: %s", exc)
                QMessageBox.warning(
                    self,
                    "STDPipe",
                    f"STDPipe n'est pas correctement installé:\n{exc}\n\n"
                    "Certaines fonctionnalités seront limitées.",
                )
        self._build_ui()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(4, 4, 8, 4)

        title = QLabel("Photométrie Transitoires (STDPipe)")
        title.setStyleSheet("font-size: 13px; font-weight: 600;")
        ll.addWidget(title)

        if not STDPIPE_AVAILABLE:
            err = "STDPipe n'est pas disponible.\n\n"
            if STDPIPE_ERROR:
                err += f"Erreur détectée: {STDPIPE_ERROR}\n\n"
            err += (
                "Pour installer:\n"
                "  conda activate astroenv\n"
                "  pip install stdpipe\n\n"
                "Assurez-vous d'utiliser le même environnement Python que NPOAP."
            )
            warn = QLabel(err)
            warn.setWordWrap(True)
            warn.setStyleSheet("color: #C45C5C;")
            ll.addWidget(warn)
            test_btn = QPushButton("Tester l'import STDPipe")
            test_btn.clicked.connect(self._test_stdpipe_import)
            ll.addWidget(test_btn)
            ll.addStretch(1)
            left_scroll.setWidget(left)
            root.addWidget(left_scroll, 1)

            sn_box = QGroupBox("Modélisation des SN Ia")
            sn_l = QVBoxLayout(sn_box)
            self.sncosmo = SncosmoPanel(sn_box)
            sn_l.addWidget(self.sncosmo)
            root.addWidget(sn_box, 1)
            return

        # --- 1. Science ---
        s1 = QGroupBox("1. Image Science")
        f1 = QFormLayout(s1)
        sci_row = QHBoxLayout()
        self.science_edit = QLineEdit()
        sci_row.addWidget(self.science_edit, 1)
        b_sci = QPushButton("Parcourir")
        b_sci.clicked.connect(self._browse_science)
        sci_row.addWidget(b_sci)
        sci_w = QWidget()
        sci_w.setLayout(sci_row)
        f1.addRow("Image FITS calibrée :", sci_w)
        self.wcs_status = QLabel("Non vérifié")
        self.wcs_status.setStyleSheet(muted_label_qss())
        f1.addRow("WCS :", self.wcs_status)
        b_solve = QPushButton("Résoudre / Ré-astrométrie")
        b_solve.clicked.connect(self._solve_astrometry)
        f1.addRow(b_solve)
        ll.addWidget(s1)

        # --- 2. Référence ---
        s2 = QGroupBox("2. Image de Référence")
        f2 = QFormLayout(s2)
        self.ref_catalog = QComboBox()
        self.ref_catalog.addItems(["panstarrs", "sdss", "des"])
        self.ref_filter = QComboBox()
        self.ref_filter.addItems(["g", "r", "i", "z"])
        self.ref_filter.setCurrentText("r")
        f2.addRow("Catalogue :", self.ref_catalog)
        f2.addRow("Filtre :", self.ref_filter)
        b_dl = QPushButton("Télécharger image référence")
        b_dl.clicked.connect(self._download_reference)
        f2.addRow(b_dl)
        ref_row = QHBoxLayout()
        self.ref_edit = QLineEdit()
        ref_row.addWidget(self.ref_edit, 1)
        b_ref = QPushButton("Parcourir")
        b_ref.clicked.connect(self._browse_reference)
        ref_row.addWidget(b_ref)
        ref_w = QWidget()
        ref_w.setLayout(ref_row)
        f2.addRow("Ou image locale :", ref_w)
        ll.addWidget(s2)

        # --- 3. Soustraction ---
        s3 = QGroupBox("3. Soustraction d'Images")
        f3 = QFormLayout(s3)
        self.sub_method = QComboBox()
        self.sub_method.addItems(["simple", "hotpants", "zogy", "alardlupton"])
        f3.addRow("Méthode :", self.sub_method)
        self.alard_poisson = QCheckBox("Pondération Poisson (Alard-Lupton)")
        self.alard_poisson.setChecked(True)
        f3.addRow(self.alard_poisson)
        self.alard_gain = QDoubleSpinBox()
        self.alard_gain.setRange(0.01, 100.0)
        self.alard_gain.setValue(1.0)
        self.alard_gain.setDecimals(3)
        f3.addRow("Gain (ADU/photon) :", self.alard_gain)
        sub_btn_row = QHBoxLayout()
        b_sub = QPushButton("Lancer soustraction")
        b_sub.clicked.connect(self._run_subtraction)
        sub_btn_row.addWidget(b_sub)
        b_viz = QPushButton("Visualiser")
        b_viz.setToolTip("Afficher science / référence / soustraite (ZScale)")
        b_viz.clicked.connect(self.show_subtraction_images)
        sub_btn_row.addWidget(b_viz)
        f3.addRow(sub_btn_row)
        ll.addWidget(s3)

        # --- 4. Détection ---
        s4 = QGroupBox("4. Détection de Transitoires")
        f4 = QFormLayout(s4)
        self.det_method = QComboBox()
        self.det_method.addItems(
            ["photutils_segmentation", "photutils_dao", "photutils_iraf"]
        )
        self.det_fwhm = QDoubleSpinBox()
        self.det_fwhm.setRange(0.5, 50.0)
        self.det_fwhm.setValue(3.0)
        self.det_threshold = QDoubleSpinBox()
        self.det_threshold.setRange(0.5, 50.0)
        self.det_threshold.setValue(5.0)
        self.det_deblend = QCheckBox("Déblending (segmentation)")
        self.det_deblend.setChecked(True)
        f4.addRow("Méthode :", self.det_method)
        f4.addRow("FWHM (pixels) :", self.det_fwhm)
        f4.addRow("Seuil (sigma) :", self.det_threshold)
        f4.addRow(self.det_deblend)
        b_det = QPushButton("Détecter transitoires")
        b_det.clicked.connect(self._detect_transients)
        f4.addRow(b_det)
        ll.addWidget(s4)

        # --- 5. Photométrie ---
        s5 = QGroupBox("5. Photométrie")
        f5 = QFormLayout(s5)
        self.phot_catalog = QComboBox()
        self.phot_catalog.addItems(["gaia", "panstarrs"])
        self.phot_filter = QComboBox()
        self.phot_filter.addItems(["G", "G_Bp", "G_Rp", "U", "B", "V", "R", "I"])
        self.phot_method = QComboBox()
        self.phot_method.addItems(["aperture", "psf"])
        self.phot_fwhm = QDoubleSpinBox()
        self.phot_fwhm.setRange(0.5, 50.0)
        self.phot_fwhm.setValue(3.0)
        self.use_npoap_trans = QCheckBox(
            "Utiliser le coefficient de transformation NPOAP (CSV)"
        )
        self.use_npoap_trans.setChecked(True)
        self.npoap_filter_override = QLineEdit()
        f5.addRow("Catalogue calib. :", self.phot_catalog)
        f5.addRow("Filtre :", self.phot_filter)
        f5.addRow("Méthode :", self.phot_method)
        f5.addRow("FWHM (PSF, px) :", self.phot_fwhm)
        f5.addRow(self.use_npoap_trans)
        f5.addRow("Filtre observateur (optionnel) :", self.npoap_filter_override)
        b_phot = QPushButton("Effectuer photométrie")
        b_phot.clicked.connect(self._perform_photometry)
        f5.addRow(b_phot)
        b_exp = QPushButton("Exporter résultats CSV")
        b_exp.clicked.connect(self._export_results)
        f5.addRow(b_exp)
        ll.addWidget(s5)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        ll.addWidget(self.progress)
        self.status = QLabel("Prêt.")
        self.status.setWordWrap(True)
        self.status.setStyleSheet(muted_label_qss())
        ll.addWidget(self.status)
        ll.addStretch(1)

        left_scroll.setWidget(left)
        root.addWidget(left_scroll, 1)

        sn_box = QGroupBox("Modélisation des SN Ia")
        sn_l = QVBoxLayout(sn_box)
        self.sncosmo = SncosmoPanel(sn_box)
        sn_l.addWidget(self.sncosmo)
        root.addWidget(sn_box, 1)

    def _set_status(self, text: str) -> None:
        self.status.setText(text)

    def _test_stdpipe_import(self) -> None:
        try:
            import stdpipe

            version = getattr(stdpipe, "__version__", "version inconnue")
            QMessageBox.information(
                self,
                "Test STDPipe",
                f"STDPipe est importable !\nVersion: {version}\n\n"
                f"Erreur détectée côté wrapper: {STDPIPE_ERROR or 'Aucune'}",
            )
        except ImportError as exc:
            QMessageBox.critical(
                self,
                "Test STDPipe",
                f"STDPipe n'est pas importable:\n{exc}\n\n"
                "Installez-le avec:\n  conda activate astroenv\n  pip install stdpipe",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Test STDPipe", f"Erreur: {exc}")

    def _browse_science(self) -> None:
        path = get_open_file_name(
            self,
            "Image science FITS",
            directory=str(self.base_dir),
            filter="FITS (*.fits *.fit *.fts);;Tous (*.*)",
        )
        if path:
            self.science_edit.setText(path)
            self.science_image_path = path
            self._load_header(path)

    def _browse_reference(self) -> None:
        path = get_open_file_name(
            self,
            "Image référence FITS",
            directory=str(self.base_dir),
            filter="FITS (*.fits *.fit *.fts);;Tous (*.*)",
        )
        if path:
            self.ref_edit.setText(path)
            self.reference_image_path = path

    def _load_header(self, path: str) -> None:
        try:
            import numpy as np
            from astropy.coordinates import SkyCoord
            from astropy.io import fits
            from astropy.wcs import WCS

            with fits.open(path) as hdul:
                header = hdul[0].header
                data = hdul[0].data
                wcs = WCS(header)
                if wcs.is_celestial and data is not None:
                    ny, nx = data.shape[-2], data.shape[-1]
                    ra_dec = wcs.pixel_to_world(nx // 2, ny // 2)
                    self.target_coord = SkyCoord(
                        ra=ra_dec.ra, dec=ra_dec.dec, frame="icrs"
                    )
                    try:
                        test_coords = wcs.pixel_to_world(
                            [0, nx // 2, nx - 1], [0, ny // 2, ny - 1]
                        )
                        ok = all(
                            np.isfinite(c.ra.deg)
                            and np.isfinite(c.dec.deg)
                            and -90 <= c.dec.deg <= 90
                            for c in test_coords
                        )
                        if ok:
                            self.wcs_status.setText("Astrométrie valide")
                            self.wcs_status.setStyleSheet("color: #5AA88C;")
                        else:
                            self.wcs_status.setText("WCS présent mais douteux")
                            self.wcs_status.setStyleSheet("color: #E0A03A;")
                    except Exception:
                        self.wcs_status.setText("WCS présent mais invalide")
                        self.wcs_status.setStyleSheet("color: #E0A03A;")
                else:
                    self.wcs_status.setText("Pas de WCS valide")
                    self.wcs_status.setStyleSheet("color: #C45C5C;")
                    self.target_coord = None
        except Exception as exc:
            logger.error("Erreur lecture header: %s", exc)
            self.wcs_status.setText("Erreur lecture")
            self.wcs_status.setStyleSheet("color: #C45C5C;")
            self.target_coord = None
            QMessageBox.critical(self, "Erreur", f"Lecture image:\n{exc}")

    def _require_wrapper(self) -> bool:
        if not self.stdpipe_wrapper:
            QMessageBox.critical(self, "Erreur", "STDPipe n'est pas disponible")
            return False
        return True

    def _solve_astrometry(self) -> None:
        if not self._require_wrapper():
            return
        science_path = self.science_edit.text().strip()
        if not science_path or not Path(science_path).exists():
            QMessageBox.critical(self, "Erreur", "Sélectionnez d'abord une image science")
            return

        try:
            import numpy as np
            from astropy.io import fits
            from astropy.wcs import WCS

            with fits.open(science_path) as hdul:
                header = hdul[0].header
                data = hdul[0].data
                wcs = WCS(header)
                if wcs.is_celestial and data is not None:
                    ny, nx = data.shape[-2], data.shape[-1]
                    test_coords = wcs.pixel_to_world([nx // 2], [ny // 2])
                    c = test_coords[0]
                    if (
                        np.isfinite(c.ra.deg)
                        and np.isfinite(c.dec.deg)
                        and -90 <= c.dec.deg <= 90
                    ):
                        reply = QMessageBox.question(
                            self,
                            "Astrométrie existante",
                            "Cette image a déjà un WCS valide.\n\n"
                            "Voulez-vous quand même ré-astrométriser ?",
                        )
                        if reply != QMessageBox.StandardButton.Yes:
                            self._load_header(science_path)
                            QMessageBox.information(self, "Info", "Utilisation du WCS existant.")
                            return
        except Exception:
            pass

        self.progress.setValue(10)
        self._set_status("Astrométrie en cours…")
        wrapper = self.stdpipe_wrapper

        def task():
            return wrapper.solve_astrometry(science_path)

        def done(wcs):
            if wcs:
                self.progress.setValue(100)
                self._load_header(science_path)
                self._set_status("Astrométrie OK.")
                QMessageBox.information(self, "Succès", "Astrométrie résolue avec succès!")
            else:
                self.progress.setValue(0)
                self.wcs_status.setText("Échec astrométrie")
                self.wcs_status.setStyleSheet("color: #C45C5C;")
                self._set_status("Échec astrométrie.")
                QMessageBox.critical(self, "Erreur", "Échec de la résolution astrométrique")

        def err(msg: str):
            self.progress.setValue(0)
            self._set_status(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", f"Erreur lors de l'astrométrie:\n{msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _download_reference(self) -> None:
        if not self._require_wrapper():
            return
        if not self.target_coord:
            science_path = self.science_edit.text().strip()
            if science_path and Path(science_path).exists():
                self._load_header(science_path)
            if not self.target_coord:
                QMessageBox.warning(
                    self,
                    "Erreur",
                    "Aucune coordonnée disponible.\n"
                    "Chargez une image avec WCS ou résolvez l'astrométrie.",
                )
                return

        catalog = self.ref_catalog.currentText()
        filter_name = self.ref_filter.currentText()
        coord = self.target_coord
        wrapper = self.stdpipe_wrapper
        self.progress.setValue(20)
        self._set_status(f"Téléchargement référence {catalog}/{filter_name}…")

        def task():
            return wrapper.download_reference_image(
                coord, catalog=catalog, filter_name=filter_name
            )

        def done(ref_image):
            if ref_image:
                self.reference_image_path = ref_image
                self.ref_edit.setText(str(ref_image))
                self.progress.setValue(100)
                self._set_status(f"Référence : {ref_image}")
                QMessageBox.information(
                    self, "Succès", f"Image de référence téléchargée:\n{ref_image}"
                )
            else:
                self.progress.setValue(0)
                self._set_status("Échec téléchargement référence.")
                QMessageBox.critical(
                    self, "Erreur", "Échec du téléchargement de l'image de référence"
                )

        def err(msg: str):
            self.progress.setValue(0)
            self._set_status(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", f"Erreur téléchargement:\n{msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _run_subtraction(self) -> None:
        if not self._require_wrapper():
            return
        science_path = self.science_edit.text().strip()
        ref_path = self.ref_edit.text().strip()
        if not science_path or not Path(science_path).exists():
            QMessageBox.critical(self, "Erreur", "Sélectionnez une image science valide")
            return
        if not ref_path or not Path(ref_path).exists():
            QMessageBox.critical(self, "Erreur", "Sélectionnez une image de référence valide")
            return

        output_path = str(Path(science_path).parent / f"subtracted_{Path(science_path).name}")
        method = self.sub_method.currentText()
        alard_poisson = self.alard_poisson.isChecked()
        alard_gain = float(self.alard_gain.value())
        wrapper = self.stdpipe_wrapper
        self.progress.setValue(10)
        self._set_status("Soustraction en cours…")

        def task():
            compat = wrapper.check_image_compatibility(science_path, ref_path)
            if not compat.get("compatible"):
                raise RuntimeError(
                    "Images incompatibles:\n" + "\n".join(compat.get("errors") or [])
                )
            warnings = compat.get("warnings") or []
            kwargs: dict[str, Any] = {"check_compatibility": False}
            if method == "alardlupton":
                kwargs["alard_lupton_use_poisson_weights"] = alard_poisson
                kwargs["alard_lupton_gain"] = alard_gain
            success, _ = wrapper.subtract_images(
                science_path, ref_path, output_path, method=method, **kwargs
            )
            return {"success": success, "output": output_path, "warnings": warnings}

        def done(res):
            if not isinstance(res, dict):
                return
            warns = res.get("warnings") or []
            if warns:
                QMessageBox.warning(
                    self,
                    "Avertissements",
                    "Avertissements de compatibilité:\n\n" + "\n".join(warns),
                )
            if res.get("success"):
                self.subtracted_image_path = res["output"]
                self.progress.setValue(100)
                self._set_status(f"Soustraction OK → {res['output']}")
                QMessageBox.information(
                    self, "Succès", f"Image soustraite sauvegardée:\n{res['output']}"
                )
                if self.subtracted_image_path and Path(self.subtracted_image_path).exists():
                    self.show_subtraction_images()
            else:
                self.progress.setValue(0)
                self._set_status("Échec soustraction.")
                QMessageBox.critical(self, "Erreur", "Échec de la soustraction d'images")

        def err(msg: str):
            self.progress.setValue(0)
            self._set_status(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", f"Erreur soustraction:\n{msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def show_subtraction_images(self) -> None:
        """Dialogue 3 panneaux (science / référence / soustraite) avec stretch ZScale."""
        science_path = self.science_edit.text().strip()
        ref_path = self.ref_edit.text().strip()
        subtracted_path = self.subtracted_image_path

        if not subtracted_path or not Path(subtracted_path).exists():
            QMessageBox.warning(
                self,
                "Attention",
                "Aucune image soustraite disponible.\n\n"
                "Lancez d'abord la soustraction d'images.",
            )
            return

        try:
            from astropy.io import fits
        except ImportError:
            QMessageBox.critical(self, "Erreur", "astropy.io.fits indisponible.")
            return

        def _load_data(path: str):
            with fits.open(path) as hdul:
                data = hdul[0].data
                if data is None and len(hdul) > 1:
                    data = hdul[1].data
            if data is None:
                raise ValueError(f"Pas de données image dans {path}")
            return data.astype(float)

        dlg = QDialog(self)
        dlg.setWindowTitle("Visualisation — Images Avant/Après Soustraction")
        dlg.resize(1200, 500)
        lay = QVBoxLayout(dlg)

        panels = QHBoxLayout()
        slots = (
            ("Image Science", science_path if science_path and Path(science_path).exists() else None),
            ("Image de Référence", ref_path if ref_path and Path(ref_path).exists() else None),
            ("Image Soustraite", subtracted_path),
        )
        try:
            for title, path in slots:
                col = QVBoxLayout()
                lbl = QLabel(title)
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl.setStyleSheet("font-weight: 600;")
                col.addWidget(lbl)
                view = NpoapImageView(dlg)
                view.setMinimumSize(320, 320)
                if path:
                    view.set_image(_load_data(path), auto_range=True)
                else:
                    placeholder = QLabel("non disponible")
                    placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    placeholder.setStyleSheet(muted_label_qss())
                    col.addWidget(placeholder, 1)
                    panels.addLayout(col, 1)
                    continue
                col.addWidget(view, 1)
                panels.addLayout(col, 1)
        except Exception as exc:
            logger.error("Visualisation soustraction: %s", exc, exc_info=True)
            QMessageBox.critical(self, "Erreur", f"Impossible d'afficher les images:\n{exc}")
            dlg.deleteLater()
            return

        lay.addLayout(panels, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dlg.reject)
        buttons.accepted.connect(dlg.accept)
        lay.addWidget(buttons)
        dlg.exec()

    def _detect_transients(self) -> None:
        if not self._require_wrapper():
            return
        if not self.subtracted_image_path or not Path(self.subtracted_image_path).exists():
            QMessageBox.critical(self, "Erreur", "Lancez d'abord la soustraction d'images")
            return

        threshold = float(self.det_threshold.value())
        method = self.det_method.currentText()
        fwhm = float(self.det_fwhm.value())
        deblend = self.det_deblend.isChecked()
        subtracted = self.subtracted_image_path
        wrapper = self.stdpipe_wrapper
        self.progress.setValue(20)
        self._set_status("Détection en cours…")

        def task():
            from astropy.io import fits

            with fits.open(subtracted) as hdul:
                data = hdul[0].data
                header = hdul[0].header
            return wrapper.detect_sources(
                data,
                header=header,
                threshold_sigma=threshold,
                fwhm=fwhm if method in ("photutils_dao", "photutils_iraf") else None,
                method=method,
                deblend=deblend if method == "photutils_segmentation" else False,
                aper=3.0,
                edge=10,
                minarea=5,
            )

        def done(transients):
            if transients is not None and len(transients) > 0:
                self.transients_table = transients
                self.progress.setValue(100)
                n = len(transients)
                self._set_status(f"{n} transitoire(s) détecté(s).")
                QMessageBox.information(self, "Succès", f"{n} transitoire(s) détecté(s)!")
            else:
                self.progress.setValue(0)
                self._set_status("Aucun transitoire détecté.")
                QMessageBox.information(
                    self, "Info", "Aucun transitoire détecté avec ces paramètres"
                )

        def err(msg: str):
            self.progress.setValue(0)
            self._set_status(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", f"Erreur détection:\n{msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _perform_photometry(self) -> None:
        if not self._require_wrapper():
            return
        if self.transients_table is None:
            QMessageBox.critical(self, "Erreur", "Détectez d'abord des transitoires")
            return
        if not self.science_image_path or not Path(self.science_image_path).exists():
            QMessageBox.critical(self, "Erreur", "Image science manquante")
            return

        catalog = self.phot_catalog.currentText()
        filter_name = self.phot_filter.currentText()
        method = self.phot_method.currentText()
        fwhm = float(self.phot_fwhm.value())
        use_npoap = self.use_npoap_trans.isChecked()
        npo_filt = self.npoap_filter_override.text().strip()
        image_path = self.science_image_path
        sources = self.transients_table
        wrapper = self.stdpipe_wrapper
        self.progress.setValue(20)
        self._set_status("Photométrie en cours…")

        def task():
            return wrapper.perform_photometry(
                image_path,
                sources,
                catalog=catalog,
                filter_name=filter_name,
                photometry_method=method,
                fwhm=fwhm if method == "psf" else None,
                use_npoap_transformation=use_npoap,
                npoap_obs_filter=npo_filt or None,
            )

        def done(photometry):
            if photometry is not None:
                self.transients_table = photometry
                self.progress.setValue(100)
                self._set_status("Photométrie OK.")
                QMessageBox.information(self, "Succès", "Photométrie effectuée avec succès!")
            else:
                self.progress.setValue(0)
                self._set_status("Échec photométrie.")
                QMessageBox.critical(self, "Erreur", "Échec de la photométrie")

        def err(msg: str):
            self.progress.setValue(0)
            self._set_status(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", f"Erreur photométrie:\n{msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _export_results(self) -> None:
        if self.transients_table is None:
            QMessageBox.critical(self, "Erreur", "Aucun résultat à exporter")
            return
        initial = (
            str(Path(self.science_image_path).parent)
            if self.science_image_path
            else str(self.base_dir)
        )
        path = get_save_file_name(
            self,
            "Exporter résultats",
            directory=initial,
            filter="CSV (*.csv);;FITS Table (*.fits)",
        )
        if not path:
            return
        try:
            if path.lower().endswith(".csv"):
                self.transients_table.write(path, format="csv", overwrite=True)
            else:
                self.transients_table.write(path, format="fits", overwrite=True)
            QMessageBox.information(self, "Succès", f"Résultats exportés:\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", f"Export impossible:\n{exc}")
