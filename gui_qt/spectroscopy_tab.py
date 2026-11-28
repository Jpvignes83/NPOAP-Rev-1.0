# -*- coding: utf-8 -*-
"""Spectroscopie Qt — sous-onglets StarExtractor + analyse specutils/Prospector.

Pas de Tk embarqué. StarExtractor = processus dédié ; analyse = pyqtgraph.
"""

from __future__ import annotations

import logging
import warnings
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_open_file_name, get_save_file_name
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import accent_pen, muted_label_qss, style_plot_widget

logger = logging.getLogger(__name__)

try:
    from specutils import Spectrum1D, SpectralRegion
    from specutils.analysis import centroid, equivalent_width, line_flux
    from specutils.fitting import fit_generic_continuum
    from astropy import units as u
    from astropy.io import fits

    SPECUTILS_AVAILABLE = True
except ImportError as e:
    SPECUTILS_AVAILABLE = False
    Spectrum1D = None  # type: ignore[misc, assignment]
    logger.warning("specutils indisponible : %s", e)

try:
    from core.prospector_analysis import (
        PROSPECTOR_AVAILABLE as PROSP_AVAIL,
        PROSPECTOR_BACKEND,
        PROSPECTOR_WSL_AVAILABLE,
        ProspectorAnalyzer,
    )

    PROSPECTOR_AVAILABLE = PROSP_AVAIL
except Exception:
    PROSPECTOR_AVAILABLE = False
    PROSPECTOR_BACKEND = "windows"
    PROSPECTOR_WSL_AVAILABLE = False
    ProspectorAnalyzer = None  # type: ignore[misc, assignment]


def _load_spectrum_from_path(file_path: Path):
    """Charge Spectrum1D depuis FITS ou ASCII (logique miroir Tk, sans UI)."""
    if not SPECUTILS_AVAILABLE:
        raise RuntimeError("specutils non installé")

    if file_path.suffix.lower() in (".fits", ".fit", ".fts"):
        try:
            return Spectrum1D.read(str(file_path))
        except Exception as e1:
            logger.debug("Spectrum1D.read échoué : %s", e1)
        try:
            from specutils.io import read_fits

            return read_fits(str(file_path))
        except Exception as e2:
            logger.debug("read_fits échoué : %s", e2)

        with fits.open(file_path) as hdul:
            for hdu in hdul:
                if hdu.data is None or len(getattr(hdu.data, "shape", ())) < 1:
                    continue
                header = hdu.header
                if hdu.data.dtype.names is not None:
                    names = hdu.data.dtype.names
                    wave_col = next(
                        (
                            c
                            for c in ("wave", "wavelength", "lambda", "wvl", "wave_log")
                            if c in names
                        ),
                        None,
                    )
                    flux_col = next(
                        (
                            c
                            for c in (
                                "flux_norm",
                                "flux_raw",
                                "flux",
                                "flux_tac",
                                "flux_irc",
                                "flux_obs",
                            )
                            if c in names
                        ),
                        None,
                    )
                    if wave_col is None or flux_col is None:
                        if len(names) >= 2:
                            wave_col, flux_col = names[0], names[1]
                        else:
                            continue
                    wave = np.asarray(hdu.data[wave_col], dtype=np.float64)
                    flux = np.asarray(hdu.data[flux_col], dtype=np.float64)
                else:
                    flux = np.asarray(hdu.data.flatten(), dtype=np.float64)
                    if "CRVAL1" in header and "CDELT1" in header:
                        crval1 = header["CRVAL1"]
                        cdelt1 = header.get("CDELT1", header.get("CD1_1", 1.0))
                        crpix1 = header.get("CRPIX1", 1.0)
                        pix = np.arange(1, len(flux) + 1)
                        wave = crval1 + (pix - crpix1) * cdelt1
                    else:
                        wave = np.arange(len(flux), dtype=np.float64)
                finite = np.isfinite(flux) & np.isfinite(wave)
                if not np.any(finite):
                    continue
                flux_unit = u.Unit("erg cm-2 s-1 AA-1")
                if "BUNIT" in header:
                    try:
                        flux_unit = u.Unit(header["BUNIT"])
                    except Exception:
                        pass
                return Spectrum1D(
                    spectral_axis=wave[finite] * u.AA,
                    flux=flux[finite] * flux_unit,
                )
        raise ValueError(f"Format FITS non reconnu : {file_path}")

    data = np.loadtxt(file_path)
    if data.ndim != 2 or data.shape[1] < 2:
        raise ValueError("ASCII attendu : colonnes lambda flux")
    return Spectrum1D(
        spectral_axis=data[:, 0] * u.AA,
        flux=data[:, 1] * u.Unit("erg cm-2 s-1 AA-1"),
    )


