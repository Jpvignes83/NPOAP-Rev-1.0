# -*- coding: utf-8 -*-
"""Dialogue détection KBMOD via WSL (phase 5b2) — pas de Tk, accroche scripts/kbmod_wsl_detect.py."""

from __future__ import annotations

import csv
import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

KBMOD_PROFILES = {
    "Astéroïde lent (ceinture)": {
        "vmin": 0.02,
        "vmax": 80.0,
        "min_lh": 6.0,
        "static_mask": False,
    },
    "NEO rapide": {
        "vmin": 1.0,
        "vmax": 300.0,
        "min_lh": 12.0,
        "static_mask": True,
    },
}


def _wsl_available() -> bool:
    return shutil.which("wsl") is not None


def _default_pixel_scale(fits_path: Optional[Path]) -> float:
    scale = 1.0
    try:
        import config

        cfg = config.EQUIPMENT_OBSERVATION.get("pixel_scale_arcsec")
        if cfg is not None and float(cfg) > 0:
            scale = float(cfg)
    except Exception:
        pass
    if (scale <= 0 or scale == 1.0) and fits_path is not None and fits_path.is_file():
        try:
            from astropy.io import fits
            from astropy.wcs import WCS
            from astropy.wcs.utils import proj_plane_pixel_scales
            import astropy.units as u

            with fits.open(fits_path) as hdul:
                wcs = WCS(hdul[0].header)
                scales = proj_plane_pixel_scales(wcs)
                scale = float(np.mean(scales).to(u.arcsec).value)
                if not np.isfinite(scale) or scale <= 0:
                    scale = 1.0
        except Exception as exc:
            logger.debug("Échelle KBMOD depuis WCS : %s", exc)
    return scale


def _parse_candidates_csv(path: Path) -> list[dict[str, Any]]:
    res: list[dict[str, Any]] = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            res.append(
                {
                    "ra_deg": float(row.get("ra_deg", 0)),
                    "dec_deg": float(row.get("dec_deg", 0)),
                    "x0": float(row.get("x0", 0)),
                    "y0": float(row.get("y0", 0)),
                    "vx_px_per_day": float(row.get("vx_px_per_day", 0)),
                    "vy_px_per_day": float(row.get("vy_px_per_day", 0)),
                    "likelihood": float(row.get("likelihood", 0)),
                    "jd_ref": float(row.get("jd_ref", 0)),
                }
            )
    return res


