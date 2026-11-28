# -*- coding: utf-8 -*-
"""Tableau zéro-ouverture Qt (phase 5b2) — 6 ouvertures / image, sélection, ADES ZA0."""

from __future__ import annotations

import csv
import logging
import os
import webbrowser
from pathlib import Path
from typing import Any, Optional

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_qt.asteroid_photometry.ades_export import rapports_dir, write_ades_psv
from gui_qt.asteroid_photometry.session import AsteroidSession
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

COLS = ("image", "obsTime", "photAp", "ra", "dec", "rmsRA", "rmsDec", "rmsFit", "selected")


def _image_key(path: Path | str) -> str:
    return str(Path(path).resolve())


def _fit_intercept(x_vals, y_vals, w_vals=None) -> float:
    x = np.asarray(x_vals, dtype=float)
    y = np.asarray(y_vals, dtype=float)
    if x.size == 0 or y.size == 0:
        return 0.0
    if x.size == 1:
        return float(y[0])
    try:
        if w_vals is not None:
            w = 1.0 / np.maximum(np.asarray(w_vals, dtype=float), 1e-10)
            coeff = np.polyfit(x, y, 1, w=w)
        else:
            coeff = np.polyfit(x, y, 1)
        return float(coeff[1])
    except Exception:
        return float(np.mean(y))


def _deviant_threshold(values: list[float]) -> Optional[float]:
    arr = np.asarray([v for v in values if v is not None and np.isfinite(v)], dtype=float)
    if arr.size == 0:
        return None
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - med)))
    if mad <= 0:
        return float(np.percentile(arr, 85))
    return med + 2.5 * 1.4826 * mad


def build_za_rows(
    image_files: list[Path],
    session: AsteroidSession,
) -> list[dict[str, Any]]:
    """Une ligne par image × ouverture (max 6), depuis ``session.zero_aperture_series``."""
    rows: list[dict[str, Any]] = []
    series_map = session.zero_aperture_series
    for img_path in image_files:
        name = img_path.name
        key = _image_key(img_path)
        pos = session.astrometry_positions.get(name, {})
        obs_time = ""
        jd = pos.get("jd_utc")
        if jd is not None:
            try:
                from astropy.time import Time

                obs_time = Time(float(jd), format="jd", scale="utc").isot
            except Exception:
                obs_time = str(jd)
        ra = pos.get("ra_deg")
        dec = pos.get("dec_deg")
        series = series_map.get(key) or series_map.get(name) or []
        if not series:
            for ap in np.linspace(2.0, 8.0, 6):
                rows.append(
                    {
                        "image": name,
                        "image_key": key,
                        "obsTime": obs_time,
                        "photAp": float(ap),
                        "ra": ra,
                        "dec": dec,
                        "rmsRA": float(pos.get("rms_ra", 0.2) or 0.2),
                        "rmsDec": float(pos.get("rms_dec", 0.2) or 0.2),
                        "rmsFit": float(pos.get("rms_ra", 0.2) or 0.2),
                        "selected": True,
                        "mean_residual_ra_arcsec": 0.0,
                        "mean_residual_dec_arcsec": 0.0,
                    }
                )
            continue
        for item in series[:6]:
            rows.append(
                {
                    "image": name,
                    "image_key": key,
                    "obsTime": obs_time,
                    "photAp": float(item.get("phot_ap", 0.0)),
                    "ra": ra,
                    "dec": dec,
                    "rmsRA": float(item.get("rms_ra", pos.get("rms_ra", 0.2)) or 0.2),
                    "rmsDec": float(item.get("rms_dec", pos.get("rms_dec", 0.2)) or 0.2),
                    "rmsFit": float(item.get("rms_fit", pos.get("rms_ra", 0.2)) or 0.2),
                    "selected": bool(item.get("selected", True)),
                    "mean_residual_ra_arcsec": float(
                        item.get("mean_residual_ra_arcsec", 0.0) or 0.0
                    ),
                    "mean_residual_dec_arcsec": float(
                        item.get("mean_residual_dec_arcsec", 0.0) or 0.0
                    ),
                }
            )
    return rows


def sync_row_selection_to_session(session: AsteroidSession, row: dict[str, Any]) -> None:
    key = row.get("image_key") or ""
    series = session.zero_aperture_series.get(key)
    if not series:
        # Essai par nom de fichier
        for k, s in session.zero_aperture_series.items():
            if Path(k).name == row.get("image"):
                series = s
                key = k
                break
    if not series:
        return
    phot_ap = float(row.get("photAp", 0.0))
    best_idx = None
    best_dist = None
    for i, s in enumerate(series):
        d = abs(float(s.get("phot_ap", 0.0)) - phot_ap)
        if best_dist is None or d < best_dist:
            best_dist = d
            best_idx = i
    if best_idx is not None:
        series[best_idx]["selected"] = bool(row.get("selected", True))


