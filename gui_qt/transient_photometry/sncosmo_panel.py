# -*- coding: utf-8 -*-
"""Panneau sncosmo SN Ia (Qt) — port de gui.transient_sncosmo_dialog.TransientSncosmoPanel."""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_open_file_name
from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)


class SncosmoPanel(QWidget):
    """Charge un CSV (MJD, filtre Gaia, mag, erreur) et lance ``sncosmo.fit_lc``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._worker_refs: list = []
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        # Ascenseur vertical : le panneau SN Ia dépasse souvent la hauteur de fenêtre
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, 4, 0)

        hint = QLabel(
            "Uniquement pour les supernovae de type Ia — pas pour les autres classes."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(muted_label_qss() + " font-style: italic;")
        root.addWidget(hint)

        file_g = QGroupBox("Fichier")
        ff = QHBoxLayout(file_g)
        self.csv_edit = QLineEdit()
        ff.addWidget(self.csv_edit, 1)
        btn_browse = QPushButton("Parcourir…")
        btn_browse.clicked.connect(self._browse_csv)
        ff.addWidget(btn_browse)
        root.addWidget(file_g)

        cols_g = QGroupBox("Colonnes CSV")
        cf = QFormLayout(cols_g)
        self.col_mjd = QLineEdit("mjd")
        self.col_band = QLineEdit("band")
        self.col_mag = QLineEdit("mag")
        self.col_merr = QLineEdit("mag_err")
        self.delimiter = QLineEdit(",")
        self.delimiter.setMaximumWidth(40)
        cf.addRow("Temps (MJD) :", self.col_mjd)
        cf.addRow("Filtre (G / G_Bp / G_Rp) :", self.col_band)
        cf.addRow("Magnitude :", self.col_mag)
        cf.addRow("Erreur mag. :", self.col_merr)
        cf.addRow("Séparateur :", self.delimiter)
        root.addWidget(cols_g)

        phot_g = QGroupBox("Photométrie (sncosmo)")
        pf = QFormLayout(phot_g)
        self.zp_edit = QLineEdit("25.0")
        self.zpsys = QComboBox()
        self.zpsys.addItems(["ab", "vega"])
        pf.addRow("Zéro-point zp :", self.zp_edit)
        pf.addRow("Système :", self.zpsys)
        root.addWidget(phot_g)

        model_g = QGroupBox("Modèle et redshift")
        mf = QFormLayout(model_g)
        self.source = QComboBox()
        self.source.addItems(["salt2", "salt3"])
        self.fit_z = QCheckBox("Ajuster le redshift z")
        self.z_fixed = QLineEdit("0.05")
        z_row = QHBoxLayout()
        self.zmin = QLineEdit("0.01")
        self.zmax = QLineEdit("0.5")
        z_row.addWidget(self.zmin)
        z_row.addWidget(QLabel("—"))
        z_row.addWidget(self.zmax)
        z_w = QWidget()
        z_w.setLayout(z_row)
        mf.addRow("Source :", self.source)
        mf.addRow(self.fit_z)
        mf.addRow("z fixe :", self.z_fixed)
        mf.addRow("Bornes z (min, max) :", z_w)
        root.addWidget(model_g)

        mw_g = QGroupBox("Extinction MW (ligne de visée)")
        mwf = QFormLayout(mw_g)
        self.apply_mw = QCheckBox("Corriger extinction Galactique avant fit")
        self.ra_deg = QLineEdit()
        self.dec_deg = QLineEdit()
        self.ebv_mw = QLineEdit()
        btn_ebv = QPushButton("Récupérer E(B-V) (SFD)")
        btn_ebv.clicked.connect(self._fetch_mw_ebv)
        mwf.addRow(self.apply_mw)
        mwf.addRow("RA (deg) :", self.ra_deg)
        mwf.addRow("Dec (deg) :", self.dec_deg)
        mwf.addRow("E(B-V) MW :", self.ebv_mw)
        mwf.addRow(btn_ebv)
        root.addWidget(mw_g)

        btn_row = QHBoxLayout()
        self.run_btn = QPushButton("Lancer l’ajustement")
        self.run_btn.clicked.connect(self._run_fit)
        btn_row.addWidget(self.run_btn)
        btn_row.addStretch(1)
        root.addLayout(btn_row)

        root.addWidget(QLabel("Résultat"))
        self.result = QPlainTextEdit()
        self.result.setReadOnly(True)
        self.result.setMinimumHeight(120)
        self.result.setPlainText(
            "sncosmo est installé via requirements.txt (installation standard NPOAP).\n"
        )
        root.addWidget(self.result, 1)
        root.addStretch(0)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

    def _browse_csv(self) -> None:
        path = get_open_file_name(
            self,
            "CSV courbe de lumière",
            filter="CSV (*.csv);;Texte (*.txt);;Tous (*.*)",
        )
        if path:
            self.csv_edit.setText(path)

    def _fetch_mw_ebv(self) -> None:
        from core.sncosmo_sn_ia import get_mw_ebv_sfd

        try:
            ra = float(self.ra_deg.text().strip().replace(",", "."))
            dec = float(self.dec_deg.text().strip().replace(",", "."))
        except ValueError:
            QMessageBox.critical(self, "Coordonnées", "RA/Dec invalides (en degrés).")
            return
        try:
            ebv = get_mw_ebv_sfd(ra, dec)
            self.ebv_mw.setText(f"{ebv:.4f}")
            QMessageBox.information(self, "Extinction MW", f"E(B-V) (SFD) = {ebv:.4f}")
        except Exception as exc:
            logger.exception("Récupération E(B-V) MW")
            QMessageBox.critical(self, "Extinction MW", f"Échec récupération E(B-V):\n{exc}")

    def _run_fit(self) -> None:
        from core.sncosmo_sn_ia import (
            SNCOSMO_AVAILABLE,
            SNCOSMO_IMPORT_ERROR,
            apply_mw_extinction_correction_gaia,
            build_photometric_table,
            load_lc_csv,
            run_salt_fit,
        )

        if not SNCOSMO_AVAILABLE:
            QMessageBox.critical(
                self,
                "sncosmo absent",
                "Le module sncosmo n’est pas installé.\n\n"
                f"Détail : {SNCOSMO_IMPORT_ERROR or 'import impossible'}\n\n"
                "Installez le profil optionnel :\n"
                "  pip install -r requirements_install_optionnels.txt",
            )
            return

        path = self.csv_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "Fichier", "Choisissez un fichier CSV.")
            return

        try:
            zp = float(self.zp_edit.text().replace(",", "."))
        except ValueError:
            QMessageBox.critical(self, "Paramètre", "Zéro-point zp invalide.")
            return

        delim = self.delimiter.text().strip() or ","
        try:
            t, bands, mag, merr = load_lc_csv(
                path,
                col_time=self.col_mjd.text().strip(),
                col_band=self.col_band.text().strip(),
                col_mag=self.col_mag.text().strip(),
                col_mag_err=self.col_merr.text().strip(),
                delimiter=delim,
            )
            phot = build_photometric_table(
                t, bands, mag, merr, zp=zp, zpsys=self.zpsys.currentText().strip()
            )
        except Exception as exc:
            QMessageBox.critical(self, "CSV", str(exc))
            return

        correction_note = None
        if self.apply_mw.isChecked():
            ebv_txt = self.ebv_mw.text().strip()
            if not ebv_txt:
                QMessageBox.critical(
                    self,
                    "Extinction MW",
                    "Renseignez E(B-V) MW ou utilisez le bouton « Récupérer E(B-V) (SFD) ».",
                )
                return
            try:
                ebv_val = float(ebv_txt.replace(",", "."))
            except ValueError:
                QMessageBox.critical(self, "Extinction MW", "Valeur E(B-V) invalide.")
                return
            mag_corr = apply_mw_extinction_correction_gaia(mag, bands, ebv_val)
            try:
                phot = build_photometric_table(
                    t, bands, mag_corr, merr, zp=zp, zpsys=self.zpsys.currentText().strip()
                )
            except Exception as exc:
                QMessageBox.critical(self, "Extinction MW", f"Correction impossible : {exc}")
                return
            correction_note = f"Correction MW appliquée: E(B-V)={ebv_val:.4f} (Gaia G/BP/RP)"

        fit_z = self.fit_z.isChecked()
        z_fixed: float | None = None
        z_bounds = (0.001, 1.2)
        if fit_z:
            try:
                zlo = float(self.zmin.text().replace(",", "."))
                zhi = float(self.zmax.text().replace(",", "."))
            except ValueError:
                QMessageBox.critical(self, "Redshift", "Bornes z invalides.")
                return
            if zlo >= zhi:
                QMessageBox.critical(self, "Redshift", "z_min doit être < z_max.")
                return
            z_bounds = (zlo, zhi)
            try:
                z_fixed = float(self.z_fixed.text().replace(",", "."))
            except ValueError:
                z_fixed = None
        else:
            try:
                z_fixed = float(self.z_fixed.text().replace(",", "."))
            except ValueError:
                QMessageBox.critical(self, "Redshift", "Valeur de z fixe invalide.")
                return

        source = self.source.currentText().strip()
        self.run_btn.setEnabled(False)
        self.result.setPlainText("Ajustement en cours…\n")

        def task() -> dict[str, Any]:
            try:
                res = run_salt_fit(
                    phot,
                    source=source,
                    z_fixed=z_fixed,
                    fit_z=fit_z,
                    z_bounds=z_bounds,
                )
                if correction_note:
                    res["mw_correction"] = correction_note
                return res
            except Exception as exc:
                logger.exception("Fit sncosmo")
                return {"ok": False, "error": str(exc), "source": source}

        def on_finished(res: Any) -> None:
            self.run_btn.setEnabled(True)
            self.result.setPlainText(self._format_result(res if isinstance(res, dict) else {}))

        def on_error(msg: str) -> None:
            self.run_btn.setEnabled(True)
            self.result.setPlainText(f"Erreur : {msg}\n")

        th, wk = run_in_thread(task, on_finished=on_finished, on_error=on_error, parent=self)
        self._worker_refs.append((th, wk))

    def _format_result(self, res: dict) -> str:
        lines: list[str] = []
        if res.get("error"):
            lines.append("Erreur : " + str(res["error"]))
            lines.append("")
        lines.append(f"Modèle : {res.get('source', '')}")
        lines.append(f"Succès optimisation : {res.get('ok', False)}")
        if res.get("message"):
            lines.append(f"Message : {res['message']}")
        if res.get("mw_correction"):
            lines.append(str(res["mw_correction"]))
        dropped = res.get("dropped_bands") or []
        if dropped:
            lines.append(
                "Bandes rejetées (hors domaine spectral du modèle) : " + ", ".join(dropped)
            )
        chisq = res.get("chisq")
        ndof_val = res.get("ndof", -1)
        try:
            cq = float(chisq)
            if cq == cq:
                lines.append(f"chi² = {cq:.4f}   ndof = {ndof_val}")
        except (TypeError, ValueError):
            pass
        parms = res.get("parameters") or {}

        reliability_issues: list[str] = []
        try:
            if int(ndof_val) < 5:
                reliability_issues.append(f"ndof faible ({ndof_val} < 5)")
        except (TypeError, ValueError):
            reliability_issues.append("ndof invalide")
        c_val = parms.get("c")
        if c_val is not None:
            try:
                if abs(float(c_val)) > 1.0:
                    reliability_issues.append(f"|c| élevé ({float(c_val):.3g} > 1)")
            except (TypeError, ValueError):
                pass
        msg = str(res.get("message", "") or "").lower()
        if "covariance" in msg and (
            "not positive definite" in msg or "may not be accurate" in msg
        ):
            reliability_issues.append("covariance potentiellement non fiable")
        if dropped:
            reliability_issues.append(f"{len(dropped)} bande(s) rejetée(s)")

        if reliability_issues:
            lines.append("")
            lines.append("[ALERTE] FIT NON FIABLE")
            lines.append("Raisons : " + "; ".join(reliability_issues))

        if parms:
            lines.append("")
            lines.append("Paramètres :")
            for k, v in parms.items():
                e = (res.get("errors") or {}).get(k)
                if e is not None:
                    lines.append(f"  {k} = {float(v):.6g} ± {float(e):.6g}")
                else:
                    lines.append(f"  {k} = {float(v):.6g}")
        return "\n".join(lines) + "\n"