class SpectrumAnalysisPanel(QWidget):
    """Analyse de spectres d'étoiles (specutils + Prospector)."""

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        self.spectrum: Any = None
        self.spectrum_normalized: Any = None
        self.prospector_analyzer = None
        self.sed_data = None
        self._worker_refs: list = []
        if PROSPECTOR_AVAILABLE and ProspectorAnalyzer is not None:
            try:
                self.prospector_analyzer = ProspectorAnalyzer()
            except Exception as exc:
                logger.warning("ProspectorAnalyzer : %s", exc)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        title = QLabel("Analyse des spectres d'étoiles (specutils · Prospector)")
        title.setStyleSheet("font-size: 14px; font-weight: 600;")
        root.addWidget(title)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 4, 0)

        status = QGroupBox("1. Statut")
        sf = QVBoxLayout(status)
        self.spec_status = QLabel()
        self.prosp_status = QLabel()
        for w in (self.spec_status, self.prosp_status):
            w.setWordWrap(True)
            w.setStyleSheet(muted_label_qss())
            sf.addWidget(w)
        self._refresh_status_labels()
        ll.addWidget(status)

        load = QGroupBox("2. Charger un spectre")
        lf = QVBoxLayout(load)
        row = QHBoxLayout()
        self.file_edit = QLineEdit()
        btn_browse = QPushButton("Parcourir")
        btn_browse.clicked.connect(self._browse)
        row.addWidget(self.file_edit, 1)
        row.addWidget(btn_browse)
        lf.addLayout(row)
        hint = QLabel("Formats : FITS, ASCII (lambda flux)")
        hint.setStyleSheet(muted_label_qss())
        lf.addWidget(hint)
        btn_load = QPushButton("Charger le spectre")
        btn_load.clicked.connect(self.load_spectrum)
        lf.addWidget(btn_load)
        ll.addWidget(load)

        analysis = QGroupBox("3. Analyse")
        af = QVBoxLayout(analysis)
        btn_norm = QPushButton("Normaliser le continuum")
        btn_norm.clicked.connect(self.normalize_continuum)
        af.addWidget(btn_norm)
        line_form = QFormLayout()
        self.line_min = QLineEdit("6560")
        self.line_max = QLineEdit("6580")
        line_form.addRow("Raie min (Å)", self.line_min)
        line_form.addRow("Raie max (Å)", self.line_max)
        af.addLayout(line_form)
        btn_line = QPushButton("Analyser la raie")
        btn_line.clicked.connect(self.analyze_line)
        af.addWidget(btn_line)

        prosp_lbl = QLabel("Analyse de galaxies (Prospector)")
        prosp_lbl.setStyleSheet("font-weight: 600;")
        af.addWidget(prosp_lbl)
        self.btn_prospector = QPushButton("Inférer propriétés stellaires (SED)")
        self.btn_prospector.clicked.connect(self._analyze_galaxy)
        self.btn_sed = QPushButton("Créer SED depuis photométrie…")
        self.btn_sed.clicked.connect(self._create_sed)
        af.addWidget(self.btn_prospector)
        af.addWidget(self.btn_sed)
        if not PROSPECTOR_AVAILABLE:
            self.btn_prospector.setEnabled(False)
            self.btn_sed.setEnabled(False)
            note = QLabel("Prospector non installé — lanceur WSL / install FSPS requis.")
            note.setWordWrap(True)
            note.setStyleSheet(muted_label_qss())
            af.addWidget(note)
        ll.addWidget(analysis)

        info = QGroupBox("4. Informations")
        il = QVBoxLayout(info)
        self.info_text = QPlainTextEdit()
        self.info_text.setReadOnly(True)
        self.info_text.setMaximumBlockCount(500)
        il.addWidget(self.info_text)
        ll.addWidget(info, 1)

        export = QGroupBox("5. Export")
        el = QHBoxLayout(export)
        btn_ex_spec = QPushButton("Exporter spectre")
        btn_ex_spec.clicked.connect(self.export_spectrum)
        btn_ex_plot = QPushButton("Exporter graphique PNG")
        btn_ex_plot.clicked.connect(self.export_plot)
        el.addWidget(btn_ex_spec)
        el.addWidget(btn_ex_plot)
        ll.addWidget(export)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        plot_box = QGroupBox("Spectre")
        pl = QVBoxLayout(plot_box)
        self.plot = pg.PlotWidget()
        style_plot_widget(self.plot)
        self.plot.setLabel("bottom", "Wavelength", units="Å")
        self.plot.setLabel("left", "Flux")
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        pl.addWidget(self.plot)
        rl.addWidget(plot_box)

        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)

        if not SPECUTILS_AVAILABLE:
            QMessageBox.warning(
                self,
                "specutils",
                "specutils n'est pas installé.\nInstallez : pip install specutils",
            )

    def _refresh_status_labels(self) -> None:
        if SPECUTILS_AVAILABLE:
            try:
                import specutils

                ver = getattr(specutils, "__version__", "?")
                self.spec_status.setText(f"specutils {ver} installé")
            except Exception:
                self.spec_status.setText("specutils installé")
        else:
            self.spec_status.setText("specutils non installé")
        if PROSPECTOR_AVAILABLE:
            txt = "Prospector disponible"
            if PROSPECTOR_BACKEND == "wsl":
                txt += " (WSL)" if PROSPECTOR_WSL_AVAILABLE else " (WSL indisponible)"
            self.prosp_status.setText(txt)
        else:
            self.prosp_status.setText("Prospector non installé")

    def _browse(self) -> None:
        path = get_open_file_name(
            self,
            "Sélectionner un spectre",
            str(self.base_dir),
            "Spectres (*.fits *.fit *.fts *.txt *.dat *.ascii);;Tous (*.*)",
        )
        if path:
            self.file_edit.setText(path)

    def load_spectrum(self) -> None:
        path = Path(self.file_edit.text().strip())
        if not path.is_file():
            QMessageBox.critical(self, "Erreur", "Sélectionnez un fichier valide.")
            return
        if not SPECUTILS_AVAILABLE:
            QMessageBox.critical(self, "Erreur", "specutils non installé.")
            return
        try:
            self.spectrum = _load_spectrum_from_path(path)
            self.spectrum_normalized = None
            self._update_info()
            self._plot_spectrum()
            QMessageBox.information(self, "Succès", "Spectre chargé.")
        except Exception as exc:
            logger.error("Chargement spectre : %s", exc, exc_info=True)
            QMessageBox.critical(self, "Erreur", str(exc))

    def _active_spectrum(self):
        if self.spectrum_normalized is not None:
            return self.spectrum_normalized
        return self.spectrum

    def _plot_spectrum(self) -> None:
        spec = self._active_spectrum()
        if spec is None:
            return
        self.plot.clear()
        wave = np.asarray(spec.spectral_axis.value, dtype=float)
        flux = np.asarray(spec.flux.value, dtype=float)
        self.plot.plot(wave, flux, pen=accent_pen(1.5), name="flux")
        self.plot.setTitle("Spectre stellaire")

    def normalize_continuum(self) -> None:
        if self.spectrum is None:
            QMessageBox.critical(self, "Erreur", "Chargez d'abord un spectre.")
            return
        if not SPECUTILS_AVAILABLE:
            return
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                finite = np.isfinite(self.spectrum.flux.value) & np.isfinite(
                    self.spectrum.spectral_axis.value
                )
                if not np.any(finite):
                    QMessageBox.critical(self, "Erreur", "Aucune valeur finie.")
                    return
                if np.all(finite):
                    spectrum_to_fit = self.spectrum
                else:
                    spectrum_to_fit = Spectrum1D(
                        spectral_axis=self.spectrum.spectral_axis[finite],
                        flux=self.spectrum.flux[finite],
                    )
                continuum = fit_generic_continuum(spectrum_to_fit)
                continuum_flux = continuum(spectrum_to_fit.spectral_axis)
                self.spectrum_normalized = spectrum_to_fit / continuum_flux
            self._plot_spectrum()
            self._update_info()
            QMessageBox.information(self, "Succès", "Continuum normalisé.")
        except Exception as exc:
            logger.error("Normalisation : %s", exc, exc_info=True)
            QMessageBox.critical(self, "Erreur", str(exc))

    def analyze_line(self) -> None:
        if self.spectrum is None:
            QMessageBox.critical(self, "Erreur", "Chargez d'abord un spectre.")
            return
        if not SPECUTILS_AVAILABLE:
            return
        try:
            line_min = float(self.line_min.text().replace(",", "."))
            line_max = float(self.line_max.text().replace(",", "."))
            if line_min >= line_max:
                QMessageBox.critical(self, "Erreur", "min doit être < max.")
                return
            region = SpectralRegion(line_min * u.AA, line_max * u.AA)
            spectrum_to_analyze = self._active_spectrum()
            ew = equivalent_width(spectrum_to_analyze, regions=region)
            flux = line_flux(spectrum_to_analyze, regions=region)
            cent = centroid(spectrum_to_analyze, region=region)
            results = (
                f"Analyse de la raie ({line_min:.1f} – {line_max:.1f} Å)\n"
                f"{'=' * 40}\n"
                f"Largeur équivalente : {ew}\n"
                f"Flux de la raie : {flux}\n"
                f"Centroïde : {cent}\n"
            )
            self.info_text.appendPlainText(results)
            QMessageBox.information(self, "Résultats", results)
        except Exception as exc:
            logger.error("Analyse raie : %s", exc, exc_info=True)
            QMessageBox.critical(self, "Erreur", str(exc))

    def _update_info(self) -> None:
        if self.spectrum is None:
            self.info_text.setPlainText("Aucun spectre chargé")
            return
        info = (
            "Informations du spectre\n"
            f"{'=' * 30}\n\n"
            f"Nombre de points : {len(self.spectrum.flux)}\n"
            f"λ min : {self.spectrum.spectral_axis.min()}\n"
            f"λ max : {self.spectrum.spectral_axis.max()}\n"
            f"Flux min : {self.spectrum.flux.min()}\n"
            f"Flux max : {self.spectrum.flux.max()}\n"
            f"Flux moy. : {self.spectrum.flux.mean()}\n"
        )
        if self.spectrum_normalized is not None:
            info += "\n[Continuum normalisé]\n"
        self.info_text.setPlainText(info)

    def export_spectrum(self) -> None:
        if self.spectrum is None:
            QMessageBox.critical(self, "Erreur", "Aucun spectre à exporter.")
            return
        path = get_save_file_name(
            self,
            "Exporter le spectre",
            str(self.base_dir / "spectrum.txt"),
            "ASCII (*.txt);;FITS (*.fits);;Tous (*.*)",
        )
        if not path:
            return
        try:
            spectrum_to_export = self._active_spectrum()
            out = Path(path)
            if out.suffix.lower() in (".fits", ".fit", ".fts"):
                try:
                    from specutils.io import write_fits

                    write_fits.write_fits_spectrum1d(spectrum_to_export, str(out))
                except Exception:
                    spectrum_to_export.write(str(out), format="fits", overwrite=True)
            else:
                data = np.column_stack(
                    [
                        spectrum_to_export.spectral_axis.value,
                        spectrum_to_export.flux.value,
                    ]
                )
                np.savetxt(out, data, fmt="%.8e", header="wavelength flux")
            QMessageBox.information(self, "Export", f"Spectre exporté :\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", str(exc))

    def export_plot(self) -> None:
        if self.spectrum is None:
            QMessageBox.critical(self, "Erreur", "Aucun graphique à exporter.")
            return
        path = get_save_file_name(
            self,
            "Exporter le graphique",
            str(self.base_dir / "spectrum.png"),
            "PNG (*.png);;Tous (*.*)",
        )
        if not path:
            return
        try:
            exporter = None
            try:
                from pyqtgraph.exporters import ImageExporter

                exporter = ImageExporter(self.plot.plotItem)
            except Exception:
                pass
            if exporter is not None:
                exporter.export(path)
            else:
                # Fallback : grab widget pixmap
                pix = self.plot.grab()
                pix.save(path)
            QMessageBox.information(self, "Export", f"Graphique exporté :\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", str(exc))

    def _create_sed(self) -> None:
        if self.prospector_analyzer is None:
            QMessageBox.warning(self, "Prospector", "Analyseur indisponible.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Créer SED depuis Photométrie")
        dlg.resize(560, 420)
        lay = QVBoxLayout(dlg)
        lay.addWidget(
            QLabel(
                "Entrez les données photométriques :\n"
                "Format : longueur d'onde (Å), flux, erreur (optionnel)\n"
                "Une ligne par point."
            )
        )
        editor = QPlainTextEdit()
        editor.setPlainText(
            "4000.0, 1.5e-16, 1.0e-17\n"
            "5000.0, 2.3e-16, 1.2e-17\n"
            "6000.0, 3.1e-16, 1.5e-17\n"
        )
        lay.addWidget(editor, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            wavelengths: list[float] = []
            fluxes: list[float] = []
            flux_errors: list[float] = []
            for line in editor.toPlainText().splitlines():
                line = line.strip()
                if not line:
                    continue
                parts = [p.strip() for p in line.split(",")]
                if len(parts) < 2:
                    continue
                wavelengths.append(float(parts[0]))
                fluxes.append(float(parts[1]))
                flux_errors.append(float(parts[2]) if len(parts) >= 3 else 0.0)
            if not wavelengths:
                QMessageBox.critical(self, "Erreur", "Aucune donnée valide.")
                return
            self.sed_data = self.prospector_analyzer.create_sed_from_photometry(
                np.array(wavelengths),
                np.array(fluxes),
                np.array(flux_errors) if any(flux_errors) else None,
            )
            self.info_text.appendPlainText(
                f"\n=== SED Photométrique ===\n"
                f"Points: {len(wavelengths)}\n"
                f"Plage: {min(wavelengths):.1f} - {max(wavelengths):.1f} Å\n"
            )
            QMessageBox.information(
                self, "SED", f"SED créée avec {len(wavelengths)} points photométriques."
            )
        except Exception as exc:
            logger.error("Création SED : %s", exc, exc_info=True)
            QMessageBox.critical(self, "Erreur", str(exc))

    def _analyze_galaxy(self) -> None:
        if self.prospector_analyzer is None:
            QMessageBox.warning(self, "Prospector", "Analyseur indisponible.")
            return
        if self.spectrum is None and self.sed_data is None:
            QMessageBox.critical(
                self,
                "Erreur",
                "Chargez d'abord un spectre ou créez une SED photométrique.",
            )
            return
        try:
            if self.sed_data is not None:
                sed_data = self.sed_data
            else:
                sed_data = self.prospector_analyzer.create_sed_from_spectrum(self.spectrum)
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", f"Préparation SED :\n{exc}")
            return

        analyzer = self.prospector_analyzer
        self.info_text.appendPlainText(
            "\nInférence Prospector en cours (peut prendre plusieurs minutes)…\n"
        )
        self.btn_prospector.setEnabled(False)

        def work():
            results = analyzer.fit_stellar_properties(
                sed_data, n_walkers=100, n_steps=1000
            )
            summary = analyzer.get_stellar_properties_summary(results)
            return summary

        def ok(summary):
            self.btn_prospector.setEnabled(PROSPECTOR_AVAILABLE)
            self.info_text.appendPlainText(f"\n{summary}\n")
            dlg = QDialog(self)
            dlg.setWindowTitle("Résultats Inférence Prospector")
            dlg.resize(520, 420)
            lay = QVBoxLayout(dlg)
            out = QPlainTextEdit(str(summary))
            out.setReadOnly(True)
            lay.addWidget(out)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            buttons.rejected.connect(dlg.reject)
            buttons.accepted.connect(dlg.accept)
            lay.addWidget(buttons)
            dlg.exec()

        def err(msg: str):
            self.btn_prospector.setEnabled(PROSPECTOR_AVAILABLE)
            QMessageBox.critical(self, "Prospector", msg)

        self._worker_refs.append(
            run_in_thread(work, on_finished=ok, on_error=err, parent=self)
        )


class SpectroscopyTab(QWidget):
    """Onglet Spectroscopie : StarExtractor | Analyse specutils/Prospector."""

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        add_manual_help_header(root, "11-spectroscopie", self)

        self.subtabs = QTabWidget()
        root.addWidget(self.subtabs, 1)

        from gui_qt.star_extractor_panel import StarExtractorPanel

        self.star_extractor_panel = StarExtractorPanel(self.subtabs)
        self.subtabs.addTab(self.star_extractor_panel, "1. StarExtractor")

        self.analysis_panel = SpectrumAnalysisPanel(self.subtabs, base_dir=self.base_dir)
        self.subtabs.addTab(self.analysis_panel, "2. Analyse spectres")