def compute_za0_extrapolated(
    image_files: list[Path],
    session: AsteroidSession,
) -> list[dict[str, Any]]:
    """Une observation par image, extrapolation à ouverture 0 (selected=1 uniquement)."""
    out: list[dict[str, Any]] = []
    for img_path in image_files:
        name = img_path.name
        key = _image_key(img_path)
        pos = session.astrometry_positions.get(name)
        if not pos or pos.get("ra_deg") is None:
            continue
        series = session.zero_aperture_series.get(key) or session.zero_aperture_series.get(name) or []
        if not series:
            continue
        selected = [s for s in series[:6] if bool(s.get("selected", True))]
        if not selected:
            continue
        ap = [float(s.get("phot_ap", 0.0)) for s in selected]
        rms_fit = [float(s.get("rms_fit", 0.2)) for s in selected]
        rms_ra = [float(s.get("rms_ra", 0.2)) for s in selected]
        rms_dec = [float(s.get("rms_dec", 0.2)) for s in selected]
        res_ra = [float(s.get("mean_residual_ra_arcsec", 0.0)) for s in selected]
        res_dec = [float(s.get("mean_residual_dec_arcsec", 0.0)) for s in selected]
        offset_ra0 = _fit_intercept(ap, res_ra, rms_fit)
        offset_dec0 = _fit_intercept(ap, res_dec, rms_fit)
        rms_ra0 = max(0.0, _fit_intercept(ap, rms_ra, rms_fit))
        rms_dec0 = max(0.0, _fit_intercept(ap, rms_dec, rms_fit))
        ra_base = float(pos["ra_deg"])
        dec_base = float(pos["dec_deg"])
        cos_dec = np.cos(np.radians(dec_base))
        if abs(cos_dec) < 1e-8:
            cos_dec = 1e-8
        ra0 = ra_base - (offset_ra0 / (3600.0 * cos_dec))
        dec0 = dec_base - (offset_dec0 / 3600.0)
        jd = pos.get("jd_utc")
        date_obs = None
        if jd is not None:
            try:
                from astropy.time import Time

                date_obs = Time(float(jd), format="jd", scale="utc").isot
            except Exception:
                date_obs = None
        out.append(
            {
                "filename": name,
                "ra_deg": float(ra0),
                "dec_deg": float(dec0),
                "jd_utc": jd,
                "date_obs": date_obs,
                "rms_ra": float(rms_ra0),
                "rms_dec": float(rms_dec0),
                "rms_corr": float(pos.get("rms_corr", 0.0) or 0.0),
                "notes": "e",
                "remarks": f"ZA0 extrapolation ({len(selected)} apertures)",
                "wcs_valid": True,
            }
        )
    return out


def export_za_table_csv(
    rows: list[dict[str, Any]],
    *,
    directory: str | Path,
    asteroid_id: str,
) -> Path:
    out = rapports_dir(directory) / f"{asteroid_id}_ZA_table_complete.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(list(COLS))
        for r in rows:
            w.writerow(
                [
                    r.get("image", ""),
                    r.get("obsTime", ""),
                    f"{float(r.get('photAp', 0)):.4f}",
                    "" if r.get("ra") is None else f"{float(r['ra']):.8f}",
                    "" if r.get("dec") is None else f"{float(r['dec']):.8f}",
                    f"{float(r.get('rmsRA', 0)):.4f}",
                    f"{float(r.get('rmsDec', 0)):.4f}",
                    f"{float(r.get('rmsFit', 0)):.4f}",
                    "1" if r.get("selected") else "0",
                ]
            )
    return out


