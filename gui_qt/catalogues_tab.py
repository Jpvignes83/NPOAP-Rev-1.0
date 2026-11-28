# -*- coding: utf-8 -*-
"""Catalogues Qt (phase 6c2) — Vizier, Gaia DR3 paramétrique, MAST, édition FITS, TESS LcTools."""

from __future__ import annotations

import concurrent.futures
import logging
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import (
    get_existing_directory,
    get_open_file_name,
    get_open_file_names,
    get_save_file_name,
)
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import DANGER, muted_label_qss

logger = logging.getLogger(__name__)

try:
    from core.catalog_extractor import POPULAR_CATALOGS, CatalogExtractor

    EXTRACTOR_AVAILABLE = True
except Exception as e:
    POPULAR_CATALOGS = {}
    CatalogExtractor = None  # type: ignore[misc, assignment]
    EXTRACTOR_AVAILABLE = False
    logger.warning("catalog_extractor indisponible : %s", e)

try:
    from astropy.coordinates import SkyCoord
    import astropy.units as u
    from astropy.io import fits
    from astropy.table import Table, vstack
    import numpy as np

    ASTROPY_AVAILABLE = True
except Exception:
    SkyCoord = None  # type: ignore[misc, assignment]
    u = None  # type: ignore[misc, assignment]
    fits = None  # type: ignore[misc, assignment]
    Table = None  # type: ignore[misc, assignment]
    vstack = None  # type: ignore[misc, assignment]
    np = None  # type: ignore[misc, assignment]
    ASTROPY_AVAILABLE = False

try:
    from astroquery.mast import Observations, Catalogs

    MAST_AVAILABLE = True
except Exception:
    Observations = None  # type: ignore[misc, assignment]
    Catalogs = None  # type: ignore[misc, assignment]
    MAST_AVAILABLE = False

try:
    import lightkurve as lk

    LIGHTKURVE_AVAILABLE = True
except Exception:
    lk = None  # type: ignore[misc, assignment]
    LIGHTKURVE_AVAILABLE = False


def _npoap_project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _tess_lc_fits_script() -> Path:
    return _npoap_project_root() / "scripts" / "tess_lc_fits_to_txt.py"


