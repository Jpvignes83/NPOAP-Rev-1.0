# -*- coding: utf-8 -*-
"""Panneau HOPS intégré Qt — lancement dédié (QProcess), journal, statut.

HOPS reste une UI Tk : on ne l'embarque pas dans le process NPOAP-Qt
(politique projet). Intégration = contrôle + journal + suivi depuis Qt.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_open_file_name
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)


class HopsPanel(QWidget):
    """Contrôle HOPS-modified depuis Photométrie Exoplanètes (colonne gauche)."""

    def __init__(self, parent: QWidget | None = None, *, npoap_root: Path | None = None) -> None:
        super().__init__(parent)
        self._npoap_root = Path(npoap_root) if npoap_root else Path(__file__).resolve().parent.parent
        self._process = QProcess(self)
        self._process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._process.readyReadStandardOutput.connect(self._on_process_output)
        self._process.started.connect(self._on_started)
        self._process.finished.connect(self._on_finished)
        self._process.errorOccurred.connect(self._on_error)

        self._poll = QTimer(self)
        self._poll.setInterval(1500)
        self._poll.timeout.connect(self._refresh_status)

        self._build_ui()
        self._refresh_status()
        self._poll.start()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        box = QGroupBox("HOPS modifié (intégré Qt — fenêtre dédiée)")
        lay = QVBoxLayout(box)

        note = QLabel(
            "Photométrie FITS T1 / comps / ouvertures via HOPS. "
            "La fenêtre HOPS s'ouvre à côté de NPOAP-Qt (processus dédié, sans Tk dans Qt)."
        )
        note.setWordWrap(True)
        note.setStyleSheet(muted_label_qss())
        lay.addWidget(note)

        row1 = QHBoxLayout()
        self.btn_install = QPushButton("Installer / Réinstaller (ZIP)")
        self.btn_install.clicked.connect(self.install_from_zip)
        self.btn_launch = QPushButton("Lancer HOPS")
        self.btn_launch.clicked.connect(self.launch)
        self.btn_stop = QPushButton("Arrêter")
        self.btn_stop.clicked.connect(self.stop)
        self.btn_reset = QPushButton("Réinitialiser")
        self.btn_reset.clicked.connect(self.reset)
        row1.addWidget(self.btn_install)
        row1.addWidget(self.btn_launch)
        row1.addWidget(self.btn_stop)
        row1.addWidget(self.btn_reset)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        self.btn_folder = QPushButton("Ouvrir dossier HOPS")
        self.btn_folder.clicked.connect(self.open_folder)
        self.btn_clear = QPushButton("Effacer journal")
        self.btn_clear.clicked.connect(lambda: self.log.clear())
        row2.addWidget(self.btn_folder)
        row2.addWidget(self.btn_clear)
        row2.addStretch(1)
        lay.addLayout(row2)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet(muted_label_qss())
        lay.addWidget(self.status)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Journal HOPS (stdout/stderr)…")
        font = self.log.font()
        font.setFamily("Consolas")
        font.setPointSize(8)
        self.log.setFont(font)
        lay.addWidget(self.log, 1)

        license_lbl = QLabel(
            "MIT — Angelos Tsiaras & Konstantinos Karpouzas\n"
            "HOPS-modified : J.P Vignes <jeanpascal.vignes@gmail.com>"
        )
        license_lbl.setStyleSheet(muted_label_qss())
        lay.addWidget(license_lbl)

        root.addWidget(box)

    # ── Chemins ───────────────────────────────────────────────────────────
    def hops_base_dir(self) -> Path:
        root = self._npoap_root
        lite = root / "external_apps" / "lite" / "accessories" / "hops"
        legacy = root / "external_apps" / "hops"
        if (lite / "hops-master").is_dir():
            return lite
        if (legacy / "hops-master").is_dir():
            return legacy
        return lite if (root / "external_apps" / "lite").is_dir() else legacy

    def hops_source_dir(self) -> Path:
        return self.hops_base_dir() / "hops-master"

    def hops_entry_file(self) -> Path:
        return self.hops_source_dir() / "hops" / "__main__.py"

    def _default_zip(self) -> Path:
        root = self._npoap_root
        for bundled in (
            root / "external_apps" / "hopsmodified.zip",
            root / "external_apps" / "HOPS-modified.zip",
            self.hops_base_dir() / "HOPS-modified.zip",
            self.hops_base_dir() / "hopsmodified.zip",
        ):
            if bundled.is_file():
                return bundled
        return Path.home() / "Downloads" / "hops-master.zip"

    def _is_running(self) -> bool:
        return self._process.state() != QProcess.ProcessState.NotRunning

    def _hops_version(self) -> str:
        init_py = self.hops_source_dir() / "hops" / "__init__.py"
        if not init_py.is_file():
            return "?"
        try:
            text = init_py.read_text(encoding="utf-8", errors="replace")
            for line in text.splitlines():
                if "__version__" in line and "=" in line:
                    return line.split("=", 1)[1].strip().strip("\"'")
        except Exception:
            pass
        return "?"

    def _refresh_status(self) -> None:
        src = self.hops_source_dir()
        installed = self.hops_entry_file().is_file()
        running = self._is_running()
        self.btn_launch.setEnabled(installed and not running)
        self.btn_stop.setEnabled(running)
        self.btn_reset.setEnabled(installed)
        self.btn_folder.setEnabled(src.is_dir())

        if not installed:
            self.status.setText("HOPS non installé — utilisez « Installer / Réinstaller (ZIP) ».")
            return
        ver = self._hops_version()
        if running:
            pid = int(self._process.processId()) if self._process.processId() else 0
            self.status.setText(f"HOPS v{ver} en cours (pid {pid})\n{src}")
        else:
            self.status.setText(f"HOPS v{ver} prêt — non lancé\n{src}")

    def _append_log(self, text: str) -> None:
        if not text:
            return
        self.log.moveCursor(self.log.textCursor().MoveOperation.End)
        self.log.insertPlainText(text)
        self.log.moveCursor(self.log.textCursor().MoveOperation.End)

    def _on_process_output(self) -> None:
        data = bytes(self._process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._append_log(data)

    def _on_started(self) -> None:
        self._append_log(f"\n[HOPS] démarré (pid {self._process.processId()})\n")
        self._refresh_status()

    def _on_finished(self, code: int, status: QProcess.ExitStatus) -> None:
        kind = "normal" if status == QProcess.ExitStatus.NormalExit else "crash"
        self._append_log(f"\n[HOPS] terminé ({kind}, code={code})\n")
        self._refresh_status()

    def _on_error(self, err: QProcess.ProcessError) -> None:
        self._append_log(f"\n[HOPS] erreur QProcess: {err}\n")
        self._refresh_status()

    # ── Actions ───────────────────────────────────────────────────────────
    def install_from_zip(self) -> None:
        if self._is_running():
            QMessageBox.warning(self, "HOPS", "Arrêtez HOPS avant de réinstaller.")
            return
        initial_zip = self._default_zip()
        if initial_zip.is_file():
            path = str(initial_zip)
        else:
            path = get_open_file_name(
                self,
                "Sélectionner HOPS-modified.zip / hops-master.zip",
                str(initial_zip.parent if initial_zip.parent.exists() else Path.home()),
                "Archive ZIP (*.zip);;Tous (*.*)",
            )
            if not path:
                return
        try:
            zip_path = Path(path)
            if not zip_path.is_file():
                raise FileNotFoundError("Archive ZIP introuvable.")
            base = self.hops_base_dir()
            source = self.hops_source_dir()
            base.mkdir(parents=True, exist_ok=True)
            if source.exists():
                shutil.rmtree(source)
            with tempfile.TemporaryDirectory() as td:
                tmp_dir = Path(td)
                with zipfile.ZipFile(zip_path, "r") as zf:
                    zf.extractall(tmp_dir)
                candidate_root = None
                if (tmp_dir / "hops" / "__main__.py").is_file():
                    candidate_root = tmp_dir
                else:
                    for p in tmp_dir.rglob("__main__.py"):
                        if p.parent.name == "hops":
                            candidate_root = p.parent.parent
                            break
                if candidate_root is None:
                    raise RuntimeError(
                        "Structure ZIP invalide : impossible de trouver hops/__main__.py"
                    )
                shutil.copytree(candidate_root, source)
            if not self.hops_entry_file().is_file():
                raise RuntimeError("Structure HOPS inattendue : __main__.py introuvable.")
            self._append_log(f"[HOPS] installé depuis {zip_path.name} → {source}\n")
            self._refresh_status()
            QMessageBox.information(self, "HOPS", f"Installation terminée dans :\n{source}")
        except Exception as exc:
            logger.exception("Installation HOPS impossible")
            QMessageBox.critical(self, "HOPS", f"Échec installation HOPS:\n{exc}")

    def launch(self) -> None:
        if not self.hops_entry_file().is_file():
            QMessageBox.warning(
                self,
                "HOPS",
                "HOPS n'est pas installé.\nUtilisez d'abord « Installer / Réinstaller (ZIP) ».",
            )
            return
        if self._is_running():
            QMessageBox.information(self, "HOPS", "HOPS est déjà lancé.")
            return
        source = self.hops_source_dir()
        env = QProcessEnvironment.systemEnvironment()
        prev = env.value("PYTHONPATH", "")
        env.insert("PYTHONPATH", str(source) + (os.pathsep + prev if prev else ""))
        self._process.setProcessEnvironment(env)
        self._process.setWorkingDirectory(str(source))
        self._process.setProgram(sys.executable)
        self._process.setArguments(["-m", "hops"])
        self._append_log(f"[HOPS] lancement : {sys.executable} -m hops\ncwd={source}\n")
        self._process.start()
        if not self._process.waitForStarted(8000):
            QMessageBox.critical(
                self,
                "HOPS",
                f"Démarrage impossible : {self._process.errorString()}",
            )
            self._refresh_status()

    def stop(self) -> None:
        if not self._is_running():
            self._refresh_status()
            return
        self._append_log("[HOPS] arrêt demandé…\n")
        self._process.terminate()
        if not self._process.waitForFinished(5000):
            self._process.kill()
            self._process.waitForFinished(3000)
        self._refresh_status()

    def reset(self) -> None:
        try:
            if self._is_running():
                self.stop()
            self._append_log("[HOPS] réinitialisation — relance…\n")
            self.launch()
        except Exception as exc:
            logger.exception("Réinitialisation HOPS impossible")
            QMessageBox.critical(self, "HOPS", f"Impossible de réinitialiser HOPS:\n{exc}")

    def open_folder(self) -> None:
        src = self.hops_source_dir()
        if not src.is_dir():
            QMessageBox.warning(self, "HOPS", "Dossier HOPS introuvable.")
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(src))  # type: ignore[attr-defined]
            else:
                QProcess.startDetached("xdg-open", [str(src)])
        except Exception as exc:
            QMessageBox.critical(self, "HOPS", str(exc))
