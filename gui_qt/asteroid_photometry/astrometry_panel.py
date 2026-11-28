# -*- coding: utf-8 -*-
"""Panneau Astrométrie Qt (phase 5b1 + 5b2) — FITS / T1 / Horizons / ZA0 / ADES / ZA / KBMOD."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGraphicsEllipseItem,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from gui_qt.asteroid_photometry.ades_export import write_ades_psv, write_observations_json
from gui_qt.asteroid_photometry.ephemeris_io import (
    fetch_horizons_ephemeris,
    horizons_location,
    jd_from_fits_header,
    load_observations_json,
    observation_time_range,
)
from gui_qt.asteroid_photometry.session import AsteroidSession
from gui_qt.helpers.filedialog import get_existing_directory, get_open_file_name
from gui_qt.helpers.fits_image_viewer import list_fits_files
from gui_qt.helpers.image_view import NpoapImageView
from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import accent_label_qss, muted_label_qss

logger = logging.getLogger(__name__)

try:
    from astropy.io import fits
    from astropy.wcs import WCS
    from astropy.time import Time
except ImportError:  # pragma: no cover
    fits = None  # type: ignore[assignment]
    WCS = None  # type: ignore[misc, assignment]
    Time = None  # type: ignore[misc, assignment]

try:
    from core.fast_astrometry import FastAstrometrySolver, HAS_GPU
except ImportError:  # pragma: no cover
    FastAstrometrySolver = None  # type: ignore[misc, assignment]
    HAS_GPU = False

try:
    from core.photometry_pipeline import estimate_fwhm_marginal, refine_centroid
except ImportError:  # pragma: no cover
    estimate_fwhm_marginal = None  # type: ignore[assignment]
    refine_centroid = None  # type: ignore[assignment]

try:
    from gui_qt.helpers.gaia_comps import _pixel_to_sky
except ImportError:  # pragma: no cover
    _pixel_to_sky = None  # type: ignore[assignment]


class AstrometryPanel(QWidget):
    """Navigation FITS, clic T1 / ancres, Horizons, solve ZA0/classique, ADES."""

    def __init__(
        self,
        session: AsteroidSession,
        parent: QWidget | None = None,
        *,
        on_directory: Any = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self._on_directory = on_directory
        self.image_files: list[Path] = []
        self.current_index = 0
        self.current_path: Optional[Path] = None
        self.current_data: Optional[np.ndarray] = None
        self.current_header = None
        self.current_wcs = None
        self._overlay_items: list[Any] = []
        self._worker_pair = None
        self._auto_play = False
        self._play_timer = QTimer(self)
        self._play_timer.timeout.connect(self._auto_next)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        left_host = QScrollArea()
        left_host.setWidgetResizable(True)
        left_host.setMinimumWidth(300)
        left_host.setMaximumWidth(440)
        left = QWidget()
        left_l = QVBoxLayout(left)

        folder = QGroupBox("Dossier FITS")
        fl = QVBoxLayout(folder)
        btn_dir = QPushButton("Charger dossier…")
        btn_dir.clicked.connect(self._pick_folder)
        fl.addWidget(btn_dir)
        self.dir_lbl = QLabel("Aucun dossier")
        self.dir_lbl.setWordWrap(True)
        self.dir_lbl.setStyleSheet(muted_label_qss())
        fl.addWidget(self.dir_lbl)
        left_l.addWidget(folder)

        ids = QGroupBox("Cible / observatoire")
        form = QFormLayout(ids)
        self.asteroid_id = QLineEdit()
        self.asteroid_id.setPlaceholderText("ex. 17 ou 2024 AB1")
        form.addRow("ID astéroïde", self.asteroid_id)
        self.obs_code = QLineEdit()
        self.obs_code.setPlaceholderText("code MPC")
        form.addRow("Observatoire", self.obs_code)
        self.eph_step = QLineEdit("2m")
        form.addRow("Pas Horizons", self.eph_step)
        left_l.addWidget(ids)

        eph = QGroupBox("Éphémérides / trajectoire")
        el = QVBoxLayout(eph)
        btn_hor = QPushButton("Récupérer JPL Horizons")
        btn_hor.clicked.connect(self._fetch_horizons)
        el.addWidget(btn_hor)
        btn_json = QPushButton("Charger *_observations.json…")
        btn_json.clicked.connect(self._load_json_archive)
        el.addWidget(btn_json)
        self.eph_status = QLabel("Aucune trajectoire")
        self.eph_status.setWordWrap(True)
        self.eph_status.setStyleSheet(muted_label_qss())
        el.addWidget(self.eph_status)
        left_l.addWidget(eph)

        t1 = QGroupBox("T1 (clic gauche sur l'image)")
        tl = QVBoxLayout(t1)
        note = QLabel(
            "Clic gauche : centroïde + ancre (1ʳᵉ / dernière image). "
            "Clic droit : diagnostic FWHM."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        tl.addWidget(note)
        self.t1_status = QLabel("Ancres : —")
        self.t1_status.setWordWrap(True)
        self.t1_status.setStyleSheet(muted_label_qss())
        tl.addWidget(self.t1_status)
        left_l.addWidget(t1)

        ast = QGroupBox("Astrométrie (core.fast_astrometry)")
        al = QVBoxLayout(ast)
        self.method = QComboBox()
        self.method.addItem("Zéro-ouverture (ZA0)", "zero_aperture")
        self.method.addItem("Classique (skip ZA)", "classical")
        al.addWidget(self.method)
        row = QHBoxLayout()
        btn_one = QPushButton("Solve image courante")
        btn_one.clicked.connect(lambda: self._solve_current(batch=False))
        row.addWidget(btn_one)
        btn_all = QPushButton("Batch série")
        btn_all.clicked.connect(lambda: self._solve_current(batch=True))
        row.addWidget(btn_all)
        al.addLayout(row)
        btn_ades = QPushButton("Exporter ADES + JSON")
        btn_ades.clicked.connect(self._export_ades)
        al.addWidget(btn_ades)
        btn_za = QPushButton("Tableau ZA (6 ouvertures)…")
        btn_za.clicked.connect(self._open_za_table)
        al.addWidget(btn_za)
        btn_kbmod = QPushButton("Détection KBMOD (WSL)…")
        btn_kbmod.clicked.connect(self._open_kbmod)
        al.addWidget(btn_kbmod)
        left_l.addWidget(ast)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(140)
        left_l.addWidget(self.log)
        left_l.addStretch(1)
        left_host.setWidget(left)
        splitter.addWidget(left_host)

        right = QWidget()
        rl = QVBoxLayout(right)
        title = QLabel("Astrométrie — navigation FITS")
        title.setStyleSheet(accent_label_qss(weight=700))
        rl.addWidget(title)
        self.info_lbl = QLabel("Aucune image")
        self.info_lbl.setStyleSheet(muted_label_qss())
        rl.addWidget(self.info_lbl)

        stretch = QHBoxLayout()
        stretch.addWidget(QLabel("Contraste"))
        self.contrast = QSlider(Qt.Orientation.Horizontal)
        self.contrast.setRange(25, 400)
        self.contrast.setValue(100)
        self.contrast.valueChanged.connect(self._apply_stretch)
        stretch.addWidget(self.contrast, stretch=1)
        rl.addLayout(stretch)

        self.image_view = NpoapImageView(self)
        rl.addWidget(self.image_view, stretch=1)
        self._click_proxy = pg.SignalProxy(
            self.image_view.view.getView().scene().sigMouseClicked,
            rateLimit=40,
            slot=self._on_click,
        )

        nav = QHBoxLayout()
        for text, slot in (
            ("Première", self._first),
            ("Précédent", self._prev),
            ("Auto", self._toggle_play),
            ("Suivant", self._next),
            ("Dernière", self._last),
        ):
            b = QPushButton(text)
            if text == "Auto":
                self.play_btn = b
            b.clicked.connect(slot)
            nav.addWidget(b)
        rl.addLayout(nav)
        speed = QHBoxLayout()
        speed.addWidget(QLabel("ms"))
        self.delay = QSpinBox()
        self.delay.setRange(50, 5000)
        self.delay.setValue(200)
        speed.addWidget(self.delay)
        speed.addStretch(1)
        rl.addLayout(speed)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

    def _log(self, msg: str) -> None:
        self.log.appendPlainText(msg)

    def _sync_ids_to_session(self) -> None:
        self.session.asteroid_id = self.asteroid_id.text().strip()
        self.session.observatory_code = self.obs_code.text().strip().upper()

    def set_directory(self, path: str, *, reset_session: bool | None = None) -> None:
        path = str(path)
        changed = self.session.directory != path
        if reset_session is None:
            reset_session = changed
        self.session.directory = path
        if reset_session:
            self.session.clear_directory_dependent()
            self.eph_status.setText("Aucune trajectoire")
        self.dir_lbl.setText(path)
        self.image_files = list_fits_files(Path(path))
        self._refresh_anchor_label()
        if self.session.ephemeris_source_label and not reset_session:
            self.eph_status.setText(self.session.ephemeris_source_label)
        if not self.image_files:
            self.info_lbl.setText("Aucun FITS dans ce dossier")
            self.current_data = None
            return
        self._load_at(0)
        self._log(f"{len(self.image_files)} FITS chargés.")
        if self._on_directory is not None:
            try:
                self._on_directory(path)
            except Exception:
                logger.exception("on_directory astrométrie")

    def _pick_folder(self) -> None:
        path = get_existing_directory(self, "Dossier d'images FITS", self.session.directory or "")
        if path:
            self.set_directory(path)

    def _load_at(self, index: int) -> None:
        if not self.image_files:
            return
        index = max(0, min(index, len(self.image_files) - 1))
        self.current_index = index
        path = self.image_files[index]
        self.current_path = path
        self._clear_overlays()
        if fits is None:
            self.info_lbl.setText("astropy.io.fits indisponible")
            return
        try:
            with fits.open(path) as hdul:
                hdr = hdul[0].header.copy()
                data = np.asarray(hdul[0].data, dtype=float)
                if data.ndim > 2:
                    data = np.squeeze(data)
                if data.ndim > 2:
                    data = data[0]
                self.current_header = hdr
                self.current_data = data
                try:
                    self.current_wcs = WCS(hdr) if WCS is not None else None
                except Exception:
                    self.current_wcs = None
        except Exception as exc:
            self.info_lbl.setText(f"Erreur lecture : {exc}")
            return
        self.image_view.set_image(self.current_data, auto_range=True)
        self._apply_stretch()
        self.info_lbl.setText(f"{index + 1}/{len(self.image_files)} — {path.name}")
        self._draw_t1_overlays()

    def _apply_stretch(self, *_a) -> None:
        self.image_view.set_stretch(contrast=self.contrast.value() / 100.0, brightness=0.0)

    def _clear_overlays(self) -> None:
        vb = self.image_view.view.getView()
        for item in self._overlay_items:
            try:
                vb.removeItem(item)
            except Exception:
                pass
        self._overlay_items = []

    def _add_circle(self, x: float, y: float, r: float, color: str) -> None:
        ell = QGraphicsEllipseItem(x - r, y - r, 2 * r, 2 * r)
        pen = QPen(QColor(color))
        pen.setWidth(2)
        ell.setPen(pen)
        ell.setBrush(Qt.BrushStyle.NoBrush)
        ell.setZValue(25)
        self.image_view.view.getView().addItem(ell)
        self._overlay_items.append(ell)

    def _draw_t1_overlays(self) -> None:
        if self.current_wcs is None or self.current_path is None:
            return
        fn = self.current_path.name
        pos = self.session.astrometry_positions.get(fn)
        if pos and np.isfinite(pos.get("ra_deg", np.nan)) and np.isfinite(pos.get("dec_deg", np.nan)):
            try:
                from astropy.coordinates import SkyCoord
                import astropy.units as u

                c = SkyCoord(pos["ra_deg"] * u.deg, pos["dec_deg"] * u.deg, frame="icrs")
                x, y = self.current_wcs.world_to_pixel(c)
                self._add_circle(float(x), float(y), 18, "#E0A03A")
            except Exception:
                pass

    def _on_click(self, event_tuple) -> None:
        if self.current_data is None or self.current_wcs is None:
            return
        if refine_centroid is None or _pixel_to_sky is None:
            return
        ev = event_tuple[0] if isinstance(event_tuple, tuple) else event_tuple
        if not hasattr(ev, "scenePos"):
            return
        pos = self.image_view.view.getView().mapSceneToView(ev.scenePos())
        x_raw, y_raw = float(pos.x()), float(pos.y())
        try:
            x_c, y_c = refine_centroid(self.current_data, x_raw, y_raw)
            fwhm_info = (
                estimate_fwhm_marginal(self.current_data, x_c, y_c)
                if estimate_fwhm_marginal
                else (None,)
            )
            sky = _pixel_to_sky(self.current_wcs, x_c, y_c)
        except Exception as exc:
            self._log(f"Clic T1 échoué : {exc}")
            return

        if ev.button() == Qt.MouseButton.RightButton:
            fw = fwhm_info[0] if fwhm_info else None
            msg = f"({x_c:.1f},{y_c:.1f})"
            if fw is not None:
                msg += f" — FWHM ≈ {fw:.2f} px"
            QMessageBox.information(self, "Diagnostic FWHM", msg)
            return

        if ev.button() != Qt.MouseButton.LeftButton:
            return
        jd = jd_from_fits_header(self.current_header)
        if jd is None:
            QMessageBox.warning(self, "T1", "Impossible de lire le JD dans le header.")
            return
        anchor = {
            "jd": float(jd),
            "ra_deg": float(sky.ra.deg),
            "dec_deg": float(sky.dec.deg),
        }
        n = len(self.image_files)
        idx = self.current_index
        if idx == 0 or self.session.manual_t1_anchor_first is None:
            self.session.manual_t1_anchor_first = anchor
            which = "première"
        elif idx >= n - 1 or self.session.manual_t1_anchor_last is None:
            self.session.manual_t1_anchor_last = anchor
            which = "dernière"
        else:
            # Image intermédiaire : remplace last si plus proche de la fin, sinon first
            if idx >= n // 2:
                self.session.manual_t1_anchor_last = anchor
                which = "dernière (mise à jour)"
            else:
                self.session.manual_t1_anchor_first = anchor
                which = "première (mise à jour)"
        if self.current_path is not None:
            self.session.astrometry_positions[self.current_path.name] = {
                **anchor,
                "jd_utc": anchor["jd"],
                "source": "manual_click",
            }
        self._clear_overlays()
        self._add_circle(x_c, y_c, 20, "#E0A03A")
        self._refresh_anchor_label()
        self._log(
            f"Ancre T1 ({which}) @ {self.current_path.name if self.current_path else '?'} "
            f"RA={anchor['ra_deg']:.6f} Dec={anchor['dec_deg']:.6f}"
        )

    def _refresh_anchor_label(self) -> None:
        a1 = self.session.manual_t1_anchor_first
        a2 = self.session.manual_t1_anchor_last
        parts = []
        if a1:
            parts.append(f"1ʳᵉ JD={a1['jd']:.5f}")
        if a2:
            parts.append(f"dernière JD={a2['jd']:.5f}")
        self.t1_status.setText("Ancres : " + (" · ".join(parts) if parts else "—"))

    def _fetch_horizons(self) -> None:
        self._sync_ids_to_session()
        tid = self.asteroid_id.text().strip()
        if not tid:
            QMessageBox.warning(self, "Horizons", "Indiquez l'ID astéroïde.")
            return
        if not self.image_files:
            QMessageBox.warning(self, "Horizons", "Chargez d'abord un dossier FITS.")
            return
        try:
            loc = horizons_location(self.obs_code.text())
            tr = observation_time_range(self.image_files)
            if tr is None:
                if self.current_header is None:
                    raise ValueError("Pas de plage temporelle (headers).")
                jd = jd_from_fits_header(self.current_header)
                if jd is None or Time is None:
                    raise ValueError("Pas de DATE-OBS / JD.")
                t_obs = Time(jd, format="jd", scale="utc")
                import astropy.units as u

                t_start, t_stop = t_obs - 1.5 * u.hour, t_obs + 1.5 * u.hour
            else:
                t_start, t_stop = tr
        except Exception as exc:
            QMessageBox.critical(self, "Horizons", str(exc))
            return

        self._log(f"Horizons {tid}…")
        step = self.eph_step.text().strip() or "2m"

        def work():
            return fetch_horizons_ephemeris(
                tid, location=loc, t_start=t_start, t_stop=t_stop, step=step
            )

        def ok(tab):
            self.session.ephemeris_data = tab
            self.session.ephemeris_from_json_archive = False
            self.session.ephemeris_source_label = f"Horizons ({tid}, {len(tab)} pts)"
            self.eph_status.setText(self.session.ephemeris_source_label)
            self._log(f"OK Horizons : {len(tab)} points.")
            QMessageBox.information(self, "Horizons", f"{len(tab)} points éphémérides.")

        def err(msg: str):
            self._log(f"Horizons erreur : {msg}")
            QMessageBox.critical(self, "Horizons", msg)

        self._worker_pair = run_in_thread(work, on_finished=ok, on_error=err, parent=self)

    def _load_json_archive(self) -> None:
        start = ""
        if self.session.directory:
            start = str(Path(self.session.directory) / "rapports")
        path = get_open_file_name(
            self,
            "Archive observations JSON",
            start,
            "JSON (*_observations.json *.json);;Tous (*.*)",
        )
        if not path:
            return
        try:
            eph, positions, messages = load_observations_json(path)
        except Exception as exc:
            QMessageBox.critical(self, "JSON", str(exc))
            return
        self.session.ephemeris_data = eph
        self.session.ephemeris_from_json_archive = True
        self.session.ephemeris_source_label = f"JSON {Path(path).name}"
        self.session.astrometry_positions.update(positions)
        self.eph_status.setText(
            f"{self.session.ephemeris_source_label} — {len(positions)} positions"
        )
        if messages:
            self._log("Avertissements JSON :\n" + "\n".join(messages))
        self._log(f"Trajectoire JSON chargée ({len(positions)} images).")
        self._draw_t1_overlays()

    def _solve_current(self, *, batch: bool) -> None:
        if FastAstrometrySolver is None:
            QMessageBox.warning(self, "Astrométrie", "core.fast_astrometry indisponible.")
            return
        if not self.image_files:
            QMessageBox.warning(self, "Astrométrie", "Aucun FITS.")
            return
        paths = list(self.image_files) if batch else [self.current_path]
        paths = [p for p in paths if p is not None]
        method = self.method.currentData()
        skip_za = method == "classical"
        self._log(f"Solve {'batch' if batch else 'image'} ({method})…")

        def work():
            solver = FastAstrometrySolver(use_gpu=False)
            results = []
            for p in paths:
                with fits.open(p) as hdul:
                    data = np.asarray(hdul[0].data, dtype=float)
                    if data.ndim > 2:
                        data = np.squeeze(data)
                    if data.ndim > 2:
                        data = data[0]
                    header = hdul[0].header.copy()
                wcs_fitted, zero_rms, stats = solver.solve(
                    data, header, skip_zero_aperture=skip_za
                )
                # Mesure position T1 si connue (éphémérides / ancre) sinon centre FOV
                ra_deg = dec_deg = None
                jd = jd_from_fits_header(header)
                try:
                    if self.session.ephemeris_data is not None and jd is not None:
                        eph = self.session.ephemeris_data
                        ra_i = float(np.interp(jd, eph["datetime_jd"], eph["RA"]))
                        de_i = float(np.interp(jd, eph["datetime_jd"], eph["DEC"]))
                        from astropy.coordinates import SkyCoord
                        import astropy.units as u

                        sky = SkyCoord(ra_i * u.deg, de_i * u.deg, frame="icrs")
                        # Recalcule via WCS ajusté (mesure)
                        x, y = wcs_fitted.world_to_pixel(sky)
                        sky2 = wcs_fitted.pixel_to_world(float(x), float(y))
                        ra_deg = float(sky2.ra.deg)
                        dec_deg = float(sky2.dec.deg)
                    elif p.name in self.session.astrometry_positions:
                        prev = self.session.astrometry_positions[p.name]
                        ra_deg = float(prev["ra_deg"])
                        dec_deg = float(prev["dec_deg"])
                except Exception as exc:
                    logger.debug("Position T1 post-solve : %s", exc)
                # Écrit RMS dans header mémoire + fichier solved optionnel non écrit (5b1)
                header["ASTRRMS"] = (float(stats.get("rms", zero_rms) or zero_rms), "RMS arcsec")
                header["ASTRMSZ"] = (
                    float(stats.get("rms_zero_aperture", zero_rms) or zero_rms),
                    "RMS ZA",
                )
                header["ASTRCOR"] = (float(stats.get("rms_corr", 0.0) or 0.0), "rmsCorr")
                date_obs = None
                if jd is not None and Time is not None:
                    date_obs = Time(jd, format="jd", scale="utc").isot
                za_series = []
                if isinstance(stats, dict):
                    raw = stats.get("zero_aperture_series") or []
                    if isinstance(raw, list):
                        za_series = [dict(s) for s in raw[:6]]
                results.append(
                    {
                        "filename": p.name,
                        "path": str(p),
                        "ra_deg": ra_deg,
                        "dec_deg": dec_deg,
                        "jd_utc": jd,
                        "date_obs": date_obs,
                        "rms_ra": float(stats.get("rms_ra", stats.get("rms", 0.2)) or 0.2),
                        "rms_dec": float(stats.get("rms_dec", stats.get("rms", 0.2)) or 0.2),
                        "rms_corr": float(stats.get("rms_corr", 0.0) or 0.0),
                        "zero_rms": float(zero_rms),
                        "notes": "e",
                        "wcs_valid": True,
                        "zero_aperture_series": za_series,
                    }
                )
            return results

        def ok(results):
            for obs in results:
                if obs.get("ra_deg") is not None:
                    self.session.astrometry_positions[obs["filename"]] = {
                        "ra_deg": obs["ra_deg"],
                        "dec_deg": obs["dec_deg"],
                        "jd_utc": obs.get("jd_utc"),
                        "source": "fast_astrometry",
                        "rms_ra": obs.get("rms_ra"),
                        "rms_dec": obs.get("rms_dec"),
                        "rms_corr": obs.get("rms_corr"),
                    }
                series = obs.get("zero_aperture_series") or []
                if series:
                    key = str(Path(obs["path"]).resolve())
                    self.session.zero_aperture_series[key] = list(series)
            n_za = sum(1 for o in results if o.get("zero_aperture_series"))
            self._log(f"Solve terminé : {len(results)} image(s), séries ZA : {n_za}.")
            self._draw_t1_overlays()
            QMessageBox.information(
                self,
                "Astrométrie",
                f"{len(results)} image(s) traitée(s).\n"
                f"Positions stockées : {sum(1 for o in results if o.get('ra_deg') is not None)}.\n"
                f"Séries ZA : {n_za} (tableau ZA).",
            )

        def err(msg: str):
            self._log(f"Solve erreur : {msg}")
            QMessageBox.critical(self, "Astrométrie", msg)

        self._worker_pair = run_in_thread(work, on_finished=ok, on_error=err, parent=self)

    def _export_ades(self) -> None:
        self._sync_ids_to_session()
        if not self.session.directory:
            QMessageBox.warning(self, "Export", "Chargez un dossier.")
            return
        observations = []
        for p in self.image_files:
            pos = self.session.astrometry_positions.get(p.name)
            if not pos or pos.get("ra_deg") is None:
                # Essayer header
                try:
                    with fits.open(p) as hdul:
                        jd = jd_from_fits_header(hdul[0].header)
                except Exception:
                    jd = None
                continue
            jd = pos.get("jd_utc")
            date_obs = None
            if jd is not None and Time is not None:
                date_obs = Time(float(jd), format="jd", scale="utc").isot
            observations.append(
                {
                    "filename": p.name,
                    "ra_deg": float(pos["ra_deg"]),
                    "dec_deg": float(pos["dec_deg"]),
                    "jd_utc": jd,
                    "date_obs": date_obs,
                    "rms_ra": float(pos.get("rms_ra", 0.2) or 0.2),
                    "rms_dec": float(pos.get("rms_dec", 0.2) or 0.2),
                    "rms_corr": float(pos.get("rms_corr", 0.0) or 0.0),
                    "notes": "e",
                    "wcs_valid": True,
                }
            )
        if not observations:
            QMessageBox.warning(
                self,
                "Export",
                "Aucune position T1 disponible.\n"
                "Cliquez T1, chargez un JSON, ou lancez un solve avec éphémérides.",
            )
            return
        try:
            ades = write_ades_psv(
                observations,
                directory=self.session.directory,
                asteroid_id=self.asteroid_id.text().strip() or "UNKNOWN",
                obs_code=self.obs_code.text().strip(),
            )
            js = write_observations_json(
                observations,
                directory=self.session.directory,
                asteroid_id=self.asteroid_id.text().strip() or "UNKNOWN",
                obs_code=self.obs_code.text().strip(),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Export", str(exc))
            return
        self._log(f"ADES : {ades}\nJSON : {js}")
        QMessageBox.information(self, "Export", f"Écrits :\n{ades}\n{js}")

    def _open_za_table(self) -> None:
        self._sync_ids_to_session()
        if not self.image_files:
            QMessageBox.warning(self, "ZA", "Chargez d'abord un dossier FITS.")
            return
        from gui_qt.asteroid_photometry.za_table import ZeroApertureTableDialog

        dlg = ZeroApertureTableDialog(
            self.session,
            self.image_files,
            asteroid_id=self.asteroid_id.text().strip() or "UNKNOWN",
            obs_code=self.obs_code.text().strip(),
            parent=self,
        )
        dlg.exec()

    def _open_kbmod(self) -> None:
        self._sync_ids_to_session()
        if not self.session.directory or not self.image_files:
            QMessageBox.warning(self, "KBMOD", "Chargez d'abord un dossier d'images FITS.")
            return
        from gui_qt.asteroid_photometry.kbmod_dialog import KbmodWslDialog

        def on_t1(cand: dict) -> None:
            self._apply_kbmod_candidate(cand)

        dlg = KbmodWslDialog(
            self.session.directory,
            self.image_files,
            on_select_t1=on_t1,
            parent=self,
        )
        dlg.exec()

    def _apply_kbmod_candidate(self, cand: dict) -> None:
        """Pose le candidat KBMOD comme T1 + ancres first/last (pour batch)."""
        ra = float(cand.get("ra_deg", 0))
        dec = float(cand.get("dec_deg", 0))
        x0 = float(cand.get("x0", 0))
        y0 = float(cand.get("y0", 0))
        vx = float(cand.get("vx_px_per_day", 0))
        vy = float(cand.get("vy_px_per_day", 0))
        jd_ref = float(cand.get("jd_ref", 0) or 0)
        if fits is None or WCS is None:
            QMessageBox.warning(self, "KBMOD", "astropy indisponible pour appliquer T1.")
            return
        try:
            from astropy.coordinates import SkyCoord
            import astropy.units as u

            first = self.image_files[0]
            last = self.image_files[-1]
            with fits.open(first) as h1:
                jd_first = jd_from_fits_header(h1[0].header) or 0.0
                wcs_first = WCS(h1[0].header)
            with fits.open(last) as h2:
                jd_last = jd_from_fits_header(h2[0].header) or 0.0
                wcs_last = WCS(h2[0].header)
            dt_days = (jd_last - jd_ref) if jd_ref else (jd_last - jd_first)
            x_last = x0 + vx * dt_days
            y_last = y0 + vy * dt_days
            sky_first = wcs_first.pixel_to_world(x0, y0)
            sky_last = wcs_last.pixel_to_world(x_last, y_last)
            self.session.manual_t1_anchor_first = {
                "jd": float(jd_first),
                "ra_deg": float(sky_first.ra.deg),
                "dec_deg": float(sky_first.dec.deg),
            }
            self.session.manual_t1_anchor_last = {
                "jd": float(jd_last),
                "ra_deg": float(sky_last.ra.deg),
                "dec_deg": float(sky_last.dec.deg),
            }
            target = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame="icrs")
            self.session.target_coord = target
            self.session.astrometry_positions[first.name] = {
                "ra_deg": float(sky_first.ra.deg),
                "dec_deg": float(sky_first.dec.deg),
                "jd_utc": float(jd_first),
                "source": "kbmod",
            }
            self.session.selections = [
                {"label": "T1", "coord": target, "r_ap": 8.0, "r_in": 12.0, "r_out": 18.0}
            ]
        except Exception as exc:
            logger.exception("Ancres KBMOD")
            QMessageBox.critical(self, "KBMOD", str(exc))
            return
        self._refresh_anchor_label()
        self._draw_t1_overlays()
        self._log("KBMOD : candidat défini comme T1 + ancres first/last.")
        QMessageBox.information(
            self,
            "KBMOD",
            "Candidat défini comme T1.\nAjoutez des comparateurs (SET-UP) puis lancez le batch.",
        )

    def _first(self) -> None:
        self._load_at(0)

    def _prev(self) -> None:
        self._load_at(self.current_index - 1)

    def _next(self) -> None:
        self._load_at(self.current_index + 1)

    def _last(self) -> None:
        if self.image_files:
            self._load_at(len(self.image_files) - 1)

    def _toggle_play(self) -> None:
        self._auto_play = not self._auto_play
        if self._auto_play:
            self.play_btn.setText("Stop")
            self._play_timer.start(self.delay.value())
        else:
            self.play_btn.setText("Auto")
            self._play_timer.stop()

    def _auto_next(self) -> None:
        if not self.image_files:
            return
        nxt = self.current_index + 1
        if nxt >= len(self.image_files):
            nxt = 0
        self._load_at(nxt)
