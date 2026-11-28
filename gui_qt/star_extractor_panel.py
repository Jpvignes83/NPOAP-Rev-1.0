# -*- coding: utf-8 -*-
"""Sous-onglet StarExtractor — lanceur Qt (subprocess), sans embed.

Dépôt : https://github.com/Jpvignes83/StarExtractor
Patron : occultations PyMovie / panneau HOPS (processus dédié).
"""

from __future__ import annotations

import json
import logging
import os
import sys
import webbrowser
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_existing_directory, get_open_file_name
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

GITHUB_URL = "https://github.com/Jpvignes83/StarExtractor"
GITHUB_RELEASES = "https://github.com/Jpvignes83/StarExtractor/releases"


def _npoap_config_dir() -> Path:
    d = Path.home() / ".npoap"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return d


def _settings_path() -> Path:
    return _npoap_config_dir() / "star_extractor.json"


def _candidate_roots() -> list[Path]:
    home = Path.home()
    bureau = home / "OneDrive" / "Bureau"
    docs = home / "OneDrive" / "Documents"
    return [
        bureau / "StarExtractor",
        bureau / "Star-ExTractor",
        docs / "OHP" / "StarExtractor",  # legacy ; préférer Bureau
        home / "StarExtractor",
        Path(r"C:\Program Files\StarExtractor"),
        Path(r"C:\Program Files (x86)\StarExtractor"),
    ]


