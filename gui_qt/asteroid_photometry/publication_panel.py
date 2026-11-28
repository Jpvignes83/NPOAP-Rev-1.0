# -*- coding: utf-8 -*-
"""Publication S-ALCDEF Qt (phase 5b1) — branché sur core.alcdef_export."""

from __future__ import annotations

import logging
import webbrowser
from pathlib import Path
from typing import Any, Optional

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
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

from gui_qt.asteroid_photometry.session import AsteroidSession
from gui_qt.helpers.filedialog import get_save_file_name
from gui_qt.theme import accent_label_qss, muted_label_qss

logger = logging.getLogger(__name__)

try:
    from core.alcdef_export import (
        ReportMeta,
        build_simple_alcdef_text,
        build_submission_report_lines,
        relative_flux_to_differential_magnitude,
    )
except ImportError:  # pragma: no cover
    ReportMeta = None  # type: ignore[misc, assignment]
    build_simple_alcdef_text = None  # type: ignore[assignment]
    build_submission_report_lines = None  # type: ignore[assignment]
    relative_flux_to_differential_magnitude = None  # type: ignore[assignment]


class PublicationPanel(QWidget):
    """Métadonnées + export S-ALCDEF + rapport de soumission."""

    def __init__(self, session: AsteroidSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        title = QLabel("Publication — S-ALCDEF")
        title.setStyleSheet(accent_label_qss(weight=700))
        root.addWidget(title)

        self.status = QLabel(
            "Aucune courbe validée — utilisez « Valider pour publication » "
            "dans l'onglet Photométrie (après analyse LC)."
        )
        self.status.setWordWrap(True)
        self.status.setStyleSheet(muted_label_qss())
        root.addWidget(self.status)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        hl = QVBoxLayout(host)

        meta = QGroupBox("Métadonnées (rapport / commentaires ALCDEF)")
        form = QFormLayout(meta)
        self.num = QLineEdit()
        self.name = QLineEdit()
        self.observers = QLineEdit()
        self.mpc = QLineEdit()
        self.filt = QLineEdit()
        self.magband = QLineEdit()
        self.telescope = QLineEdit()
        self.instrument = QLineEdit()
        self.comment = QLineEdit()
        form.addRow("N° MPC", self.num)
        form.addRow("Nom", self.name)
        form.addRow("Observateurs", self.observers)
        form.addRow("Code MPC", self.mpc)
        form.addRow("Filtre", self.filt)
        form.addRow("MagBand", self.magband)
        form.addRow("Télescope", self.telescope)
        form.addRow("Détecteur", self.instrument)
        form.addRow("Commentaire", self.comment)
        hl.addWidget(meta)

        opts = QHBoxLayout()
        self.norm_med = QCheckBox("Normaliser les flux par la médiane avant mag")
        opts.addWidget(self.norm_med)
        btn_web = QPushButton("Ouvrir alcdef.org")
        btn_web.clicked.connect(
            lambda: webbrowser.open("https://alcdef.org/php/alcdef_SimpleUpload.php")
        )
        opts.addWidget(btn_web)
        hl.addLayout(opts)

        btns = QHBoxLayout()
        btn_ref = QPushButton("Actualiser le rapport")
        btn_ref.clicked.connect(self.refresh_report)
        btns.addWidget(btn_ref)
        btn_alc = QPushButton("Enregistrer S-ALCDEF…")
        btn_alc.clicked.connect(self.save_alcdef)
        btns.addWidget(btn_alc)
        btns.addStretch(1)
        hl.addLayout(btns)

        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        hl.addWidget(self.report, stretch=1)

        shape = QGroupBox("Modèle de forme DAMIT 3D")
        sl = QVBoxLayout(shape)
        note_s = QLabel(
            "Charge un shape.txt DAMIT / .obj via ``core.asteroid_shape_model`` "
            "(viewer matplotlib Qt — pas de Tk)."
        )
        note_s.setWordWrap(True)
        note_s.setStyleSheet(muted_label_qss())
        sl.addWidget(note_s)
        btn_shape = QPushButton("Ouvrir viewer forme 3D…")
        btn_shape.clicked.connect(self._open_damit_3d)
        sl.addWidget(btn_shape)
        hl.addWidget(shape)

        scroll.setWidget(host)
        root.addWidget(scroll, stretch=1)

    def _open_damit_3d(self) -> None:
        from gui_qt.asteroid_photometry.damit_shape_viewer import DamitShapeViewerDialog

        dlg = DamitShapeViewerDialog(
            initial_dir=self.session.directory or "",
            parent=self,
        )
        dlg.exec()

    def sync_from_session_ids(self) -> None:
        if self.session.asteroid_id and not self.num.text().strip():
            self.num.setText(self.session.asteroid_id)
        if self.session.observatory_code and not self.mpc.text().strip():
            self.mpc.setText(self.session.observatory_code)

    def on_snapshot_updated(self) -> None:
        sn = self.session.publication_snapshot
        if sn is None:
            self.status.setText(
                "Aucune courbe validée — utilisez « Valider pour publication » "
                "dans l'onglet Photométrie."
            )
            return
        t_arr = sn.get("time")
        n = int(len(t_arr)) if t_arr is not None else 0
        path = sn.get("model_path", "")
        ts = sn.get("validated_at", "")
        gaia = sn.get("gaia_comparators")
        n_gaia = int(len(gaia)) if gaia else 0
        extra = f" — {n_gaia} comps Gaia" if n_gaia else ""
        self.status.setText(f"Jeu actif : {Path(path).name if path else '—'} — {n} points ({ts}){extra}.")
        self.sync_from_session_ids()
        self.refresh_report()

    def _meta(self) -> Any:
        return ReportMeta(
            asteroid_number=self.num.text().strip(),
            asteroid_name=self.name.text().strip(),
            observers=self.observers.text().strip(),
            telescope=self.telescope.text().strip(),
            instrument=self.instrument.text().strip(),
            filter_name=self.filt.text().strip(),
            mag_band=self.magband.text().strip(),
            mpc_code=self.mpc.text().strip(),
            comment=self.comment.text().strip(),
        )

    def refresh_report(self) -> None:
        if build_submission_report_lines is None or relative_flux_to_differential_magnitude is None:
            self.report.setPlainText("core.alcdef_export indisponible.")
            return
        sn = self.session.publication_snapshot
        if sn is None:
            self.report.setPlainText("Pas de snapshot publication.")
            return
        t = np.asarray(sn["time"], dtype=float)
        fl = np.asarray(sn["flux"], dtype=float)
        fe = sn.get("flux_err")
        fe_a = np.asarray(fe, dtype=float) if fe is not None else None
        mag, mag_e = relative_flux_to_differential_magnitude(
            fl, fe_a, normalize_median=self.norm_med.isChecked()
        )
        text = build_submission_report_lines(
            t,
            fl,
            fe_a,
            mag,
            mag_e,
            self._meta(),
            fit=sn.get("fit"),
            alcdef_comparator_lines=sn.get("alcdef_comparator_metadata_lines"),
        )
        self.report.setPlainText(text)

    def save_alcdef(self) -> None:
        if build_simple_alcdef_text is None or relative_flux_to_differential_magnitude is None:
            QMessageBox.warning(self, "ALCDEF", "core.alcdef_export indisponible.")
            return
        sn = self.session.publication_snapshot
        if sn is None:
            QMessageBox.warning(
                self,
                "ALCDEF",
                "Validez d'abord la courbe dans l'onglet Photométrie.",
            )
            return
        path = get_save_file_name(
            self,
            "Enregistrer S-ALCDEF",
            self.session.directory or "",
            "Texte ALCDEF (*.txt);;Tous (*.*)",
        )
        if not path:
            return
        t = np.asarray(sn["time"], dtype=float)
        fl = np.asarray(sn["flux"], dtype=float)
        fe = sn.get("flux_err")
        fe_a = np.asarray(fe, dtype=float) if fe is not None else None
        mag, mag_e = relative_flux_to_differential_magnitude(
            fl, fe_a, normalize_median=self.norm_med.isChecked()
        )
        meta = self._meta()
        comments = [
            f"Objet: {meta.asteroid_number} {meta.asteroid_name}".strip(),
            f"Observateurs: {meta.observers}" if meta.observers else "",
            f"Filtre / MagBand: {meta.filter_name} / {meta.mag_band}",
            f"Site / code: {meta.mpc_code}" if meta.mpc_code else "",
            f"Modèle validé NPOAP: {sn.get('model_path', '')}",
        ]
        comments = [c for c in comments if c]
        body = build_simple_alcdef_text(
            t,
            mag,
            mag_e,
            delimiter="|",
            comment_lines=comments or None,
            alcdef_metadata_lines=sn.get("alcdef_comparator_metadata_lines") or None,
        )
        try:
            Path(path).write_text(body, encoding="utf-8", newline="\n")
        except OSError as exc:
            QMessageBox.critical(self, "Erreur", str(exc))
            return
        QMessageBox.information(
            self,
            "ALCDEF",
            f"Fichier enregistré :\n{path}\nVérifiez avec ALCDEFVerify sur alcdef.org.",
        )
