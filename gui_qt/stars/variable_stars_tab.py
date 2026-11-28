# -*- coding: utf-8 -*-
"""Étoiles Variables Qt — VSX, TargetSelector, batch photométrie, LC/phase, AAVSO."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, List, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_existing_directory, get_save_file_name
from gui_qt.helpers.fits_image_viewer import FitsImageViewerDialog, list_fits_files
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import muted_label_qss, style_plot_widget

try:
    from gui_qt.asteroid_photometry.aperture_dialog import ApertureEditorDialog
except Exception:
    ApertureEditorDialog = None  # type: ignore[misc, assignment]

logger = logging.getLogger(__name__)

VSX_DISPLAY_MAG_MAX = 14.0
FILTER_CHOICES = ("V", "B", "R", "I", "CV", "CR", "SU", "SG", "SR", "SI", "SZ", "G", "GAIA")

try:
    from core.photometry_pipeline import PhotometryPipeline

    PIPELINE_AVAILABLE = True
except Exception:
    PhotometryPipeline = None  # type: ignore[misc, assignment]
    PIPELINE_AVAILABLE = False

try:
    from core.vizier_fov_query import (
        ASTROQUERY_VIZIER,
        CDSCLIENT_AVAILABLE,
        query_fov_overlays,
        wcs_from_image_hdu,
    )

    VSX_QUERY_AVAILABLE = True
except Exception:
    ASTROQUERY_VIZIER = False
    CDSCLIENT_AVAILABLE = False
    query_fov_overlays = None  # type: ignore[assignment]
    wcs_from_image_hdu = None  # type: ignore[assignment]
    VSX_QUERY_AVAILABLE = False

try:
    from core.variable_star_aavso_export import (
        build_lightcurve_table,
        compute_phases,
        export_aavso_extended_format,
    )

    AAVSO_AVAILABLE = True
except Exception:
    AAVSO_AVAILABLE = False
    build_lightcurve_table = None  # type: ignore[assignment]
    compute_phases = None  # type: ignore[assignment]
    export_aavso_extended_format = None  # type: ignore[assignment]

try:
    from gui_qt.target_selector import TargetSelectorDialog
except Exception:
    TargetSelectorDialog = None  # type: ignore[misc, assignment]

try:
    from astropy.io import fits
    from astropy.wcs import WCS
except Exception:
    fits = None  # type: ignore[assignment]
    WCS = None  # type: ignore[misc, assignment]


def _parse_vsx_magnitude(details: dict) -> Optional[float]:
    mags: list[float] = []
    for key in ("max", "min", "MagMax", "MagMin", "mag", "Mag"):
        if key not in details:
            continue
        try:
            v = float(str(details[key]).strip())
            if np.isfinite(v):
                mags.append(v)
        except (TypeError, ValueError):
            continue
    return float(min(mags)) if mags else None


def _vsx_passes_display_mag_filter(details: dict, mag_limit: float = VSX_DISPLAY_MAG_MAX) -> bool:
    mag = _parse_vsx_magnitude(details)
    if mag is None:
        return True
    bands: list[str] = []
    for key in ("n_max", "n_min", "n_MagMax", "n_MagMin", "filter", "Filter"):
        if key in details and str(details[key]).strip():
            bands.append(str(details[key]).strip().upper())
    if bands and not any("G" in b for b in bands):
        return True
    return mag < float(mag_limit)


class VariableStarsTab(QWidget):
    """Photométrie d'étoiles variables (flux principaux Qt)."""

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        self.image_dir: Optional[Path] = None
        self.fits_files: List[Path] = []
        self.current_index = 0
        self.ref_image: Optional[str] = None
        self.target_coord = None
        self.target_mag: Optional[float] = None
        self.comp_coords: list = []
        self.current_selections: Optional[list] = None
        self.results_csv: Optional[Path] = None
        self.lc_df = None
        self._catalog_overlays: list = []
        self._worker_refs: list = []
        self._viewer_dialog: Optional[FitsImageViewerDialog] = None
        self.pipeline = PhotometryPipeline() if PIPELINE_AVAILABLE and PhotometryPipeline else None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "10-etoiles-variables", self)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 4, 0)

        dir_g = QGroupBox("1. Répertoire FITS")
        df = QFormLayout(dir_g)
        row = QHBoxLayout()
        self.dir_edit = QLineEdit()
        row.addWidget(self.dir_edit, 1)
        b = QPushButton("Parcourir")
        b.clicked.connect(self._browse_directory)
        row.addWidget(b)
        rw = QWidget()
        rw.setLayout(row)
        df.addRow(rw)
        nav = QHBoxLayout()
        for text, slot in (
            ("⏮", self._first_image),
            ("◀", self._prev_image),
            ("▶", self._next_image),
            ("⏭", self._last_image),
        ):
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            nav.addWidget(btn)
        nw = QWidget()
        nw.setLayout(nav)
        df.addRow(nw)
        self.img_label = QLabel("Aucune image")
        self.img_label.setStyleSheet(muted_label_qss())
        df.addRow(self.img_label)
        b_viz = QPushButton("Visualiser images")
        b_viz.clicked.connect(self._open_fits_viewer)
        df.addRow(b_viz)
        b_ref = QPushButton("Image courante = référence")
        b_ref.clicked.connect(self._set_current_as_ref)
        df.addRow(b_ref)
        ll.addWidget(dir_g)

        vsx_g = QGroupBox("2. VSX (FOV)")
        vf = QVBoxLayout(vsx_g)
        b_vsx = QPushButton("Requête VSX")
        b_vsx.clicked.connect(self._query_vsx)
        vf.addWidget(b_vsx)
        self.vsx_status = QLabel("—")
        self.vsx_status.setStyleSheet(muted_label_qss())
        vf.addWidget(self.vsx_status)
        self.var_list = QListWidget()
        self.var_list.currentRowChanged.connect(self._on_variable_selected)
        vf.addWidget(self.var_list, 1)
        self.var_detail = QPlainTextEdit()
        self.var_detail.setReadOnly(True)
        self.var_detail.setMaximumHeight(120)
        vf.addWidget(self.var_detail)
        ll.addWidget(vsx_g, 1)

        phot_g = QGroupBox("3. Photométrie")
        pf = QFormLayout(phot_g)
        self.star_name = QLineEdit()
        self.ref_mag = QLineEdit()
        self.filter_combo = QComboBox()
        self.filter_combo.addItems(list(FILTER_CHOICES))
        pf.addRow("Nom (VSX / AAVSO) :", self.star_name)
        pf.addRow("Mag. réf. (Gaia G) :", self.ref_mag)
        pf.addRow("Filtre :", self.filter_combo)
        b_sel = QPushButton("TargetSelector (T1 + comps)")
        b_sel.clicked.connect(self._launch_selector)
        pf.addRow(b_sel)
        b_batch = QPushButton("Batch photométrie série")
        b_batch.clicked.connect(self._launch_batch)
        pf.addRow(b_batch)
        self.phot_status = QLabel("—")
        self.phot_status.setStyleSheet(muted_label_qss())
        pf.addRow(self.phot_status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        pf.addRow(self.progress)
        b_aavso = QPushButton("Exporter CSV AAVSO")
        b_aavso.clicked.connect(self._export_aavso)
        pf.addRow(b_aavso)
        ll.addWidget(phot_g)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        phase_row = QHBoxLayout()
        self.period_edit = QLineEdit()
        self.epoch_edit = QLineEdit()
        phase_row.addWidget(QLabel("P (j)"))
        phase_row.addWidget(self.period_edit)
        phase_row.addWidget(QLabel("T0"))
        phase_row.addWidget(self.epoch_edit)
        b_phase = QPushButton("Courbe de phase")
        b_phase.clicked.connect(self._redraw_phase)
        phase_row.addWidget(b_phase)
        rl.addLayout(phase_row)

        self.plot_lc = pg.PlotWidget(title="Courbe de lumière")
        style_plot_widget(self.plot_lc)
        self.plot_lc.setLabel("bottom", "BJD-TDB")
        self.plot_lc.setLabel("left", "Mag")
        rl.addWidget(self.plot_lc, 1)
        self.plot_phase = pg.PlotWidget(title="Courbe de phase")
        style_plot_widget(self.plot_phase)
        self.plot_phase.setLabel("bottom", "Phase")
        self.plot_phase.setLabel("left", "Mag")
        rl.addWidget(self.plot_phase, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)

    def _browse_directory(self) -> None:
        path = get_existing_directory(self, "Répertoire FITS", str(self.base_dir))
        if not path:
            return
        self.dir_edit.setText(path)
        self.image_dir = Path(path)
        self.fits_files = list_fits_files(self.image_dir)
        self.current_index = 0
        if self.fits_files:
            self.ref_image = str(self.fits_files[0])
            self._update_img_label()
        else:
            self.img_label.setText("Aucun FITS")

    def _update_img_label(self) -> None:
        if not self.fits_files:
            self.img_label.setText("Aucune image")
            return
        p = self.fits_files[self.current_index]
        self.img_label.setText(f"{self.current_index + 1}/{len(self.fits_files)} — {p.name}")

    def _first_image(self) -> None:
        if self.fits_files:
            self.current_index = 0
            self._update_img_label()

    def _last_image(self) -> None:
        if self.fits_files:
            self.current_index = len(self.fits_files) - 1
            self._update_img_label()

    def _prev_image(self) -> None:
        if self.fits_files and self.current_index > 0:
            self.current_index -= 1
            self._update_img_label()

    def _next_image(self) -> None:
        if self.fits_files and self.current_index < len(self.fits_files) - 1:
            self.current_index += 1
            self._update_img_label()

    def _set_current_as_ref(self) -> None:
        if not self.fits_files:
            return
        self.ref_image = str(self.fits_files[self.current_index])
        self.phot_status.setText(f"Réf. : {Path(self.ref_image).name}")

    def _open_fits_viewer(self) -> None:
        if self.image_dir is None or not self.image_dir.is_dir():
            QMessageBox.warning(self, "Visualisation", "Choisissez d'abord un répertoire FITS.")
            return
        if not self.fits_files:
            QMessageBox.warning(self, "Visualisation", "Aucun FITS dans le répertoire.")
            return

        def on_path(path: Path) -> None:
            try:
                resolved = {p.resolve(): i for i, p in enumerate(self.fits_files)}
                idx = resolved.get(path.resolve())
                if idx is not None:
                    self.current_index = idx
                    self._update_img_label()
            except Exception:
                pass

        dlg = FitsImageViewerDialog(
            self.image_dir,
            parent=self,
            on_current_path=on_path,
        )
        if not getattr(dlg, "image_files", None):
            dlg.deleteLater()
            return
        # Synchroniser sur l'image courante du tab
        try:
            if 0 <= self.current_index < len(dlg.image_files):
                dlg._load_image_at(self.current_index)
        except Exception:
            pass
        self._viewer_dialog = dlg
        dlg.show()

    def _current_wcs_and_shape(self):
        if not self.fits_files or fits is None or wcs_from_image_hdu is None:
            return None, None
        path = self.fits_files[self.current_index]
        with fits.open(path) as hdul:
            hdu = hdul[0]
            for h in hdul:
                if getattr(h, "data", None) is not None and getattr(h.data, "ndim", 0) >= 2:
                    hdu = h
                    break
            wcs = wcs_from_image_hdu(hdu)
            shape = np.asarray(hdu.data).shape
            return wcs, shape

    def _query_vsx(self) -> None:
        if not VSX_QUERY_AVAILABLE or query_fov_overlays is None:
            QMessageBox.critical(
                self,
                "VSX",
                "core.vizier_fov_query indisponible (astroquery/cdsclient).",
            )
            return
        if not (CDSCLIENT_AVAILABLE or ASTROQUERY_VIZIER):
            QMessageBox.critical(self, "Catalogues", "Installez astroquery et/ou cdsclient.")
            return
        wcs, shape = self._current_wcs_and_shape()
        if wcs is None:
            QMessageBox.warning(self, "WCS", "Image courante sans WCS valide.")
            return
        self.vsx_status.setText("Requête en cours…")

        def task():
            return query_fov_overlays(
                wcs,
                shape,
                include_exoplanets=False,
                include_galaxies=False,
                include_variables=True,
                include_solar_system=False,
                fov_query="box",
                fov_margin=1.02,
                chip_margin_frac=0.01,
            )

        def done(overlays):
            raw = list(overlays or [])
            filtered = []
            for obj in raw:
                if getattr(obj, "category", "") != "variable":
                    filtered.append(obj)
                    continue
                if _vsx_passes_display_mag_filter(getattr(obj, "details", {}) or {}):
                    filtered.append(obj)
            self._catalog_overlays = filtered
            self.var_list.clear()
            for obj in filtered:
                self.var_list.addItem(f"[VSX] {getattr(obj, 'label', '?')}")
            self.vsx_status.setText(
                f"VSX : {len(filtered)} / {len(raw)} (G < {VSX_DISPLAY_MAG_MAX:.0f} si indiqué)"
            )

        def err(msg: str):
            self.vsx_status.setText(f"Erreur : {msg}")
            QMessageBox.critical(self, "VSX", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _on_variable_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._catalog_overlays):
            self.var_detail.clear()
            return
        obj = self._catalog_overlays[row]
        details = getattr(obj, "details", {}) or {}
        lines = [f"Libellé : {getattr(obj, 'label', '')}"]
        for k in ("Type", "Period", "max", "min", "RAJ2000", "DEJ2000"):
            if k in details:
                lines.append(f"{k} : {details[k]}")
        self.var_detail.setPlainText("\n".join(lines))
        label = str(details.get("Name") or details.get("ID") or getattr(obj, "label", ""))
        if label:
            self.star_name.setText(label)
        period = details.get("Period") or details.get("period") or details.get("Per")
        if period:
            self.period_edit.setText(str(period))

    def _open_aperture_editor(self, fits_path: str | Path, selections: list) -> None:
        """Ouvre ApertureEditorDialog (défauts 8/12/18 déjà dans selections)."""
        if ApertureEditorDialog is None:
            self.current_selections = list(selections)
            self.phot_status.setText(
                f"T1 + {len(self.comp_coords)} comps — ouvertures défaut 8/12/18 "
                "(dialogue ouvertures indisponible)"
            )
            return

        def on_finish(sels: list) -> None:
            self.current_selections = list(sels)
            t1 = next(
                (s for s in sels if str(s.get("label", "")).upper() == "T1"),
                None,
            )
            if t1 is not None and t1.get("coord") is not None:
                self.target_coord = t1.get("coord")
            self.comp_coords = [
                s.get("coord")
                for s in sels
                if str(s.get("label", "")).upper() != "T1" and s.get("coord") is not None
            ]
            n_c = sum(
                1 for s in sels if str(s.get("label", "")).upper() != "T1"
            )
            self.phot_status.setText(
                f"T1 + {n_c} comps — ouvertures réglées ({Path(fits_path).name})"
            )

        dlg = ApertureEditorDialog(
            fits_path,
            list(selections),
            parent=self,
            on_finish=on_finish,
        )
        self._aperture_dialog = dlg
        if dlg.exec() != QDialog.DialogCode.Accepted:
            # Annulation : conserver les défauts 8/12/18 pour permettre le batch
            self.current_selections = list(selections)
            self.phot_status.setText(
                f"T1 + {len(self.comp_coords)} comps — ouvertures défaut 8/12/18"
            )

    def _launch_selector(self) -> None:
        if TargetSelectorDialog is None:
            QMessageBox.warning(self, "SET-UP", "gui_qt.target_selector indisponible.")
            return
        if not self.ref_image:
            self._set_current_as_ref()
        if not self.ref_image:
            QMessageBox.warning(self, "SET-UP", "Choisissez un répertoire FITS.")
            return

        pending: dict[str, Any] = {}

        def on_done(fits_path, target_data, comps_list):
            if isinstance(target_data, dict):
                t1 = target_data["coord"]
                if target_data.get("mag") is not None:
                    self.target_mag = float(target_data["mag"])
                    self.ref_mag.setText(f"{self.target_mag:.3f}")
            else:
                t1 = target_data
            self.target_coord = t1
            self.comp_coords = list(comps_list or [])
            self.ref_image = str(fits_path)
            sels = []
            if t1 is not None:
                sels.append({"label": "T1", "coord": t1, "r_ap": 8.0, "r_in": 12.0, "r_out": 18.0})
            for i, c in enumerate(self.comp_coords):
                coord = c["coord"] if isinstance(c, dict) else c
                sels.append(
                    {"label": f"C{i+1}", "coord": coord, "r_ap": 8.0, "r_in": 12.0, "r_out": 18.0}
                )
            pending["fits_path"] = fits_path
            pending["sels"] = sels
            self.phot_status.setText(
                f"T1 + {len(self.comp_coords)} comps — réglage des ouvertures…"
            )

        dlg = TargetSelectorDialog(
            self.ref_image,
            parent=self,
            on_selection_done=on_done,
            max_comps=10,
        )
        if getattr(dlg, "_abort_init", False):
            dlg.deleteLater()
            return
        self._setup_dialog = dlg
        accepted = dlg.exec()
        # Après fermeture TargetSelector → ApertureEditorDialog (défauts 8/12/18)
        if accepted and pending.get("sels"):
            self._open_aperture_editor(pending["fits_path"], pending["sels"])

    def _launch_batch(self) -> None:
        if self.pipeline is None:
            QMessageBox.critical(self, "Batch", "PhotometryPipeline indisponible.")
            return
        if not self.current_selections or not self.image_dir:
            QMessageBox.warning(self, "Batch", "Faites le TargetSelector et choisissez un dossier.")
            return
        if not self.ref_image:
            self._set_current_as_ref()
        folder = str(self.image_dir)
        target = self.target_coord
        comps = list(self.comp_coords)
        ref = self.ref_image
        selections = list(self.current_selections)
        pipeline = self.pipeline
        self.phot_status.setText("Photométrie en cours…")
        self.progress.setValue(0)

        def task():
            pipeline.process_photometry_series(
                folder=folder,
                target_coord=target,
                comps=comps,
                ref_image=ref,
                selections=selections,
            )
            res = Path(folder) / "photometrie" / "results.csv"
            return res if res.exists() else None

        def done(res):
            self.progress.setValue(100)
            if res:
                self.results_csv = Path(res)
                self.phot_status.setText(f"Terminé — {self.results_csv.name}")
                self._plot_lightcurve()
                QMessageBox.information(self, "Photométrie", f"Résultats : {self.results_csv}")
            else:
                self.phot_status.setText("Aucun résultat")
                QMessageBox.warning(self, "Photométrie", "Aucun results.csv produit.")

        def err(msg: str):
            self.phot_status.setText(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _get_ref_mag(self) -> float:
        try:
            return float(self.ref_mag.text().strip().replace(",", "."))
        except (TypeError, ValueError):
            if self.target_mag is not None:
                return float(self.target_mag)
            raise ValueError("Indiquez la magnitude de référence (Gaia G).")

    def _build_lc_df(self):
        if not AAVSO_AVAILABLE or build_lightcurve_table is None:
            raise RuntimeError("variable_star_aavso_export indisponible.")
        if not self.results_csv or not self.results_csv.exists():
            raise FileNotFoundError("Lancez d'abord la photométrie série.")
        if self.target_coord is None:
            raise ValueError("Cible T1 manquante.")
        ref_mag = self._get_ref_mag()
        self.lc_df = build_lightcurve_table(
            self.results_csv,
            self.image_dir or self.results_csv.parent,
            self.target_coord,
            ref_mag,
            fits_files=self.fits_files or None,
        )
        return self.lc_df

    def _plot_lightcurve(self) -> None:
        try:
            df = self._build_lc_df()
        except Exception as exc:
            logger.warning("LC : %s", exc)
            return
        time_col = "BJD_TDB" if "BJD_TDB" in df.columns else ("DATE" if "DATE" in df.columns else None)
        if time_col is None or "MAG" not in df.columns:
            return
        x = df[time_col].values.astype(float)
        y = df["MAG"].values.astype(float)
        self.plot_lc.clear()
        self.plot_lc.plot(
            x,
            y,
            pen=None,
            symbol="o",
            symbolSize=6,
            symbolBrush=pg.mkBrush(224, 160, 58, 180),
        )
        self.plot_lc.invertY(True)

    def _redraw_phase(self) -> None:
        if not AAVSO_AVAILABLE or compute_phases is None:
            QMessageBox.warning(self, "Phase", "compute_phases indisponible.")
            return
        try:
            if self.lc_df is None:
                self._build_lc_df()
            df = self.lc_df
            period = float(self.period_edit.text().replace(",", "."))
            epoch = float(self.epoch_edit.text().replace(",", "."))
        except Exception as exc:
            QMessageBox.critical(self, "Phase", str(exc))
            return
        time_col = "BJD_TDB" if "BJD_TDB" in df.columns else "DATE"
        phases = compute_phases(df[time_col].values, period, epoch)
        self.plot_phase.clear()
        self.plot_phase.plot(
            phases,
            df["MAG"].values.astype(float),
            pen=None,
            symbol="o",
            symbolSize=6,
            symbolBrush=pg.mkBrush(224, 160, 58, 180),
        )
        self.plot_phase.invertY(True)

    def _export_aavso(self) -> None:
        if not AAVSO_AVAILABLE or export_aavso_extended_format is None:
            QMessageBox.critical(self, "Export", "export AAVSO indisponible.")
            return
        try:
            if self.lc_df is None:
                self._build_lc_df()
        except Exception as exc:
            QMessageBox.critical(self, "Export", str(exc))
            return
        star = self.star_name.text().strip() or "STAR"
        path = get_save_file_name(
            self,
            "Exporter AAVSO Extended",
            directory=str(self.image_dir or self.base_dir),
            filter="CSV (*.csv);;Texte (*.txt)",
        )
        if not path:
            return
        try:
            import config

            equip = getattr(config, "EQUIPMENT_OBSERVATION", {})
            delim = equip.get("delim", ",")
            delim_tag = "tab" if delim == "tab" else (delim if delim in (",", ";", "|") else ",")
            export_aavso_extended_format(
                self.lc_df,
                Path(path),
                star_name=star,
                filt=self.filter_combo.currentText().strip() or "V",
                delim=delim_tag,
            )
            QMessageBox.information(self, "Export AAVSO", f"Fichier enregistré :\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export", str(exc))