class StarExtractorPanel(QWidget):
    """Localiser / lancer StarExtractor ; ouvrir Published / GitHub."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._process = QProcess(self)
        self._process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._process.readyReadStandardOutput.connect(self._on_output)
        self._process.started.connect(self._refresh_status)
        self._process.finished.connect(self._on_finished)
        self._process.errorOccurred.connect(self._on_error)

        self._poll = QTimer(self)
        self._poll.setInterval(1500)
        self._poll.timeout.connect(self._refresh_status)

        self._build_ui()
        self._load_settings()
        self._refresh_status()
        self._poll.start()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        title = QLabel("StarExtractor — réduction spectroscopique")
        title.setStyleSheet("font-size: 14px; font-weight: 600;")
        root.addWidget(title)

        intro = QLabel(
            "Application externe PySide6 pour extraction / calibration de spectres "
            "(AVSpec, Star'Ex). NPOAP la lance en processus dédié — pas d'embed. "
            f"Dépôt : {GITHUB_URL}"
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(muted_label_qss())
        intro.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(intro)

        box = QGroupBox("Emplacement")
        form = QFormLayout(box)
        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(
            r"Dossier StarExtractor, Start_StarExtractor.bat ou StarExtractor.exe"
        )
        row.addWidget(self.path_edit, 1)
        b_browse = QPushButton("Parcourir…")
        b_browse.clicked.connect(self._browse)
        row.addWidget(b_browse)
        b_auto = QPushButton("Détecter")
        b_auto.clicked.connect(self._auto_detect)
        row.addWidget(b_auto)
        form.addRow("Chemin :", row)

        pub_row = QHBoxLayout()
        self.published_edit = QLineEdit()
        self.published_edit.setPlaceholderText("Dossier Published / data root (optionnel)")
        pub_row.addWidget(self.published_edit, 1)
        b_pub = QPushButton("…")
        b_pub.clicked.connect(self._browse_published)
        pub_row.addWidget(b_pub)
        form.addRow("Published :", pub_row)
        root.addWidget(box)

        actions = QHBoxLayout()
        self.btn_launch = QPushButton("Lancer StarExtractor")
        self.btn_launch.clicked.connect(self.launch)
        self.btn_stop = QPushButton("Arrêter")
        self.btn_stop.clicked.connect(self.stop)
        self.btn_save = QPushButton("Enregistrer chemin")
        self.btn_save.clicked.connect(self._save_settings)
        self.btn_open_pub = QPushButton("Ouvrir Published")
        self.btn_open_pub.clicked.connect(self.open_published)
        self.btn_github = QPushButton("GitHub")
        self.btn_github.clicked.connect(lambda: webbrowser.open(GITHUB_URL))
        self.btn_rel = QPushButton("Releases")
        self.btn_rel.clicked.connect(lambda: webbrowser.open(GITHUB_RELEASES))
        for b in (
            self.btn_launch,
            self.btn_stop,
            self.btn_save,
            self.btn_open_pub,
            self.btn_github,
            self.btn_rel,
        ):
            actions.addWidget(b)
        actions.addStretch(1)
        root.addLayout(actions)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet(muted_label_qss())
        root.addWidget(self.status)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Journal StarExtractor…")
        font = self.log.font()
        font.setFamily("Consolas")
        font.setPointSize(8)
        self.log.setFont(font)
        root.addWidget(self.log, 1)

        tip = QLabel(
            "Après réduction, importez le spectre 1D (FITS/ASCII) dans le sous-onglet "
            "« Analyse spectres » (specutils / Prospector)."
        )
        tip.setWordWrap(True)
        tip.setStyleSheet(muted_label_qss())
        root.addWidget(tip)

    # ── settings ──────────────────────────────────────────────────────────
    def _load_settings(self) -> None:
        path = _settings_path()
        if not path.is_file():
            self._auto_detect(silent=True)
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.path_edit.setText(str(data.get("path", "") or ""))
            self.published_edit.setText(str(data.get("published", "") or ""))
        except Exception as exc:
            logger.warning("star_extractor.json : %s", exc)
            self._auto_detect(silent=True)

    def _save_settings(self) -> None:
        data = {
            "path": self.path_edit.text().strip(),
            "published": self.published_edit.text().strip(),
        }
        try:
            _settings_path().write_text(
                json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            self._append_log("[config] chemin enregistré.\n")
            self._refresh_status()
        except Exception as exc:
            QMessageBox.critical(self, "StarExtractor", str(exc))

    def _auto_detect(self, silent: bool = False) -> None:
        for root in _candidate_roots():
            if not root.exists():
                continue
            bat = root / "Start_StarExtractor.bat"
            exe = root / "StarExtractor.exe"
            pkg = root / "starextractor"
            if bat.is_file() or exe.is_file() or pkg.is_dir():
                self.path_edit.setText(str(root))
                pub = root / "Published"
                if pub.is_dir() and not self.published_edit.text().strip():
                    self.published_edit.setText(str(pub))
                if not silent:
                    self._append_log(f"[détecté] {root}\n")
                self._refresh_status()
                return
        if not silent:
            QMessageBox.information(
                self,
                "StarExtractor",
                "Aucun checkout trouvé (Bureau/StarExtractor, …).\n"
                "Clonez le dépôt GitHub ou indiquez le chemin manuellement.",
            )

    def _browse(self) -> None:
        start = self.path_edit.text().strip() or str(Path.home() / "OneDrive" / "Bureau")
        # Prefer file (bat/exe) then directory
        path = get_open_file_name(
            self,
            "StarExtractor (BAT / EXE)",
            start,
            "Lanceurs (*.bat *.exe);;Tous (*.*)",
        )
        if path:
            self.path_edit.setText(path)
            self._refresh_status()
            return
        folder = get_existing_directory(self, "Dossier StarExtractor", start)
        if folder:
            self.path_edit.setText(folder)
            self._refresh_status()

    def _browse_published(self) -> None:
        start = self.published_edit.text().strip() or self.path_edit.text().strip() or str(Path.home())
        folder = get_existing_directory(self, "Dossier Published", start)
        if folder:
            self.published_edit.setText(folder)

    # ── resolve launch command ────────────────────────────────────────────
    def _resolve_launch(self) -> tuple[str, list[str], str] | None:
        """Retourne (program, args, cwd) ou None."""
        raw = self.path_edit.text().strip()
        if not raw:
            return None
        p = Path(raw)
        if p.is_file() and p.suffix.lower() == ".bat":
            return ("cmd.exe", ["/c", str(p.resolve())], str(p.parent))
        if p.is_file() and p.suffix.lower() == ".exe":
            return (str(p.resolve()), [], str(p.parent))
        if p.is_dir():
            bat = p / "Start_StarExtractor.bat"
            exe = p / "StarExtractor.exe"
            if bat.is_file():
                return ("cmd.exe", ["/c", str(bat.resolve())], str(p))
            if exe.is_file():
                return (str(exe.resolve()), [], str(p))
            if (p / "starextractor").is_dir():
                # editable checkout : python -m starextractor.app
                return (
                    sys.executable,
                    ["-m", "starextractor.app"],
                    str(p),
                )
        return None

    def _is_running(self) -> bool:
        return self._process.state() != QProcess.ProcessState.NotRunning

    def _refresh_status(self) -> None:
        resolved = self._resolve_launch()
        running = self._is_running()
        self.btn_launch.setEnabled(resolved is not None and not running)
        self.btn_stop.setEnabled(running)
        if running:
            pid = int(self._process.processId()) if self._process.processId() else 0
            self.status.setText(f"StarExtractor en cours (pid {pid}).")
        elif resolved is None:
            self.status.setText(
                "Chemin invalide — indiquez le dossier, Start_StarExtractor.bat ou .exe."
            )
        else:
            prog, args, cwd = resolved
            self.status.setText(f"Prêt : {prog} {' '.join(args)}\ncwd={cwd}")

    def _append_log(self, text: str) -> None:
        if not text:
            return
        self.log.moveCursor(self.log.textCursor().MoveOperation.End)
        self.log.insertPlainText(text)
        self.log.moveCursor(self.log.textCursor().MoveOperation.End)

    def _on_output(self) -> None:
        data = bytes(self._process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._append_log(data)

    def _on_finished(self, code: int, _status) -> None:
        self._append_log(f"\n[StarExtractor] terminé (code={code})\n")
        self._refresh_status()

    def _on_error(self, err) -> None:
        self._append_log(f"\n[StarExtractor] erreur QProcess: {err}\n")
        self._refresh_status()

    def launch(self) -> None:
        resolved = self._resolve_launch()
        if resolved is None:
            QMessageBox.warning(
                self,
                "StarExtractor",
                "Chemin invalide. Clonez https://github.com/Jpvignes83/StarExtractor "
                "ou sélectionnez Start_StarExtractor.bat / StarExtractor.exe.",
            )
            return
        if self._is_running():
            QMessageBox.information(self, "StarExtractor", "Déjà lancé.")
            return
        prog, args, cwd = resolved
        env = QProcessEnvironment.systemEnvironment()
        # Checkout editable : PYTHONPATH = root
        root_guess = Path(cwd)
        if (root_guess / "starextractor").is_dir():
            prev = env.value("PYTHONPATH", "")
            env.insert(
                "PYTHONPATH",
                str(root_guess) + (os.pathsep + prev if prev else ""),
            )
        self._process.setProcessEnvironment(env)
        self._process.setWorkingDirectory(cwd)
        self._process.setProgram(prog)
        self._process.setArguments(args)
        self._append_log(f"[lancement] {prog} {' '.join(args)}\ncwd={cwd}\n")
        self._save_settings()
        self._process.start()
        if not self._process.waitForStarted(10000):
            QMessageBox.critical(
                self,
                "StarExtractor",
                f"Démarrage impossible : {self._process.errorString()}",
            )
            self._refresh_status()

    def stop(self) -> None:
        if not self._is_running():
            self._refresh_status()
            return
        self._append_log("[arrêt demandé]\n")
        self._process.terminate()
        if not self._process.waitForFinished(5000):
            self._process.kill()
            self._process.waitForFinished(3000)
        self._refresh_status()

    def open_published(self) -> None:
        pub = self.published_edit.text().strip()
        if not pub:
            # try default under path
            raw = self.path_edit.text().strip()
            p = Path(raw)
            if p.is_file():
                p = p.parent
            cand = p / "Published"
            if cand.is_dir():
                pub = str(cand)
        if not pub or not Path(pub).is_dir():
            QMessageBox.warning(self, "Published", "Dossier Published introuvable.")
            return
        try:
            if sys.platform == "win32":
                os.startfile(pub)  # type: ignore[attr-defined]
            else:
                QProcess.startDetached("xdg-open", [pub])
        except Exception as exc:
            QMessageBox.critical(self, "Published", str(exc))