class KbmodWslDialog(QDialog):
    """Paramètres + lancement ``wsl python scripts/kbmod_wsl_detect.py``."""

    def __init__(
        self,
        directory: str,
        image_files: list[Path],
        *,
        on_select_t1: Callable[[dict[str, Any]], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.directory = directory
        self.image_files = list(image_files)
        self.on_select_t1 = on_select_t1
        self._results: list[dict[str, Any]] = []
        self._worker_pair = None
        self.setWindowTitle("Détection KBMOD (via WSL)")
        self.resize(740, 520)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        head = QLabel(
            f"Dossier : {self.directory}\n"
            f"{len(self.image_files)} FITS — exécution sous WSL "
            f"(script scripts/kbmod_wsl_detect.py)."
        )
        head.setWordWrap(True)
        root.addWidget(head)

        limit = QLabel(
            "Prérequis : WSL + Python avec le module ``kbmod`` (souvent conda astroenv "
            "sous Linux) et idéalement GPU CUDA. Voir docs/INSTALL_KBMOD_WSL.md. "
            "Si WSL ou kbmod manque, le message d'erreur ci-dessous l'indique clairement."
        )
        limit.setWordWrap(True)
        limit.setStyleSheet(muted_label_qss())
        root.addWidget(limit)

        if not _wsl_available():
            warn = QLabel(
                "WSL introuvable dans le PATH Windows — la détection ne pourra pas démarrer."
            )
            warn.setWordWrap(True)
            warn.setStyleSheet("color: #e08060;")
            root.addWidget(warn)

        params = QGroupBox("Paramètres")
        form = QFormLayout(params)
        scale0 = _default_pixel_scale(self.image_files[0] if self.image_files else None)
        self.vmin = QLineEdit("0.02")
        self.vmax = QLineEdit("60.0")
        self.scale = QLineEdit(f"{scale0:.4f}")
        self.max_res = QLineEdit("200")
        self.min_lh = QLineEdit("10.0")
        self.use_gpu = QCheckBox("Utiliser GPU (CUDA sous WSL)")
        self.static_mask = QCheckBox("Masque statique robuste")
        form.addRow("Vitesse min (\"/min)", self.vmin)
        form.addRow("Vitesse max (\"/min)", self.vmax)
        form.addRow("Échelle (\"/px)", self.scale)
        form.addRow("Max candidats", self.max_res)
        form.addRow("Seuil LH min", self.min_lh)
        form.addRow(self.use_gpu)
        form.addRow(self.static_mask)

        prof_row = QHBoxLayout()
        self.profile = QComboBox()
        self.profile.addItems(list(KBMOD_PROFILES.keys()))
        self.profile.currentTextChanged.connect(self._apply_profile)
        btn_prof = QPushButton("Appliquer profil")
        btn_prof.clicked.connect(self._apply_profile)
        prof_row.addWidget(self.profile)
        prof_row.addWidget(btn_prof)
        form.addRow("Profil cible", prof_row)
        root.addWidget(params)
        self._apply_profile()

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        root.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet(muted_label_qss())
        root.addWidget(self.status)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["RA", "Dec", "v_px/j", "likelihood"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        root.addWidget(self.table, stretch=1)

        btns = QHBoxLayout()
        btn_run = QPushButton("Lancer la détection")
        btn_run.clicked.connect(self._run)
        btns.addWidget(btn_run)
        btn_t1 = QPushButton("Sélectionner comme T1")
        btn_t1.clicked.connect(self._select_t1)
        btns.addWidget(btn_t1)
        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_close)
        root.addLayout(btns)

    def _apply_profile(self, *_a) -> None:
        preset = KBMOD_PROFILES.get(self.profile.currentText())
        if not preset:
            return
        self.vmin.setText(str(preset["vmin"]))
        self.vmax.setText(str(preset["vmax"]))
        self.min_lh.setText(str(preset["min_lh"]))
        self.static_mask.setChecked(bool(preset.get("static_mask", True)))

    def _fill_table(self, res: list[dict[str, Any]]) -> None:
        self.table.setRowCount(0)
        self.table.setRowCount(len(res))
        for i, r in enumerate(res):
            v = (float(r.get("vx_px_per_day", 0)) ** 2 + float(r.get("vy_px_per_day", 0)) ** 2) ** 0.5
            vals = [
                f"{float(r.get('ra_deg', 0)):.6f}",
                f"{float(r.get('dec_deg', 0)):.6f}",
                f"{v:.2f}",
                f"{float(r.get('likelihood', 0)):.4f}",
            ]
            for c, vtxt in enumerate(vals):
                item = QTableWidgetItem(vtxt)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(i, c, item)

    def _run(self) -> None:
        if not self.directory or not self.image_files:
            QMessageBox.warning(self, "KBMOD", "Chargez d'abord un dossier d'images FITS.")
            return
        if not _wsl_available():
            QMessageBox.warning(
                self,
                "KBMOD",
                "WSL n'est pas installé ou introuvable dans le PATH.\n"
                "Installez WSL puis kbmod sous Linux (docs/INSTALL_KBMOD_WSL.md).",
            )
            self.status.setText("ERREUR : WSL introuvable.")
            return

        directory = self.directory
        try:
            vmin = float(self.vmin.text().replace(",", "."))
            vmax = float(self.vmax.text().replace(",", "."))
            scale = float(self.scale.text().replace(",", "."))
            max_res = int(float(self.max_res.text()))
            min_lh = float(self.min_lh.text().replace(",", "."))
        except ValueError:
            QMessageBox.warning(self, "KBMOD", "Paramètres numériques invalides.")
            return
        use_gpu = self.use_gpu.isChecked()
        static_mask = self.static_mask.isChecked()

        self.progress.setValue(5)
        self.status.setText("Lancement de KBMOD sous WSL…")

        def work():
            project_root = Path(__file__).resolve().parents[2]
            script_path = project_root / "scripts" / "kbmod_wsl_detect.py"
            if not script_path.is_file():
                raise RuntimeError(
                    f"Script introuvable : {script_path}. Voir docs/INSTALL_KBMOD_WSL.md."
                )
            from utils.wsl_utils import windows_path_to_wsl

            try:
                import importlib
                import config as cfg

                importlib.reload(cfg)
                python_wsl = getattr(cfg, "KBMOD_WSL_PYTHON", "python3")
            except Exception:
                python_wsl = "python3"

            cmd = [
                "wsl",
                python_wsl,
                windows_path_to_wsl(script_path),
                windows_path_to_wsl(directory),
                "--vmin",
                str(vmin),
                "--vmax",
                str(vmax),
                "--scale",
                str(scale),
                "--max-results",
                str(max_res),
                "--min-lh",
                str(min_lh),
            ]
            if not static_mask:
                cmd.append("--no-static-mask")
            if use_gpu:
                cmd.append("--gpu")
            logger.info("KBMOD WSL: %s …", " ".join(cmd[:4]))
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
            if proc.returncode != 0:
                err = (proc.stderr or "").strip()
                out = (proc.stdout or "").strip()
                msg = err or out or f"Code sortie {proc.returncode}"
                if proc.returncode == 9:
                    msg = (
                        "Processus tué (SIGKILL) — souvent OOM sous WSL. "
                        "Réduisez le nombre d'images ou augmentez la RAM WSL. "
                        + msg
                    )
                if "No module named 'kbmod'" in msg:
                    msg = (
                        f"Le Python WSL ({python_wsl}) n'a pas le module kbmod. "
                        "Dans WSL : conda activate astroenv, puis "
                        "cd ~/kbmod && pip install -e . "
                        f"Voir config.KBMOD_WSL_PYTHON. Détail : {msg[:200]}"
                    )
                raise RuntimeError(msg)
            csv_path = Path(directory) / "kbmod_candidates.csv"
            if not csv_path.is_file():
                raise RuntimeError(
                    "Aucun fichier kbmod_candidates.csv produit par le script WSL."
                )
            return _parse_candidates_csv(csv_path)

        def ok(res: list):
            self._results = list(res or [])
            self._fill_table(self._results)
            self.progress.setValue(100)
            self.status.setText(f"Terminé — {len(self._results)} candidats.")
            if not self._results:
                self.status.setText(
                    "0 candidats. Vérifiez Vitesse max, Échelle, et les logs KBMOD."
                )

        def err(msg: str):
            self.progress.setValue(0)
            self.status.setText("ERREUR : " + msg[:400])
            QMessageBox.critical(self, "KBMOD WSL", msg[:800])

        self._worker_pair = run_in_thread(work, on_finished=ok, on_error=err, parent=self)

    def _select_t1(self) -> None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows or not self._results:
            QMessageBox.information(
                self, "KBMOD", "Sélectionnez un candidat dans la liste."
            )
            return
        idx = rows[0].row()
        if idx < 0 or idx >= len(self._results):
            return
        cand = self._results[idx]
        if self.on_select_t1 is not None:
            try:
                self.on_select_t1(cand)
            except Exception as exc:
                logger.exception("on_select_t1 KBMOD")
                QMessageBox.critical(self, "KBMOD", str(exc))
                return
        self.accept()