class ZeroApertureTableDialog(QDialog):
    """Fenêtre tableau ZA interactif (double-clic colonne selected)."""

    def __init__(
        self,
        session: AsteroidSession,
        image_files: list[Path],
        *,
        asteroid_id: str = "UNKNOWN",
        obs_code: str = "XXX",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.image_files = list(image_files)
        self.asteroid_id = (asteroid_id or "UNKNOWN").strip() or "UNKNOWN"
        self.obs_code = (obs_code or "XXX").strip().upper() or "XXX"
        self.rows: list[dict[str, Any]] = []
        self.setWindowTitle("Tableau Astrométrie Zéro-Ouverture")
        self.resize(1100, 420)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        hint = QLabel(
            "Colonnes : image, obsTime, photAp, ra, dec, rmsRA, rmsDec, rmsFit, selected. "
            "Double-clic sur « selected » pour basculer 0/1. Lignes déviantes surlignées."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(muted_label_qss())
        root.addWidget(hint)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(list(COLS))
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        root.addWidget(self.table, stretch=1)

        row = QHBoxLayout()
        for text, slot in (
            ("Export ADES ZA0 extrapolé", self._export_za0),
            ("Export tableau CSV", self._export_csv),
            ("Tout sélectionner", lambda: self._set_all(True)),
            ("Tout désélectionner", lambda: self._set_all(False)),
            ("Rafraîchir", self.refresh),
            ("Ouvrir rapports", self._open_rapports),
            ("Fermer", self.accept),
        ):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        root.addLayout(row)

    def refresh(self) -> None:
        self.rows = build_za_rows(self.image_files, self.session)
        thr = _deviant_threshold([float(r["rmsFit"]) for r in self.rows])
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        deviant_bg = QColor("#5a3030")
        for i, r in enumerate(self.rows):
            vals = [
                r.get("image", ""),
                r.get("obsTime", ""),
                f"{float(r.get('photAp', 0)):.2f}",
                "" if r.get("ra") is None else f"{float(r['ra']):.6f}",
                "" if r.get("dec") is None else f"{float(r['dec']):.6f}",
                f"{float(r.get('rmsRA', 0)):.3f}",
                f"{float(r.get('rmsDec', 0)):.3f}",
                f"{float(r.get('rmsFit', 0)):.3f}",
                "1" if r.get("selected") else "0",
            ]
            is_dev = thr is not None and np.isfinite(r["rmsFit"]) and r["rmsFit"] >= thr
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if is_dev:
                    item.setBackground(deviant_bg)
                self.table.setItem(i, c, item)
        self.table.resizeColumnsToContents()

    def _on_double_click(self, row: int, col: int) -> None:
        if col != 8 or row < 0 or row >= len(self.rows):
            return
        self.rows[row]["selected"] = not bool(self.rows[row].get("selected", True))
        sync_row_selection_to_session(self.session, self.rows[row])
        item = self.table.item(row, 8)
        if item is not None:
            item.setText("1" if self.rows[row]["selected"] else "0")

    def _set_all(self, selected: bool) -> None:
        for r in self.rows:
            r["selected"] = selected
            sync_row_selection_to_session(self.session, r)
        self.refresh()

    def _export_csv(self) -> None:
        if not self.session.directory:
            QMessageBox.warning(self, "ZA", "Aucun dossier actif.")
            return
        if not self.rows:
            self.rows = build_za_rows(self.image_files, self.session)
        try:
            path = export_za_table_csv(
                self.rows,
                directory=self.session.directory,
                asteroid_id=self.asteroid_id,
            )
        except Exception as exc:
            QMessageBox.critical(self, "ZA", str(exc))
            return
        QMessageBox.information(self, "ZA", f"CSV écrit :\n{path}")

    def _export_za0(self) -> None:
        if not self.session.directory:
            QMessageBox.warning(self, "ZA0", "Aucun dossier actif.")
            return
        # Sync selections from table first
        for r in self.rows:
            sync_row_selection_to_session(self.session, r)
        try:
            export_za_table_csv(
                self.rows or build_za_rows(self.image_files, self.session),
                directory=self.session.directory,
                asteroid_id=self.asteroid_id,
            )
            obs = compute_za0_extrapolated(self.image_files, self.session)
            if not obs:
                QMessageBox.warning(
                    self,
                    "ZA0",
                    "Aucune observation extrapolée.\n"
                    "Lancez un solve ZA0 puis cochez selected=1 dans le tableau.",
                )
                return
            csv_path = rapports_dir(self.session.directory) / f"{self.asteroid_id}_ZA0_extrapolated.csv"
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                if obs:
                    w = csv.DictWriter(f, fieldnames=list(obs[0].keys()))
                    w.writeheader()
                    w.writerows(obs)
            ades = write_ades_psv(
                obs,
                directory=self.session.directory,
                asteroid_id=self.asteroid_id,
                obs_code=self.obs_code,
                output_filename=f"{self.asteroid_id}_ADES_final_MPC_ZA0.psv",
            )
        except Exception as exc:
            logger.exception("Export ZA0")
            QMessageBox.critical(self, "ZA0", str(exc))
            return
        QMessageBox.information(
            self,
            "ZA0",
            f"Résultat ZA(0) :\n- {csv_path}\n- {ades}",
        )

    def _open_rapports(self) -> None:
        if not self.session.directory:
            return
        d = rapports_dir(self.session.directory)
        try:
            os.startfile(str(d))  # type: ignore[attr-defined]
        except Exception:
            webbrowser.open(d.as_uri())