class CataloguesTab(QWidget):
    """Onglets : Vizier | Gaia DR3 | MAST | Édition FITS | TESS."""

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        self.output_dir = self.base_dir / "catalogues"
        self.extractor: Any = None
        self._worker_refs: list = []
        self.fits_merge_paths: list[str] = []
        if EXTRACTOR_AVAILABLE and CatalogExtractor is not None:
            try:
                self.extractor = CatalogExtractor(output_dir=self.output_dir)
            except Exception as exc:
                logger.warning("CatalogExtractor : %s", exc)
        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        add_manual_help_header(root, "onglet-catalogues", self)

        title = QLabel("Catalogues — Vizier, Gaia DR3, MAST / TESS")
        title.setStyleSheet("font-size: 14px; font-weight: 600;")
        root.addWidget(title)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(180)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_vizier_page(), "Vizier")
        self.tabs.addTab(self._build_gaia_page(), "Gaia DR3")
        self.tabs.addTab(self._build_mast_page(), "MAST")
        self.tabs.addTab(self._build_fits_edit_page(), "Édition FITS")
        self.tabs.addTab(self._build_tess_page(), "TESS")
        root.addWidget(self.tabs, 1)
        root.addWidget(self.log)

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(inner)
        return scroll

    def _log(self, msg: str) -> None:
        if getattr(self, "log", None) is not None:
            self.log.appendPlainText(msg)

    # ============================== Vizier ==============================
    def _build_vizier_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)

        if not EXTRACTOR_AVAILABLE:
            warn = QLabel("core.catalog_extractor indisponible (astroquery ?).")
            warn.setStyleSheet(f"color: {DANGER};")
            layout.addWidget(warn)

        viz = QGroupBox("Extraction Vizier (région circulaire)")
        vf = QFormLayout(viz)

        self.catalog = QComboBox()
        vizier_names = [
            name for name, info in POPULAR_CATALOGS.items() if info.get("vizier_id")
        ]
        if not vizier_names:
            vizier_names = list(POPULAR_CATALOGS.keys()) or ["Gaia DR3"]
        self.catalog.addItems(vizier_names)
        self.catalog.currentTextChanged.connect(self._on_catalog_changed)
        vf.addRow("Catalogue :", self.catalog)

        self.catalog_desc = QLabel("")
        self.catalog_desc.setWordWrap(True)
        self.catalog_desc.setStyleSheet(muted_label_qss())
        vf.addRow(self.catalog_desc)

        self.ra = QLineEdit()
        self.dec = QLineEdit()
        self.radius = QLineEdit("0.1")
        vf.addRow("RA (h m s ou °) :", self.ra)
        vf.addRow("Dec (° ou ±d m s) :", self.dec)
        vf.addRow("Rayon (°) :", self.radius)

        self.mag_min = QLineEdit()
        self.mag_max = QLineEdit()
        vf.addRow("Mag. min (optionnel) :", self.mag_min)
        vf.addRow("Mag. max (plus brillant, optionnel) :", self.mag_max)

        self.out_format = QComboBox()
        self.out_format.addItems(["csv", "csv.gz", "fits", "votable"])
        vf.addRow("Format :", self.out_format)

        out_row = QHBoxLayout()
        self.out_dir = QLineEdit(str(self.output_dir))
        out_row.addWidget(self.out_dir, 1)
        b_out = QPushButton("Dossier…")
        b_out.clicked.connect(self._browse_output)
        out_row.addWidget(b_out)
        ow = QWidget()
        ow.setLayout(out_row)
        vf.addRow("Répertoire sortie :", ow)

        b_run = QPushButton("Extraire (Vizier)")
        b_run.clicked.connect(self._run_extract)
        vf.addRow(b_run)
        layout.addWidget(viz)
        layout.addStretch(1)
        self._on_catalog_changed(self.catalog.currentText())
        return page

    def _on_catalog_changed(self, name: str) -> None:
        info = POPULAR_CATALOGS.get(name) or {}
        desc = info.get("description", "")
        vid = info.get("vizier_id")
        if vid:
            self.catalog_desc.setText(f"{desc}\nVizieR : {vid}")
        else:
            self.catalog_desc.setText(
                f"{desc}\nNon disponible via Vizier — URL : {info.get('url', 'N/A')}"
            )

    def _browse_output(self) -> None:
        path = get_existing_directory(self, "Répertoire de sortie", self.out_dir.text())
        if path:
            self.out_dir.setText(path)

    def _parse_center(self):
        if not ASTROPY_AVAILABLE:
            raise RuntimeError("astropy indisponible")
        ra_str = self.ra.text().strip()
        dec_str = self.dec.text().strip()
        if not ra_str or not dec_str:
            raise ValueError("RA et Dec requis")
        try:
            return SkyCoord(ra_str, dec_str, unit=(u.hourangle, u.deg))
        except Exception:
            return SkyCoord(ra=float(ra_str) * u.deg, dec=float(dec_str) * u.deg)

    def _run_extract(self) -> None:
        if not EXTRACTOR_AVAILABLE or CatalogExtractor is None:
            QMessageBox.critical(self, "Catalogues", "CatalogExtractor indisponible.")
            return
        catalog_name = self.catalog.currentText()
        info = POPULAR_CATALOGS.get(catalog_name) or {}
        if not info.get("vizier_id"):
            QMessageBox.warning(
                self,
                "Catalogue",
                f"« {catalog_name} » n'est pas disponible via Vizier.\n"
                f"URL : {info.get('url', 'N/A')}",
            )
            return
        try:
            center = self._parse_center()
            radius = float(self.radius.text().strip()) * u.deg
        except Exception as exc:
            QMessageBox.critical(self, "Paramètres", str(exc))
            return

        mag_min = mag_max = None
        try:
            if self.mag_min.text().strip():
                mag_min = float(self.mag_min.text().strip())
            if self.mag_max.text().strip():
                mag_max = float(self.mag_max.text().strip())
        except ValueError:
            QMessageBox.critical(self, "Magnitude", "Magnitudes invalides.")
            return

        out_dir = Path(self.out_dir.text().strip() or str(self.output_dir))
        out_dir.mkdir(parents=True, exist_ok=True)
        fmt = self.out_format.currentText()
        mag_col = info.get("mag_column")

        self._log(f"📍 Centre : {center}")
        self._log(f"📏 Rayon : {radius}")
        self._log(f"📚 Catalogue : {catalog_name}")

        def task():
            extractor = CatalogExtractor(output_dir=out_dir)
            table = extractor.extract_by_region(
                catalog_name=catalog_name,
                center_coord=center,
                radius=radius,
                mag_limit=mag_max,
                mag_column=mag_col if mag_max is not None else None,
            )
            if mag_min is not None and len(table) > 0 and mag_col and mag_col in table.colnames:
                table = table[table[mag_col] >= mag_min]
            if len(table) == 0:
                return {"n": 0, "path": None}
            try:
                table = extractor.reduce_to_essential_columns(table)
            except Exception:
                pass
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{catalog_name.replace(' ', '_')}_{timestamp}"
            path = extractor.save_table(table, filename, format=fmt)
            return {"n": len(table), "path": str(path), "cols": list(table.colnames)}

        def done(res):
            if not isinstance(res, dict):
                return
            if res.get("n", 0) == 0:
                self._log("⚠️ Aucun résultat trouvé.")
                QMessageBox.information(self, "Vizier", "Aucun résultat.")
                return
            self._log(f"✅ {res['n']} objets extraits")
            self._log(f"💾 {res.get('path')}")
            cols = res.get("cols") or []
            self._log(f"📊 Colonnes : {', '.join(cols[:12])}{'…' if len(cols) > 12 else ''}")
            QMessageBox.information(
                self,
                "Succès",
                f"Extraction terminée !\n{res['n']} objets\n{res.get('path')}",
            )

        def err(msg: str):
            self._log(f"❌ {msg}")
            QMessageBox.critical(self, "Erreur", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    # ============================== Gaia DR3 ==============================
    def _build_gaia_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(4, 4, 4, 4)

        box = QGroupBox("Paramètres extraction catalogue Gaia DR3 (archive ESA)")
        gf = QFormLayout(box)

        self.gaia_mag = QLineEdit("18.0")
        gf.addRow("Magnitude limite G :", self.gaia_mag)

        self.gaia_ra_step = QComboBox()
        self.gaia_ra_step.addItems(["5.0", "10.0", "15.0", "20.0", "30.0", "60.0"])
        self.gaia_ra_step.setCurrentText("20.0")
        gf.addRow("Pas RA (°) :", self.gaia_ra_step)

        dec_row = QHBoxLayout()
        self.gaia_dec_min = QLineEdit()
        self.gaia_dec_max = QLineEdit()
        self.gaia_dec_min.setPlaceholderText("min")
        self.gaia_dec_max.setPlaceholderText("max")
        dec_row.addWidget(QLabel("min"))
        dec_row.addWidget(self.gaia_dec_min)
        dec_row.addWidget(QLabel("max"))
        dec_row.addWidget(self.gaia_dec_max)
        dw = QWidget()
        dw.setLayout(dec_row)
        gf.addRow("Déclinaison (°) :", dw)

        ra_row = QHBoxLayout()
        self.gaia_ra_min_h = QLineEdit()
        self.gaia_ra_max_h = QLineEdit()
        self.gaia_ra_min_h.setPlaceholderText("min (h)")
        self.gaia_ra_max_h.setPlaceholderText("max (h)")
        ra_row.addWidget(QLabel("min h"))
        ra_row.addWidget(self.gaia_ra_min_h)
        ra_row.addWidget(QLabel("max h"))
        ra_row.addWidget(self.gaia_ra_max_h)
        note_ra = QLabel("×15 → degrés")
        note_ra.setStyleSheet(muted_label_qss())
        ra_row.addWidget(note_ra)
        rw = QWidget()
        rw.setLayout(ra_row)
        gf.addRow("Plage RA (optionnel) :", rw)

        hem_row = QHBoxLayout()
        self.gaia_hem_group = QButtonGroup(self)
        self.gaia_hem_north = QRadioButton("Nord")
        self.gaia_hem_south = QRadioButton("Sud")
        self.gaia_hem_both = QRadioButton("Les deux")
        self.gaia_hem_both.setChecked(True)
        for i, btn in enumerate(
            (self.gaia_hem_north, self.gaia_hem_south, self.gaia_hem_both)
        ):
            self.gaia_hem_group.addButton(btn, i)
            hem_row.addWidget(btn)
        hem_row.addStretch(1)
        hw = QWidget()
        hw.setLayout(hem_row)
        gf.addRow("Hémisphère :", hw)

        self.gaia_skip_existing = QCheckBox("Ignorer les fichiers existants")
        self.gaia_skip_existing.setChecked(True)
        gf.addRow(self.gaia_skip_existing)

        self.gaia_combine = QCheckBox("Combiner les fichiers en un catalogue final")
        self.gaia_combine.setChecked(False)
        gf.addRow(self.gaia_combine)

        fmt_row = QHBoxLayout()
        self.gaia_fmt_group = QButtonGroup(self)
        self.gaia_fmt_csv = QRadioButton("CSV")
        self.gaia_fmt_gz = QRadioButton("CSV.GZIP")
        self.gaia_fmt_gz.setChecked(True)
        self.gaia_fmt_group.addButton(self.gaia_fmt_csv)
        self.gaia_fmt_group.addButton(self.gaia_fmt_gz)
        fmt_row.addWidget(self.gaia_fmt_csv)
        fmt_row.addWidget(self.gaia_fmt_gz)
        fmt_row.addStretch(1)
        fw = QWidget()
        fw.setLayout(fmt_row)
        gf.addRow("Format :", fw)

        self.gaia_filter_variables = QCheckBox("Étoiles variables uniquement")
        self.gaia_filter_galaxies = QCheckBox("Galaxies uniquement")
        gf.addRow(self.gaia_filter_variables)
        gf.addRow(self.gaia_filter_galaxies)

        gout = QHBoxLayout()
        self.gaia_out = QLineEdit(str(self.output_dir / "gaia_dr3"))
        gout.addWidget(self.gaia_out, 1)
        b_gout = QPushButton("Dossier…")
        b_gout.clicked.connect(self._browse_gaia_out)
        gout.addWidget(b_gout)
        gow = QWidget()
        gow.setLayout(gout)
        gf.addRow("Répertoire sortie :", gow)

        b_gaia = QPushButton("Télécharger catalogues Gaia DR3")
        b_gaia.clicked.connect(self._run_gaia_download)
        gf.addRow(b_gaia)

        hint = QLabel(
            "Le bulk ESA peut être long. En cas d'échec API, utilisez Vizier (onglet précédent)."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(muted_label_qss())
        gf.addRow(hint)

        layout.addWidget(box)
        layout.addStretch(1)
        return self._wrap_scroll(inner)

    def _browse_gaia_out(self) -> None:
        path = get_existing_directory(self, "Répertoire Gaia DR3", self.gaia_out.text())
        if path:
            self.gaia_out.setText(path)

    def _gaia_hemisphere(self) -> str:
        if self.gaia_hem_north.isChecked():
            return "north"
        if self.gaia_hem_south.isChecked():
            return "south"
        return "both"

    def _gaia_output_format(self) -> str:
        return "csv" if self.gaia_fmt_csv.isChecked() else "csv.gz"

    def _run_gaia_download(self) -> None:
        try:
            from core.gaia_dr3_extractor import GaiaDR3Extractor
        except Exception as exc:
            QMessageBox.information(
                self,
                "Gaia DR3",
                "gaia_dr3_extractor indisponible — utilisez Vizier.\n"
                f"Détail : {exc}",
            )
            return

        try:
            mag_limit = float(self.gaia_mag.text().strip() or "15")
            ra_step_deg = float(self.gaia_ra_step.currentText() or "30")
        except ValueError:
            QMessageBox.critical(self, "Gaia", "Magnitude ou pas RA invalide.")
            return

        ra_min_h = ra_max_h = None
        dec_min = dec_max = None
        try:
            if self.gaia_ra_min_h.text().strip():
                ra_min_h = float(self.gaia_ra_min_h.text().strip())
            if self.gaia_ra_max_h.text().strip():
                ra_max_h = float(self.gaia_ra_max_h.text().strip())
            if self.gaia_dec_min.text().strip():
                dec_min = float(self.gaia_dec_min.text().strip())
            if self.gaia_dec_max.text().strip():
                dec_max = float(self.gaia_dec_max.text().strip())
        except ValueError:
            QMessageBox.critical(self, "Gaia", "Plages RA/Dec invalides.")
            return

        hemisphere = self._gaia_hemisphere()
        skip_existing = self.gaia_skip_existing.isChecked()
        combine_files = self.gaia_combine.isChecked()
        filter_variables = self.gaia_filter_variables.isChecked()
        filter_galaxies = self.gaia_filter_galaxies.isChecked()
        output_format = self._gaia_output_format()
        out = Path(self.gaia_out.text().strip() or str(self.output_dir / "gaia_dr3"))
        out.mkdir(parents=True, exist_ok=True)

        ra_min_deg = ra_min_h * 15.0 if ra_min_h is not None else None
        ra_max_deg = ra_max_h * 15.0 if ra_max_h is not None else None

        self._log(f"📥 Gaia DR3 → {out} (G ≤ {mag_limit}, pas RA {ra_step_deg}°, hémi={hemisphere})")
        if filter_variables:
            self._log("   Filtre : étoiles variables")
        if filter_galaxies:
            self._log("   Filtre : galaxies")
        if filter_variables and filter_galaxies:
            self._log("   ⚠️ Les deux filtres sont activés (peu de résultats possibles)")

        kwargs = dict(
            mag_limit=mag_limit,
            ra_step_deg=ra_step_deg,
            output_format=output_format,
            combine_files=combine_files,
            filter_variables=filter_variables,
            filter_galaxies=filter_galaxies,
            skip_existing=skip_existing,
            ra_min_deg=ra_min_deg,
            ra_max_deg=ra_max_deg,
            dec_min=dec_min,
            dec_max=dec_max,
        )

        def task():
            extractor = GaiaDR3Extractor(output_dir=out)
            if hemisphere == "both":
                results, n_north, n_south = extractor.extract_both_hemispheres(**kwargs)
                return {
                    "mode": "both",
                    "results": results,
                    "n_north": n_north,
                    "n_south": n_south,
                    "n": n_north + n_south,
                }
            files, count = extractor.extract_hemisphere_catalog(
                hemisphere=hemisphere, **kwargs
            )
            return {"mode": hemisphere, "files": files, "n": count}

        def done(res):
            if not isinstance(res, dict):
                return
            if res.get("mode") == "both":
                self._log(
                    f"✅ Gaia DR3 terminé : {res['n']} étoiles "
                    f"(N={res.get('n_north')}, S={res.get('n_south')})"
                )
            else:
                self._log(f"✅ Gaia DR3 terminé : {res.get('n')} étoiles ({res.get('mode')})")
            QMessageBox.information(
                self,
                "Gaia DR3",
                f"Téléchargement terminé.\nÉtoiles : {res.get('n')}",
            )

        def err(msg: str):
            self._log(f"❌ Gaia DR3 : {msg}")
            QMessageBox.critical(self, "Gaia DR3", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    # ============================== MAST ==============================
    def _build_mast_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(4, 4, 4, 4)

        intro = QLabel(
            "Courbes de lumière MAST (lightkurve en priorité, puis astroquery.mast)."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(muted_label_qss())
        layout.addWidget(intro)

        if not MAST_AVAILABLE and not LIGHTKURVE_AVAILABLE:
            warn = QLabel(
                "astroquery.mast et lightkurve indisponibles. "
                "Indiquez quand même un dossier de sortie pour lier Édition FITS / TESS."
            )
            warn.setWordWrap(True)
            warn.setStyleSheet(f"color: {DANGER};")
            layout.addWidget(warn)

        box = QGroupBox("Paramètres MAST")
        form = QFormLayout(box)

        self.mast_target = QLineEdit()
        self.mast_target.setPlaceholderText("ex. TIC 25155310, TOI-700")
        form.addRow("Cible (nom) :", self.mast_target)

        coords = QHBoxLayout()
        self.mast_ra = QLineEdit()
        self.mast_dec = QLineEdit()
        self.mast_ra.setPlaceholderText("RA °")
        self.mast_dec.setPlaceholderText("Dec °")
        coords.addWidget(self.mast_ra)
        coords.addWidget(self.mast_dec)
        cw = QWidget()
        cw.setLayout(coords)
        form.addRow("ou coords (°), optionnel :", cw)

        self.mast_radius = QLineEdit("0.02")
        form.addRow("Rayon (°) :", self.mast_radius)

        self.mast_mission = QComboBox()
        self.mast_mission.addItems(["TESS", "Kepler", "K2", "HST", "JWST", ""])
        self.mast_mission.setCurrentText("TESS")
        form.addRow("Mission :", self.mast_mission)

        pipe = QHBoxLayout()
        self.mast_tess_spoc = QCheckBox("SPOC")
        self.mast_tess_qlp = QCheckBox("QLP")
        self.mast_tess_eleanor = QCheckBox("GSFC-ELEANOR-LITE")
        self.mast_tess_spoc.setChecked(True)
        self.mast_tess_qlp.setChecked(True)
        self.mast_tess_eleanor.setChecked(True)
        pipe.addWidget(self.mast_tess_spoc)
        pipe.addWidget(self.mast_tess_qlp)
        pipe.addWidget(self.mast_tess_eleanor)
        pipe.addStretch(1)
        pw = QWidget()
        pw.setLayout(pipe)
        form.addRow("Préférence produits TESS :", pw)

        self.mast_engine = QComboBox()
        self.mast_engine.addItems(["auto", "lightkurve", "astroquery"])
        form.addRow("Moteur :", self.mast_engine)

        self.mast_max_products = QLineEdit("200")
        form.addRow("Max produits :", self.mast_max_products)

        mout = QHBoxLayout()
        self.mast_out = QLineEdit(str(self.output_dir / "mast_lightcurves"))
        mout.addWidget(self.mast_out, 1)
        b_mout = QPushButton("Dossier…")
        b_mout.clicked.connect(self._browse_mast_out)
        mout.addWidget(b_mout)
        mow = QWidget()
        mow.setLayout(mout)
        form.addRow("Répertoire sortie :", mow)

        flat_note = QLabel(
            "Les FITS sont regroupés à plat dans un sous-dossier (ex. …/TESS), "
            "sans arborescence mastDownload."
        )
        flat_note.setWordWrap(True)
        flat_note.setStyleSheet(muted_label_qss())
        form.addRow(flat_note)

        layout.addWidget(box)

        b_run = QPushButton("Télécharger les courbes de lumière (MAST)")
        b_run.clicked.connect(self._run_mast_download)
        layout.addWidget(b_run)

        self.mast_dialog = QPlainTextEdit()
        self.mast_dialog.setReadOnly(True)
        self.mast_dialog.setPlaceholderText("Dialogue MAST…")
        layout.addWidget(self.mast_dialog, 1)

        self._mast_dialog(
            f"Prêt. lightkurve={LIGHTKURVE_AVAILABLE}, astroquery.mast={MAST_AVAILABLE}"
        )
        return self._wrap_scroll(inner)

    def _browse_mast_out(self) -> None:
        path = get_existing_directory(self, "Répertoire MAST", self.mast_out.text())
        if path:
            self.mast_out.setText(path)

    def _mast_dialog(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        logger.info("[Catalogues][MAST] %s", message)
        if hasattr(self, "mast_dialog") and self.mast_dialog is not None:
            self.mast_dialog.appendPlainText(line)
        self._log(f"[MAST] {message}")

    @staticmethod
    def _normalize_mast_target(raw: str) -> str:
        s = " ".join(str(raw).strip().split())
        if not s:
            return s
        low = s.lower()
        m = re.match(r"^toi[\s-]+(\d+(?:\.\d+)?)$", low)
        if m:
            return f"TOI {m.group(1)}"
        m = re.match(r"^tic[\s-]+(\d+)$", low)
        if m:
            return f"TIC {m.group(1)}"
        if re.match(r"^\d{8,}$", low):
            return f"TIC {low}"
        return s

    @staticmethod
    def _lightkurve_mission_kw(mission: str):
        if mission == "TESS":
            return "TESS"
        if mission == "Kepler":
            return "Kepler"
        if mission == "K2":
            return "K2"
        return None

    @staticmethod
    def _lightkurve_supported_mission(mission: str) -> bool:
        return mission in ("", "TESS", "Kepler", "K2")

    @staticmethod
    def _mast_is_fits_product(path: Path) -> bool:
        if not path.is_file():
            return False
        name = path.name.lower()
        return name.endswith(".fits") or name.endswith(".fits.gz")

    @staticmethod
    def _mast_mission_flat_subdir(mission: str) -> str:
        m = (mission or "").strip().upper()
        if m == "TESS":
            return "TESS"
        if m == "KEPLER":
            return "Kepler"
        if m == "K2":
            return "K2"
        return "MAST"

    def _mast_unique_flat_destination(self, dest_dir: Path, src: Path) -> Path:
        name = src.name
        candidate = dest_dir / name
        if not candidate.exists():
            return candidate
        stem = src.stem
        suffixes = "".join(src.suffixes)
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", src.parent.name)[:48]
        for n in range(2, 100000):
            cand = dest_dir / f"{slug}__{stem}_{n}{suffixes}"
            if not cand.exists():
                return cand
        return dest_dir / f"{slug}__{stem}_overflow{suffixes}"

    def _mast_flatten_fits_to_folder(
        self, source_root: Path, dest_dir: Path, log: Callable[[str], None]
    ) -> int:
        if not source_root.is_dir():
            return 0
        dest_dir.mkdir(parents=True, exist_ok=True)
        moved = 0
        try:
            dest_resolved = dest_dir.resolve()
        except OSError:
            dest_resolved = dest_dir
        move_errors = 0
        for p in sorted(source_root.rglob("*")):
            if not self._mast_is_fits_product(p):
                continue
            try:
                if dest_resolved in p.resolve().parents or p.resolve().parent == dest_resolved:
                    continue
            except OSError:
                pass
            target = self._mast_unique_flat_destination(dest_dir, p)
            try:
                shutil.move(str(p), str(target))
                moved += 1
            except OSError as ex:
                move_errors += 1
                log(f"Aplatissement: impossible de déplacer {p.name}: {ex}")
        if move_errors == 0:
            shutil.rmtree(source_root, ignore_errors=True)
        else:
            log(f"Aplatissement partiel : staging conservé : {source_root}")
        log(f"Aplatissement: {moved} fichier(s) FITS → {dest_dir}")
        return moved

    @staticmethod
    def _mast_reset_staging_dir(staging_dir: Path) -> None:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        staging_dir.mkdir(parents=True, exist_ok=True)

    def _mast_tess_authors(self) -> list[str] | None:
        authors: list[str] = []
        if self.mast_tess_spoc.isChecked():
            authors.append("SPOC")
        if self.mast_tess_qlp.isChecked():
            authors.append("QLP")
        if self.mast_tess_eleanor.isChecked():
            authors.append("GSFC-ELEANOR-LITE")
        return authors or None

    @staticmethod
    def _call_with_timeout(func, timeout_s: int, step_name: str, *args, **kwargs):
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = executor.submit(func, *args, **kwargs)
        try:
            return future.result(timeout=timeout_s)
        except concurrent.futures.TimeoutError:
            future.cancel()
            executor.shutdown(wait=False, cancel_futures=True)
            raise TimeoutError(f"Timeout sur l'étape '{step_name}' après {timeout_s}s.") from None
        finally:
            if not future.cancelled():
                executor.shutdown(wait=False, cancel_futures=True)

    def _lightkurve_download_chunk(
        self,
        search,
        output_dir: Path,
        n_rows: int,
        log_prefix: str,
        log: Callable[[str], None],
    ) -> list:
        results: list = []
        if search is None or n_rows <= 0:
            return results
        failed = 0
        log(f"{log_prefix} téléchargement itératif ({n_rows} entrée(s))")
        for i in range(n_rows):
            one = search[i : i + 1]
            try:
                if hasattr(one, "download_all"):
                    results.append(one.download_all(download_dir=str(output_dir)))
                else:
                    results.append(one.download(download_dir=str(output_dir)))
            except Exception as ex:
                failed += 1
                results.append(None)
                log(f"{log_prefix} entrée {i + 1}/{n_rows} ignorée ({ex})")
        log(f"{log_prefix} fin chunk, échecs ignorés={failed}")
        return results

    def _download_with_lightkurve(
        self,
        target_norm: str,
        mission: str,
        output_dir: Path,
        max_products: int,
        search_timeout_s: int,
        download_timeout_s: int,
        log: Callable[[str], None],
        tess_authors: list[str] | None = None,
    ) -> bool:
        if not LIGHTKURVE_AVAILABLE or lk is None:
            return False
        m_kw = self._lightkurve_mission_kw(mission)
        use_per_author = mission == "TESS" and bool(tess_authors)

        def do_download():
            if use_per_author and tess_authors:
                all_results: list = []
                rem = max_products if max_products > 0 else 10**9
                for auth in tess_authors:
                    if rem <= 0:
                        break

                    def do_search(author=auth):
                        return lk.search_lightcurve(target_norm, mission=m_kw, author=author)

                    log(
                        f"lightkurve.search_lightcurve('{target_norm}', mission={m_kw!r}, author={auth!r})…"
                    )
                    try:
                        search = self._call_with_timeout(
                            do_search, search_timeout_s, f"lightkurve_search_{auth}"
                        )
                    except Exception as ex:
                        log(f"lightkurve author={auth}: échec ({ex})")
                        continue
                    if search is None or len(search) == 0:
                        log(f"lightkurve author={auth}: 0 résultat.")
                        continue
                    log(f"lightkurve author={auth}: {len(search)} jeu(x).")
                    n = min(len(search), rem)
                    chunk = self._lightkurve_download_chunk(
                        search, output_dir, n, f"lightkurve[{auth}]", log
                    )
                    all_results.extend(chunk)
                    rem -= n
                return all_results

            def do_search():
                return lk.search_lightcurve(target_norm, mission=m_kw)

            log(f"lightkurve.search_lightcurve('{target_norm}', mission={m_kw!r})…")
            search = self._call_with_timeout(
                do_search, search_timeout_s, "lightkurve_search_lightcurve"
            )
            if search is None or len(search) == 0:
                log("lightkurve: 0 résultat.")
                return []
            log(f"lightkurve: {len(search)} jeu(x).")
            n = min(len(search), max_products) if max_products > 0 else len(search)
            return self._lightkurve_download_chunk(search, output_dir, n, "lightkurve", log)

        log(f"lightkurve: téléchargement vers {output_dir}…")
        downloaded_results = self._call_with_timeout(
            do_download, download_timeout_s, "lightkurve_download"
        )
        success_count = sum(1 for r in (downloaded_results or []) if r is not None)
        if success_count == 0:
            log("lightkurve: aucune entrée valide.")
            return False
        log(f"lightkurve: entrées valides={success_count}")
        return True

    def _download_with_lightkurve_coords(
        self,
        coord: SkyCoord,
        radius_deg: float,
        mission: str,
        output_dir: Path,
        max_products: int,
        search_timeout_s: int,
        download_timeout_s: int,
        log: Callable[[str], None],
        tess_authors: list[str] | None = None,
    ) -> bool:
        if not LIGHTKURVE_AVAILABLE or lk is None:
            return False
        m_kw = self._lightkurve_mission_kw(mission)
        rad = float(radius_deg) * u.deg
        use_per_author = mission == "TESS" and bool(tess_authors)

        def do_download():
            if use_per_author and tess_authors:
                all_results: list = []
                rem = max_products if max_products > 0 else 10**9
                for auth in tess_authors:
                    if rem <= 0:
                        break

                    def do_search(author=auth):
                        return lk.search_lightcurve(coord, radius=rad, mission=m_kw, author=author)

                    log(
                        f"lightkurve.search_lightcurve(SkyCoord, r={radius_deg}°, "
                        f"mission={m_kw!r}, author={auth!r})…"
                    )
                    try:
                        search = self._call_with_timeout(
                            do_search, search_timeout_s, f"lightkurve_search_coords_{auth}"
                        )
                    except Exception as ex:
                        log(f"lightkurve (coords) author={auth}: échec ({ex})")
                        continue
                    if search is None or len(search) == 0:
                        log(f"lightkurve (coords) author={auth}: 0 résultat.")
                        continue
                    n = min(len(search), rem)
                    chunk = self._lightkurve_download_chunk(
                        search, output_dir, n, f"lightkurve(coords)[{auth}]", log
                    )
                    all_results.extend(chunk)
                    rem -= n
                return all_results

            def do_search():
                return lk.search_lightcurve(coord, radius=rad, mission=m_kw)

            log(f"lightkurve.search_lightcurve(SkyCoord, r={radius_deg}°, mission={m_kw!r})…")
            search = self._call_with_timeout(
                do_search, search_timeout_s, "lightkurve_search_coords"
            )
            if search is None or len(search) == 0:
                log("lightkurve (coords): 0 résultat.")
                return []
            n = min(len(search), max_products) if max_products > 0 else len(search)
            return self._lightkurve_download_chunk(
                search, output_dir, n, "lightkurve(coords)", log
            )

        downloaded_results = self._call_with_timeout(
            do_download, download_timeout_s, "lightkurve_download_coords"
        )
        success_count = sum(1 for r in (downloaded_results or []) if r is not None)
        if success_count == 0:
            log("lightkurve (coords): aucune entrée valide.")
            return False
        log(f"lightkurve (coords): entrées valides={success_count}")
        return True

    def _tic_resolve_to_skycoord(
        self, target_norm: str, radius_deg: float, query_timeout_s: int, log: Callable[[str], None]
    ):
        if Catalogs is None or not ASTROPY_AVAILABLE:
            return None
        tic_query = target_norm
        if re.match(r"^\d{8,}$", target_norm.strip()):
            tic_query = f"TIC {target_norm.strip()}"
        log(f"Catalogs.query_object('{tic_query}', catalog='TIC')…")
        tic_table = self._call_with_timeout(
            lambda: Catalogs.query_object(tic_query, catalog="TIC", radius=f"{radius_deg} deg"),
            query_timeout_s,
            "Catalogs.query_object(TIC)",
        )
        if tic_table is None or len(tic_table) == 0:
            log("TIC: aucune ligne catalogue.")
            return None
        row = tic_table[0]
        ra_col = "ra" if "ra" in tic_table.colnames else ("RA" if "RA" in tic_table.colnames else None)
        dec_col = "dec" if "dec" in tic_table.colnames else ("DEC" if "DEC" in tic_table.colnames else None)
        if not ra_col or not dec_col:
            return None
        ra_v = row[ra_col]
        dec_v = row[dec_col]
        if hasattr(ra_v, "value"):
            ra_v = ra_v.value
        if hasattr(dec_v, "value"):
            dec_v = dec_v.value
        coord = SkyCoord(ra=float(ra_v) * u.deg, dec=float(dec_v) * u.deg)
        log(f"TIC résolu → RA={float(ra_v):.6f}°, Dec={float(dec_v):.6f}°")
        return coord

    def _parse_mast_manual_coords(self) -> Optional[Any]:
        ra_s = self.mast_ra.text().strip()
        dec_s = self.mast_dec.text().strip()
        if not ra_s and not dec_s:
            return None
        if not ra_s or not dec_s:
            raise ValueError("RA et Dec manuels requis ensemble.")
        if not ASTROPY_AVAILABLE:
            raise RuntimeError("astropy indisponible pour les coordonnées.")
        return SkyCoord(ra=float(ra_s) * u.deg, dec=float(dec_s) * u.deg)

    def _run_mast_download(self) -> None:
        if not MAST_AVAILABLE and not LIGHTKURVE_AVAILABLE:
            QMessageBox.critical(
                self,
                "MAST",
                "Ni lightkurve ni astroquery.mast ne sont disponibles.",
            )
            return

        target_raw = self.mast_target.text().strip()
        try:
            manual_coord = self._parse_mast_manual_coords()
        except Exception as exc:
            QMessageBox.critical(self, "MAST", str(exc))
            return

        if not target_raw and manual_coord is None:
            QMessageBox.warning(self, "MAST", "Saisissez une cible ou des coordonnées.")
            return

        try:
            radius_deg = float(self.mast_radius.text().strip() or "0.02")
        except ValueError:
            radius_deg = 0.02
        try:
            max_products = int(self.mast_max_products.text().strip() or "200")
        except ValueError:
            max_products = 200

        mission = self.mast_mission.currentText().strip()
        engine = self.mast_engine.currentText().strip().lower() or "auto"
        output_dir = Path(self.mast_out.text().strip() or str(self.output_dir / "mast_lightcurves"))
        output_dir.mkdir(parents=True, exist_ok=True)
        flat_sub = self._mast_mission_flat_subdir(mission)
        dest_flat = output_dir / flat_sub
        tess_authors = self._mast_tess_authors() if mission == "TESS" else None
        target = self._normalize_mast_target(target_raw) if target_raw else ""

        self._mast_dialog("Nouvelle session de requête démarrée.")
        self._mast_dialog(
            f"moteur={engine}, mission={mission or 'ALL'}, lightkurve={LIGHTKURVE_AVAILABLE}"
        )

        def task():
            logs: list[str] = []

            def log(msg: str) -> None:
                logs.append(msg)

            staging_dir = output_dir / ".mast_staging"
            self._mast_reset_staging_dir(staging_dir)
            before_fits = {
                p.resolve()
                for p in output_dir.rglob("*")
                if p.is_file() and self._mast_is_fits_product(p)
            }
            query_timeout_s = 120
            lk_search_timeout_s = 300

            ok = False
            lightkurve_attempted = False

            # --- lightkurve ---
            if engine == "lightkurve" and not LIGHTKURVE_AVAILABLE:
                raise RuntimeError("lightkurve manquant (pip install lightkurve).")

            if (
                engine in ("auto", "lightkurve")
                and LIGHTKURVE_AVAILABLE
                and self._lightkurve_supported_mission(mission)
            ):
                lightkurve_attempted = True
                coord = manual_coord
                if coord is None and target and ("tic" in target.lower() or re.match(r"^\d{8,}$", target.strip())):
                    try:
                        coord = self._tic_resolve_to_skycoord(
                            target, radius_deg, query_timeout_s, log
                        )
                    except Exception as ex:
                        log(f"Résolution TIC: {ex}")

                if coord is not None:
                    try:
                        ok = self._download_with_lightkurve_coords(
                            coord,
                            radius_deg,
                            mission,
                            staging_dir,
                            max_products,
                            search_timeout_s=lk_search_timeout_s,
                            download_timeout_s=600,
                            log=log,
                            tess_authors=tess_authors,
                        )
                    except Exception as ex:
                        log(f"lightkurve (coords): {ex}")
                        if engine == "lightkurve":
                            raise

                if not ok and target:
                    try:
                        ok = self._download_with_lightkurve(
                            target,
                            mission,
                            staging_dir,
                            max_products,
                            search_timeout_s=lk_search_timeout_s,
                            download_timeout_s=600,
                            log=log,
                            tess_authors=tess_authors,
                        )
                    except Exception as ex:
                        log(f"lightkurve (nom): {ex}")
                        if engine == "lightkurve":
                            raise

                if ok:
                    self._mast_flatten_fits_to_folder(staging_dir, dest_flat, log)
                    after_fits = {
                        p.resolve()
                        for p in output_dir.rglob("*")
                        if p.is_file() and self._mast_is_fits_product(p)
                    }
                    new_fits = after_fits - before_fits
                    return {
                        "engine": "lightkurve",
                        "ok": True,
                        "dest": str(dest_flat),
                        "new_fits": len(new_fits),
                        "total_fits": len(after_fits),
                        "logs": logs,
                        "target": target or str(coord),
                    }

            if engine == "lightkurve":
                shutil.rmtree(staging_dir, ignore_errors=True)
                return {
                    "engine": "lightkurve",
                    "ok": False,
                    "logs": logs,
                    "target": target,
                }

            if (
                engine == "auto"
                and lightkurve_attempted
                and self._lightkurve_supported_mission(mission)
            ):
                shutil.rmtree(staging_dir, ignore_errors=True)
                return {
                    "engine": "auto",
                    "ok": False,
                    "skip_portal": True,
                    "logs": logs,
                    "target": target,
                }

            # --- astroquery Observations ---
            if not MAST_AVAILABLE or Observations is None:
                raise RuntimeError("astroquery.mast indisponible.")

            self._mast_reset_staging_dir(staging_dir)
            log(f"Recherche MAST (astroquery) pour : {target or 'coords'}")
            observations = None
            if manual_coord is not None:
                log("Observations.query_region(coords)…")
                observations = self._call_with_timeout(
                    lambda: Observations.query_region(
                        manual_coord, radius=f"{radius_deg} deg"
                    ),
                    query_timeout_s,
                    "query_region",
                )
            if (observations is None or len(observations) == 0) and target:
                log("Observations.query_object(…)…")
                observations = self._call_with_timeout(
                    Observations.query_object,
                    query_timeout_s,
                    "query_object",
                    target,
                    radius=f"{radius_deg} deg",
                )
            if observations is None or len(observations) == 0:
                return {"engine": "astroquery", "ok": False, "logs": logs, "empty": True}

            if mission and "obs_collection" in observations.colnames:
                before = len(observations)
                observations = observations[observations["obs_collection"] == mission]
                log(f"Filtre mission '{mission}': {before} → {len(observations)}")
            if len(observations) == 0:
                return {"engine": "astroquery", "ok": False, "logs": logs, "empty": True}

            products = self._call_with_timeout(
                Observations.get_product_list,
                120,
                "get_product_list",
                observations,
            )
            if products is None or len(products) == 0:
                return {"engine": "astroquery", "ok": False, "logs": logs, "empty": True}

            filtered = Observations.filter_products(
                products,
                productType=["SCIENCE"],
                extension=["fits", "fits.gz"],
            )
            if filtered is None or len(filtered) == 0:
                return {"engine": "astroquery", "ok": False, "logs": logs, "empty": True}

            if "dataproduct_type" in filtered.colnames:
                timeseries = filtered[filtered["dataproduct_type"] == "timeseries"]
                if len(timeseries) > 0:
                    filtered = timeseries
            if max_products > 0 and len(filtered) > max_products:
                filtered = filtered[:max_products]

            log(f"Téléchargement de {len(filtered)} produit(s)…")
            manifest = self._call_with_timeout(
                Observations.download_products,
                900,
                "download_products",
                filtered,
                download_dir=str(staging_dir),
                cache=True,
            )
            downloaded = 0
            if manifest is not None and "Status" in manifest.colnames:
                downloaded = sum(1 for s in manifest["Status"] if str(s).upper() == "COMPLETE")
            self._mast_flatten_fits_to_folder(staging_dir, dest_flat, log)
            after_fits = {
                p.resolve()
                for p in output_dir.rglob("*")
                if p.is_file() and self._mast_is_fits_product(p)
            }
            new_fits = after_fits - before_fits
            return {
                "engine": "astroquery",
                "ok": True,
                "dest": str(dest_flat),
                "downloaded": downloaded,
                "requested": len(filtered),
                "new_fits": len(new_fits),
                "total_fits": len(after_fits),
                "logs": logs,
                "target": target or "coords",
            }

        def done(res):
            if not isinstance(res, dict):
                return
            for line in res.get("logs") or []:
                self._mast_dialog(line)
            if res.get("ok"):
                self._mast_dialog(
                    f"✅ Terminé ({res.get('engine')}) → {res.get('dest')} "
                    f"(nouveaux FITS={res.get('new_fits')})"
                )
                QMessageBox.information(
                    self,
                    "MAST",
                    f"Téléchargement terminé ({res.get('engine')}).\n"
                    f"Cible : {res.get('target')}\n"
                    f"Nouveaux FITS : {res.get('new_fits')}\n"
                    f"Dossier :\n{res.get('dest')}",
                )
                return
            if res.get("skip_portal"):
                QMessageBox.warning(
                    self,
                    "MAST — lightkurve sans résultat",
                    "lightkurve n'a pas abouti. En mode auto, le Portal astroquery "
                    "n'est pas relancé automatiquement.\n"
                    "Essayez le moteur « astroquery », un autre réseau, ou un téléchargement manuel.",
                )
                return
            if res.get("empty"):
                QMessageBox.warning(self, "MAST", "Aucun produit trouvé.")
                return
            QMessageBox.warning(self, "MAST", "Aucune courbe téléchargée.")

        def err(msg: str):
            self._mast_dialog(f"❌ {msg}")
            QMessageBox.critical(self, "MAST", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    # ============================== Édition FITS ==============================
    def _build_fits_edit_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(4, 4, 4, 4)

        head = QLabel("Édition FITS : nettoyage des colonnes + fusion multi-fichiers")
        head.setStyleSheet("font-weight: 600;")
        layout.addWidget(head)

        if not ASTROPY_AVAILABLE:
            warn = QLabel("astropy indisponible — édition FITS désactivée.")
            warn.setStyleSheet(f"color: {DANGER};")
            layout.addWidget(warn)

        clean = QGroupBox(
            "1 — Nettoyer un FITS (TIME, PDCSAP_FLUX, PDCSAP_FLUX_ERROR)"
        )
        cf = QFormLayout(clean)

        in_row = QHBoxLayout()
        self.fits_clean_input = QLineEdit()
        in_row.addWidget(self.fits_clean_input, 1)
        b_in = QPushButton("Parcourir…")
        b_in.clicked.connect(self._browse_fits_clean_input)
        in_row.addWidget(b_in)
        b_mast = QPushButton("MAST")
        b_mast.clicked.connect(self._browse_fits_clean_from_mast)
        in_row.addWidget(b_mast)
        iw = QWidget()
        iw.setLayout(in_row)
        cf.addRow("FITS entrée :", iw)

        out_row = QHBoxLayout()
        self.fits_clean_output = QLineEdit()
        out_row.addWidget(self.fits_clean_output, 1)
        b_out = QPushButton("Enregistrer sous…")
        b_out.clicked.connect(self._browse_fits_clean_output)
        out_row.addWidget(b_out)
        ow = QWidget()
        ow.setLayout(out_row)
        cf.addRow("FITS sortie :", ow)

        b_clean = QPushButton("Nettoyer le FITS")
        b_clean.clicked.connect(self._run_clean_single_fits)
        cf.addRow(b_clean)
        layout.addWidget(clean)

        merge = QGroupBox("2 — Fusionner plusieurs FITS (TIME trié, mêmes 3 colonnes)")
        mf = QVBoxLayout(merge)
        btns = QHBoxLayout()
        b_add = QPushButton("Ajouter FITS")
        b_add.clicked.connect(self._add_merge_fits_files)
        b_rem = QPushButton("Retirer sélection")
        b_rem.clicked.connect(self._remove_merge_fits_selected)
        b_clr = QPushButton("Vider liste")
        b_clr.clicked.connect(self._clear_merge_fits_list)
        btns.addWidget(b_add)
        btns.addWidget(b_rem)
        btns.addWidget(b_clr)
        btns.addStretch(1)
        mf.addLayout(btns)

        self.fits_merge_list = QListWidget()
        self.fits_merge_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        mf.addWidget(self.fits_merge_list)

        mout = QHBoxLayout()
        self.fits_merge_output = QLineEdit()
        mout.addWidget(self.fits_merge_output, 1)
        b_mout = QPushButton("Enregistrer sous…")
        b_mout.clicked.connect(self._browse_fits_merge_output)
        mout.addWidget(b_mout)
        mf.addLayout(mout)

        b_merge = QPushButton("Fusionner les FITS")
        b_merge.clicked.connect(self._run_merge_fits)
        mf.addWidget(b_merge)
        layout.addWidget(merge)

        self.fits_edit_log = QPlainTextEdit()
        self.fits_edit_log.setReadOnly(True)
        self.fits_edit_log.setMaximumHeight(120)
        layout.addWidget(self.fits_edit_log)
        self._fits_edit_log("Prêt. Nettoyage FITS et fusion multi-FITS disponibles.")
        return self._wrap_scroll(inner)

    def _fits_edit_log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        logger.info("[Catalogues][FITS_EDIT] %s", message)
        if hasattr(self, "fits_edit_log") and self.fits_edit_log is not None:
            self.fits_edit_log.appendPlainText(line)
        self._log(f"[FITS] {message}")

    def _mast_initial_dir(self) -> str:
        raw = self.mast_out.text().strip() if hasattr(self, "mast_out") else ""
        base = Path(raw).resolve() if raw and Path(raw).is_dir() else Path.home()
        for sub in ("TESS", "Kepler", "K2", "MAST"):
            cand = base / sub
            if cand.is_dir():
                return str(cand)
        return str(base)

    def _browse_fits_clean_input(self) -> None:
        path = get_open_file_name(
            self,
            "FITS entrée à nettoyer",
            self.fits_clean_input.text() or self._mast_initial_dir(),
            "FITS (*.fits *.fits.gz);;Tous (*.*)",
        )
        if path:
            self.fits_clean_input.setText(path)
            self._default_fits_clean_output_from_input()

    def _browse_fits_clean_from_mast(self) -> None:
        path = get_open_file_name(
            self,
            "FITS entrée (dossier MAST)",
            self._mast_initial_dir(),
            "FITS (*.fits *.fits.gz);;Tous (*.*)",
        )
        if path:
            self.fits_clean_input.setText(path)
            self._default_fits_clean_output_from_input()

    def _default_fits_clean_output_from_input(self) -> None:
        src = self.fits_clean_input.text().strip()
        if not src:
            return
        try:
            p = Path(src)
            if p.name.lower().endswith(".fits.gz"):
                base = p.name[:-8]
            elif p.name.lower().endswith(".fits"):
                base = p.name[:-5]
            else:
                base = p.stem
            self.fits_clean_output.setText(str(p.with_name(f"{base}_pdcsap_only.fits")))
        except Exception:
            pass

    def _browse_fits_clean_output(self) -> None:
        initial = self.fits_clean_output.text().strip()
        path = get_save_file_name(
            self,
            "Enregistrer le FITS nettoyé sous…",
            initial or str(Path.home() / "cleaned_pdcsap.fits"),
            "FITS (*.fits);;Tous (*.*)",
        )
        if path:
            self.fits_clean_output.setText(path)

    @staticmethod
    def _find_lightcurve_hdu(hdul):
        for hdu in hdul:
            if isinstance(hdu, fits.BinTableHDU) and getattr(hdu, "columns", None) is not None:
                cols = {c.upper() for c in hdu.columns.names or []}
                if "TIME" in cols:
                    return hdu
        return None

    @staticmethod
    def _find_matching_col(columns, candidates):
        cols_map = {str(c).upper(): c for c in columns}
        for cand in candidates:
            c = cols_map.get(cand.upper())
            if c is not None:
                return c
        return None

    def _extract_pdcsap_table_from_file(self, fits_path: Path):
        if not ASTROPY_AVAILABLE:
            raise RuntimeError("astropy indisponible")
        with fits.open(fits_path, memmap=False) as hdul:
            lc_hdu = self._find_lightcurve_hdu(hdul)
            if lc_hdu is None:
                raise ValueError(f"Aucune table avec colonne TIME: {fits_path.name}")
            data = lc_hdu.data
            if data is None:
                raise ValueError(f"Table vide: {fits_path.name}")
            names = list(data.names or [])
            time_col = self._find_matching_col(names, ["TIME"])
            flux_col = self._find_matching_col(names, ["PDCSAP_FLUX"])
            err_col = self._find_matching_col(
                names, ["PDCSAP_FLUX_ERROR", "PDCSAP_FLUX_ERR"]
            )
            if not time_col or not flux_col or not err_col:
                raise ValueError(
                    f"Colonnes manquantes dans {fits_path.name}: "
                    f"TIME={bool(time_col)}, PDCSAP_FLUX={bool(flux_col)}, "
                    f"PDCSAP_FLUX_ERROR/ERR={bool(err_col)}"
                )
            t = np.asarray(data[time_col], dtype=float)
            f = np.asarray(data[flux_col], dtype=float)
            e = np.asarray(data[err_col], dtype=float)
            return Table(
                {"TIME": t, "PDCSAP_FLUX": f, "PDCSAP_FLUX_ERROR": e}
            )

    def _run_clean_single_fits(self) -> None:
        if not ASTROPY_AVAILABLE:
            QMessageBox.critical(self, "Édition FITS", "astropy indisponible.")
            return
        src = Path(self.fits_clean_input.text().strip())
        dst_raw = self.fits_clean_output.text().strip()
        if not src.is_file():
            QMessageBox.critical(self, "Édition FITS", "FITS entrée introuvable.")
            return
        if not dst_raw:
            self._default_fits_clean_output_from_input()
            dst_raw = self.fits_clean_output.text().strip()
        if not dst_raw:
            QMessageBox.critical(self, "Édition FITS", "Veuillez définir un FITS de sortie.")
            return
        dst = Path(dst_raw).expanduser().resolve()
        try:
            tbl = self._extract_pdcsap_table_from_file(src)
            primary = fits.PrimaryHDU()
            hdu = fits.BinTableHDU(Table(tbl), name="LIGHTCURVE")
            fits.HDUList([primary, hdu]).writeto(dst, overwrite=True)
            self._fits_edit_log(f"Nettoyage OK : {src.name} → {dst}")
            QMessageBox.information(self, "Édition FITS", f"FITS nettoyé créé :\n{dst}")
        except Exception as e:
            self._fits_edit_log(f"Nettoyage erreur: {e}")
            QMessageBox.critical(self, "Édition FITS", f"Erreur nettoyage FITS:\n{e}")

    def _add_merge_fits_files(self) -> None:
        paths = get_open_file_names(
            self,
            "Ajouter des FITS à fusionner",
            self._mast_initial_dir(),
            "FITS (*.fits *.fits.gz);;Tous (*.*)",
        )
        for p in paths:
            ap = str(Path(p).resolve())
            if ap not in self.fits_merge_paths:
                self.fits_merge_paths.append(ap)
                self.fits_merge_list.addItem(ap)

    def _remove_merge_fits_selected(self) -> None:
        rows = sorted(
            {idx.row() for idx in self.fits_merge_list.selectedIndexes()}, reverse=True
        )
        for row in rows:
            del self.fits_merge_paths[row]
            self.fits_merge_list.takeItem(row)

    def _clear_merge_fits_list(self) -> None:
        self.fits_merge_paths = []
        self.fits_merge_list.clear()

    def _browse_fits_merge_output(self) -> None:
        initial = self.fits_merge_output.text().strip() or str(
            Path.home() / "merged_pdcsap.fits"
        )
        path = get_save_file_name(
            self,
            "Enregistrer le FITS fusionné sous…",
            initial,
            "FITS (*.fits);;Tous (*.*)",
        )
        if path:
            self.fits_merge_output.setText(path)

    def _run_merge_fits(self) -> None:
        if not ASTROPY_AVAILABLE:
            QMessageBox.critical(self, "Édition FITS", "astropy indisponible.")
            return
        if not self.fits_merge_paths:
            QMessageBox.critical(self, "Édition FITS", "Ajoutez au moins un FITS à fusionner.")
            return
        out_raw = self.fits_merge_output.text().strip()
        if not out_raw:
            QMessageBox.critical(
                self, "Édition FITS", "Veuillez définir le FITS de sortie fusionné."
            )
            return
        out_path = Path(out_raw).expanduser().resolve()

        tables = []
        ok = 0
        for p in self.fits_merge_paths:
            fp = Path(p)
            if not fp.is_file():
                self._fits_edit_log(f"Ignoré (introuvable): {fp}")
                continue
            try:
                t = self._extract_pdcsap_table_from_file(fp)
                tables.append(t)
                ok += 1
                self._fits_edit_log(f"Ajouté au merge: {fp.name} ({len(t)} lignes)")
            except Exception as e:
                self._fits_edit_log(f"Ignoré (incompatible): {fp.name} ({e})")

        if not tables:
            QMessageBox.critical(self, "Édition FITS", "Aucun FITS compatible à fusionner.")
            return

        merged = vstack(tables, join_type="exact", metadata_conflicts="silent")
        if "TIME" in merged.colnames:
            try:
                merged.sort("TIME")
            except Exception:
                pass
        primary = fits.PrimaryHDU()
        hdu = fits.BinTableHDU(Table(merged), name="LIGHTCURVE")
        fits.HDUList([primary, hdu]).writeto(out_path, overwrite=True)
        self._fits_edit_log(
            f"Fusion OK : {ok} fichier(s) → {out_path} ({len(merged)} lignes)"
        )
        QMessageBox.information(
            self,
            "Édition FITS",
            f"Fusion terminée.\nFichiers lus: {ok}\nLignes: {len(merged)}\nSortie:\n{out_path}",
        )

    # ============================== TESS / LcTools ==============================
    def _build_tess_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(4, 4, 4, 4)

        script = _tess_lc_fits_script()
        if not script.is_file():
            warn = QLabel(f"Script introuvable : {script}")
            warn.setStyleSheet(f"color: {DANGER};")
            layout.addWidget(warn)
            return self._wrap_scroll(inner)

        intro = QLabel(
            "Normalisation LcTools à partir d'un FITS de courbe de lumière "
            "(subprocess → scripts/tess_lc_fits_to_txt.py)."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(muted_label_qss())
        layout.addWidget(intro)

        priors = QGroupBox("Priors (catalogues / saisie manuelle)")
        pf = QFormLayout(priors)
        self.tess_planet = QLineEdit()
        pf.addRow("Nom planète :", self.tess_planet)
        skip_row = QHBoxLayout()
        self.tess_skip_eu = QCheckBox("Sans exoplanet.eu")
        self.tess_skip_nasa = QCheckBox("Sans NASA")
        skip_row.addWidget(self.tess_skip_eu)
        skip_row.addWidget(self.tess_skip_nasa)
        skip_row.addStretch(1)
        sw = QWidget()
        sw.setLayout(skip_row)
        pf.addRow(sw)

        man = QHBoxLayout()
        self.tess_t0 = QLineEdit()
        self.tess_p = QLineEdit()
        self.tess_t14 = QLineEdit()
        self.tess_btjd_off = QLineEdit("2457000.0")
        self.tess_t0.setPlaceholderText("T₀ BTJD")
        self.tess_p.setPlaceholderText("P (j)")
        self.tess_t14.setPlaceholderText("T₁₄ (h)")
        man.addWidget(self.tess_t0)
        man.addWidget(self.tess_p)
        man.addWidget(self.tess_t14)
        man.addWidget(QLabel("offset"))
        man.addWidget(self.tess_btjd_off)
        mw = QWidget()
        mw.setLayout(man)
        pf.addRow("Manuel (optionnel) :", mw)

        self.tess_eu_to = QLineEdit("120")
        pf.addRow("Timeout TAP EU (s) :", self.tess_eu_to)
        layout.addWidget(priors)

        sec = QGroupBox("Normalisation LcTools → .txt")
        sf = QFormLayout(sec)

        fits_row = QHBoxLayout()
        self.tess_fits = QLineEdit()
        fits_row.addWidget(self.tess_fits, 1)
        b_fits = QPushButton("Parcourir…")
        b_fits.clicked.connect(self._browse_tess_fits)
        fits_row.addWidget(b_fits)
        b_mast = QPushButton("MAST")
        b_mast.clicked.connect(self._browse_tess_fits_from_mast)
        fits_row.addWidget(b_mast)
        fw = QWidget()
        fw.setLayout(fits_row)
        sf.addRow("FITS entrée :", fw)

        self.tess_txt_out = QLineEdit()
        self.tess_txt_out.setPlaceholderText("Vide = même base + _lctools.txt")
        sf.addRow("Sortie .txt (-o) :", self.tess_txt_out)

        self.tess_gq = QCheckBox("QUALITY==0 uniquement")
        self.tess_pick = QCheckBox("Éditeur matplotlib des fenêtres de transit")
        sf.addRow(self.tess_gq)
        sf.addRow(self.tess_pick)

        b_run = QPushButton("Normaliser et exporter (LcTools .txt)")
        b_run.clicked.connect(self._run_tess_lctools_export)
        sf.addRow(b_run)
        layout.addWidget(sec)

        self.tess_log = QPlainTextEdit()
        self.tess_log.setReadOnly(True)
        layout.addWidget(self.tess_log, 1)
        self._tess_lc_log(f"Script : {script}")
        self._tess_lc_log(f"Python : {sys.executable}")
        return self._wrap_scroll(inner)

    def _tess_lc_log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        logger.info("[Catalogues][TESS_LC_TXT] %s", message)
        if hasattr(self, "tess_log") and self.tess_log is not None:
            self.tess_log.appendPlainText(line)
        self._log(f"[TESS] {message}")

    def _browse_tess_fits(self) -> None:
        path = get_open_file_name(
            self,
            "Fichier courbe TESS *_lc.fits",
            self.tess_fits.text() or self._mast_initial_dir(),
            "FITS (*.fits *.fits.gz);;Tous (*.*)",
        )
        if path:
            self.tess_fits.setText(path)
            if not self.tess_txt_out.text().strip():
                p = Path(path)
                self.tess_txt_out.setText(str(p.with_name(p.stem + "_lctools.txt")))

    def _browse_tess_fits_from_mast(self) -> None:
        path = get_open_file_name(
            self,
            "Courbe *_lc.fits (dossier MAST)",
            self._mast_initial_dir(),
            "FITS (*.fits *.fits.gz);;Tous (*.*)",
        )
        if path:
            self.tess_fits.setText(path)
            if not self.tess_txt_out.text().strip():
                p = Path(path)
                self.tess_txt_out.setText(str(p.with_name(p.stem + "_lctools.txt")))

    def _build_tess_lctools_cmd(self) -> list[str] | None:
        script = _tess_lc_fits_script()
        if not script.is_file():
            return None
        inp = Path(self.tess_fits.text().strip())
        if not inp.is_file():
            return None
        cmd: list[str] = [sys.executable, str(script), str(inp.resolve()), "--normalized-lctools"]
        out_txt = self.tess_txt_out.text().strip()
        if out_txt:
            cmd.extend(["-o", str(Path(out_txt).expanduser().resolve())])
        if self.tess_gq.isChecked():
            cmd.append("--good-quality-only")
        planet = self.tess_planet.text().strip()
        if planet:
            cmd.extend(["--planet-name", planet])
        if self.tess_skip_eu.isChecked():
            cmd.append("--skip-exoplanet-eu")
        if self.tess_skip_nasa.isChecked():
            cmd.append("--skip-nasa-ephemeris")
        t0s = self.tess_t0.text().strip()
        if t0s:
            cmd.extend(["--t0-btjd", t0s])
        ps = self.tess_p.text().strip()
        if ps:
            cmd.extend(["--period-days", ps])
        t14 = self.tess_t14.text().strip()
        if t14:
            cmd.extend(["--duration-hours", t14])
        off = self.tess_btjd_off.text().strip()
        if off and off != "2457000.0":
            try:
                float(off)
                cmd.extend(["--btjd-offset", off])
            except ValueError:
                pass
        try:
            eu_to = float(self.tess_eu_to.text().strip() or "120")
            cmd.extend(["--exoplanet-eu-timeout", str(eu_to)])
        except ValueError:
            pass
        if self.tess_pick.isChecked():
            cmd.append("--pick-transit-windows")
        return cmd

    def _run_tess_lctools_export(self) -> None:
        cmd = self._build_tess_lctools_cmd()
        if cmd is None:
            QMessageBox.critical(
                self,
                "Normalisation LcTools",
                "Choisissez un FITS d'entrée valide (script présent).",
            )
            return
        self._tess_lc_log(
            "[LcTools] Commande : " + " ".join(f'"{c}"' if " " in c else c for c in cmd)
        )
        cwd = str(_npoap_project_root())

        def task():
            proc = subprocess.run(
                cmd,
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=None,
            )
            return {
                "code": proc.returncode,
                "stdout": proc.stdout or "",
                "stderr": proc.stderr or "",
            }

        def done(res):
            if not isinstance(res, dict):
                return
            for line in (res.get("stdout") or "").splitlines():
                self._tess_lc_log(line)
            for line in (res.get("stderr") or "").splitlines():
                self._tess_lc_log("[stderr] " + line)
            if res.get("code") == 0:
                self._tess_lc_log("[LcTools] Terminé avec succès.")
                QMessageBox.information(
                    self, "Normalisation LcTools", "Export .txt normalisé terminé."
                )
            else:
                QMessageBox.critical(
                    self, "Normalisation LcTools", f"Code retour {res.get('code')}."
                )

        def err(msg: str):
            self._tess_lc_log(f"[LcTools] Erreur : {msg}")
            QMessageBox.critical(self, "Normalisation LcTools", msg)

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))
