# -*- coding: utf-8 -*-
"""Panneau TNS Qt — port des flux principaux de gui.transient_tns_tab."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

try:
    from core.tns_client import TNSClient, TNSUnauthorizedError

    TNS_AVAILABLE = True
except ImportError:
    TNS_AVAILABLE = False
    TNSClient = None  # type: ignore[misc, assignment]
    TNSUnauthorizedError = Exception  # type: ignore[misc, assignment]


class TnsPanel(QWidget):
    """Recherche / détails TNS (config + search + table + détails)."""

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        self.tns_client: Any = None
        self.search_results: list[dict] = []
        self.current_object_details: Optional[dict] = None
        self._worker_refs: list = []
        self._load_tns_client()
        self._build_ui()
        self._load_tns_config_fields()

    def _load_tns_client(self) -> None:
        if not TNS_AVAILABLE or TNSClient is None:
            return
        try:
            import config

            tns_config = getattr(config, "TNS_CONFIG", {})
            self.tns_client = TNSClient(
                bot_id=tns_config.get("bot_id"),
                api_key=tns_config.get("api_key", ""),
                bot_name=tns_config.get("bot_name", "NPOAP"),
                use_sandbox=tns_config.get("use_sandbox", False),
                tns_marker_type=tns_config.get("tns_marker_type", "user"),
                tns_id=tns_config.get("tns_id"),
                tns_name=tns_config.get("tns_name"),
            )
        except Exception as exc:
            logger.error("Erreur chargement client TNS: %s", exc)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        title = QLabel("Recherche et Gestion des Transitoires TNS")
        title.setStyleSheet("font-size: 13px; font-weight: 600;")
        root.addWidget(title)

        if not TNS_AVAILABLE:
            warn = QLabel("Client TNS non disponible (core.tns_client).")
            warn.setStyleSheet("color: #C45C5C;")
            root.addWidget(warn)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        # --- Gauche : config + recherche ---
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 4, 0)

        cfg = QGroupBox("Configuration API (User-Agent TNS)")
        cf = QFormLayout(cfg)
        self.marker_type = QComboBox()
        self.marker_type.addItems(["user", "bot"])
        self.tns_id = QLineEdit()
        self.tns_name = QLineEdit()
        self.bot_id = QLineEdit()
        self.bot_name = QLineEdit()
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        cf.addRow("Type compte :", self.marker_type)
        cf.addRow("TNS ID (user) :", self.tns_id)
        cf.addRow("Nom (user) :", self.tns_name)
        cf.addRow("Bot ID (bot) :", self.bot_id)
        cf.addRow("Nom (bot) :", self.bot_name)
        cf.addRow("API Key :", self.api_key)
        b_save = QPushButton("Sauvegarder config")
        b_save.clicked.connect(self._save_tns_config)
        cf.addRow(b_save)
        ll.addWidget(cfg)

        search = QGroupBox("Recherche")
        sf = QFormLayout(search)
        self.objname = QLineEdit()
        self.ra = QLineEdit()
        self.dec = QLineEdit()
        self.radius = QLineEdit("60")
        self.date_start = QLineEdit()
        self.date_end = QLineEdit()
        self.mag_min = QLineEdit()
        self.mag_max = QLineEdit()
        sf.addRow("Nom objet :", self.objname)
        sf.addRow("RA (°) :", self.ra)
        sf.addRow("Dec (°) :", self.dec)
        sf.addRow("Rayon (arcsec) :", self.radius)
        sf.addRow("Date début (YYYY-MM-DD) :", self.date_start)
        sf.addRow("Date fin (YYYY-MM-DD) :", self.date_end)
        sf.addRow("Magnitude min :", self.mag_min)
        sf.addRow("Magnitude max :", self.mag_max)
        btn_row = QHBoxLayout()
        b_search = QPushButton("Rechercher")
        b_search.clicked.connect(self._search_tns)
        b_reset = QPushButton("Réinitialiser")
        b_reset.clicked.connect(self._reset_search)
        btn_row.addWidget(b_search)
        btn_row.addWidget(b_reset)
        sf.addRow(btn_row)
        ll.addWidget(search)
        ll.addStretch(1)
        split.addWidget(left)

        # --- Centre : résultats ---
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(4, 0, 4, 0)
        hdr = QHBoxLayout()
        hdr.addWidget(QLabel("Résultats"))
        self.count_label = QLabel("0 résultat(s)")
        self.count_label.setStyleSheet(muted_label_qss())
        hdr.addStretch(1)
        hdr.addWidget(self.count_label)
        ml.addLayout(hdr)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Nom", "RA (°)", "Dec (°)", "Date", "Type", "Mag"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.cellDoubleClicked.connect(lambda *_: self._get_object_details())
        ml.addWidget(self.table, 1)

        act = QHBoxLayout()
        b_det = QPushButton("Détails")
        b_det.clicked.connect(self._get_object_details)
        act.addWidget(b_det)
        act.addStretch(1)
        ml.addLayout(act)
        split.addWidget(mid)

        # --- Droite : détails ---
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        rl.addWidget(QLabel("Détails de l'objet"))
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        rl.addWidget(self.details, 1)
        split.addWidget(right)

        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)
        split.setStretchFactor(2, 1)

    def _load_tns_config_fields(self) -> None:
        try:
            import config

            tns_config = getattr(config, "TNS_CONFIG", {})
            mt = tns_config.get("tns_marker_type", "user")
            idx = self.marker_type.findText(mt)
            if idx >= 0:
                self.marker_type.setCurrentIndex(idx)
            self.tns_id.setText(str(tns_config.get("tns_id", "") or ""))
            self.tns_name.setText(str(tns_config.get("tns_name", "") or ""))
            self.bot_id.setText(str(tns_config.get("bot_id", "") or ""))
            self.bot_name.setText(str(tns_config.get("bot_name", "") or ""))
            self.api_key.setText(str(tns_config.get("api_key", "") or ""))
        except Exception as exc:
            logger.error("Erreur chargement config TNS: %s", exc)

    def _save_tns_config(self) -> None:
        try:
            import importlib

            import config

            api_key = self.api_key.text().strip()
            marker_type = (self.marker_type.currentText() or "user").strip().lower()
            if marker_type not in ("user", "bot"):
                marker_type = "user"

            if marker_type == "bot" and not api_key:
                QMessageBox.warning(self, "Attention", "En mode Bot, l'API Key est obligatoire.")
                return
            if marker_type == "user":
                if not self.tns_id.text().strip() or not self.tns_name.text().strip():
                    QMessageBox.warning(
                        self, "Attention", "En mode User, remplissez TNS ID et Nom"
                    )
                    return
            else:
                if not self.bot_id.text().strip():
                    QMessageBox.warning(self, "Attention", "En mode Bot, remplissez le Bot ID")
                    return

            bot_name = self.bot_name.text().strip() or "NPOAP"
            config.TNS_CONFIG = {
                "tns_marker_type": marker_type,
                "tns_id": self.tns_id.text().strip(),
                "tns_name": self.tns_name.text().strip(),
                "bot_id": self.bot_id.text().strip(),
                "bot_name": bot_name,
                "api_key": api_key,
                "use_sandbox": False,
            }
            importlib.reload(config)

            if TNS_AVAILABLE and TNSClient is not None:
                self.tns_client = TNSClient(
                    bot_id=config.TNS_CONFIG.get("bot_id"),
                    api_key=api_key,
                    bot_name=config.TNS_CONFIG.get("bot_name", "").strip() or "NPOAP",
                    use_sandbox=False,
                    tns_marker_type=marker_type,
                    tns_id=config.TNS_CONFIG.get("tns_id"),
                    tns_name=config.TNS_CONFIG.get("tns_name"),
                )
            QMessageBox.information(self, "Succès", "Configuration TNS sauvegardée")
        except Exception as exc:
            logger.error("Erreur sauvegarde config TNS: %s", exc)
            QMessageBox.critical(self, "Erreur", f"Impossible de sauvegarder:\n{exc}")

    def _reset_search(self) -> None:
        self.objname.clear()
        self.ra.clear()
        self.dec.clear()
        self.radius.setText("60")
        self.date_start.clear()
        self.date_end.clear()
        self.mag_min.clear()
        self.mag_max.clear()

    def _search_tns(self) -> None:
        if not TNS_AVAILABLE or TNSClient is None:
            QMessageBox.critical(self, "Erreur", "Client TNS non disponible")
            return

        marker_type = (self.marker_type.currentText() or "user").strip().lower()
        if marker_type not in ("user", "bot"):
            marker_type = "user"
        api_key = self.api_key.text().strip()
        if not api_key:
            QMessageBox.warning(
                self,
                "Attention",
                "L'API Search TNS exige une API Key.\n"
                "Mode Bot : clé du bot.\n"
                "Mode User : clé depuis My Account (wis-tns.org).",
            )
            return
        if marker_type == "user":
            if not self.tns_id.text().strip() or not self.tns_name.text().strip():
                QMessageBox.warning(
                    self, "Attention", "En mode User, remplissez TNS ID et Nom."
                )
                return

        try:
            search_client = TNSClient(
                bot_id=self.bot_id.text().strip() or None,
                api_key=api_key or None,
                bot_name=self.bot_name.text().strip() or "NPOAP",
                use_sandbox=False,
                tns_marker_type=marker_type,
                tns_id=self.tns_id.text().strip() or None,
                tns_name=self.tns_name.text().strip() or None,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", f"Impossible de créer le client TNS:\n{exc}")
            return

        objname = self.objname.text().strip() or None
        ra = dec = radius = None
        date_start = date_end = None
        mag_min = mag_max = None
        try:
            if self.ra.text().strip():
                ra = float(self.ra.text().strip())
            if self.dec.text().strip():
                dec = float(self.dec.text().strip())
            if self.radius.text().strip():
                radius = float(self.radius.text().strip())
        except ValueError:
            QMessageBox.critical(self, "Erreur", "RA, Dec et Rayon doivent être numériques")
            return

        for label, edit, setter_name in (
            ("début", self.date_start, "date_start"),
            ("fin", self.date_end, "date_end"),
        ):
            raw = edit.text().strip()
            if not raw:
                continue
            try:
                datetime.strptime(raw, "%Y-%m-%d")
            except ValueError:
                QMessageBox.critical(
                    self, "Erreur", f"Format de date {label} invalide (YYYY-MM-DD)."
                )
                return
            if setter_name == "date_start":
                date_start = raw
            else:
                date_end = raw

        try:
            if self.mag_min.text().strip():
                mag_min = float(self.mag_min.text().strip())
            if self.mag_max.text().strip():
                mag_max = float(self.mag_max.text().strip())
        except ValueError:
            QMessageBox.critical(self, "Erreur", "Les magnitudes doivent être numériques")
            return

        if not objname and (ra is None or dec is None) and not date_start and not date_end:
            QMessageBox.warning(
                self,
                "Attention",
                "Indiquez au moins un critère : nom, RA/Dec, ou date.",
            )
            return

        self.count_label.setText("Recherche…")

        def task():
            return search_client.search_objects(
                objname=objname,
                ra=ra,
                dec=dec,
                radius=radius,
                radius_units="arcsec",
                discovery_date_start=date_start,
                discovery_date_end=date_end,
                discovery_mag_min=mag_min,
                discovery_mag_max=mag_max,
            )

        def done(results):
            if results:
                self.search_results = list(results)
                self._display_results()
            else:
                self.search_results = []
                self._display_results()
                QMessageBox.information(self, "Info", "Aucun résultat trouvé")

        def err(msg: str):
            self.count_label.setText("0 résultat(s)")
            if "401" in msg or "Unauthorized" in msg or "TNSUnauthorized" in msg:
                QMessageBox.critical(
                    self,
                    "TNS – Authentification refusée (401)",
                    "L'API TNS a refusé la requête (401 Unauthorized).\n\n"
                    "À vérifier :\n"
                    "• Mode BOT : Bot ID = numéro (tns_id) sur wis-tns.org/bots.\n"
                    "• Mode USER : TNS ID et Nom exact du compte.\n"
                    "• Search/Get exigent une API Key.\n"
                    "• Environnement Production (pas Sandbox).\n\n"
                    "Sauvegardez la config après modification.",
                )
            else:
                QMessageBox.critical(self, "Erreur", f"Erreur recherche TNS:\n{msg}")

        def task_wrapped():
            try:
                return task()
            except TNSUnauthorizedError as exc:
                raise RuntimeError(f"TNSUnauthorizedError: {exc}") from exc

        th, wk = run_in_thread(task_wrapped, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _display_results(self) -> None:
        self.table.setRowCount(0)
        for obj in self.search_results:
            row = self.table.rowCount()
            self.table.insertRow(row)
            objname = obj.get("objname", "N/A")
            ra = obj.get("ra", {})
            ra = ra.get("value", "N/A") if isinstance(ra, dict) else (str(ra) if ra is not None else "N/A")
            dec = obj.get("dec", {})
            dec = (
                dec.get("value", "N/A")
                if isinstance(dec, dict)
                else (str(dec) if dec is not None else "N/A")
            )
            disc_date = obj.get("discoverydate", "N/A")
            obj_type = obj.get("objtype", {})
            if isinstance(obj_type, dict):
                obj_type = obj_type.get("name", "N/A")
            else:
                obj_type = "N/A"
            disc_mag = obj.get("discoverymag", "N/A")
            for col, val in enumerate(
                (objname, ra, dec, disc_date, obj_type, disc_mag)
            ):
                self.table.setItem(row, col, QTableWidgetItem(str(val)))
        self.count_label.setText(f"{len(self.search_results)} résultat(s)")

    def _selected_objname(self) -> Optional[str]:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        if item is None:
            return None
        name = item.text().strip()
        return name if name and name != "N/A" else None

    def _on_selection_changed(self) -> None:
        if self._selected_objname():
            self._get_object_details()

    def _get_object_details(self) -> None:
        objname = self._selected_objname()
        if not objname:
            QMessageBox.warning(self, "Attention", "Sélectionnez un objet dans la liste")
            return
        if self.tns_client is None:
            # Recréer depuis le formulaire
            if not TNS_AVAILABLE or TNSClient is None:
                QMessageBox.critical(self, "Erreur", "Client TNS non disponible")
                return
            self.tns_client = TNSClient(
                bot_id=self.bot_id.text().strip() or None,
                api_key=self.api_key.text().strip() or None,
                bot_name=self.bot_name.text().strip() or "NPOAP",
                use_sandbox=False,
                tns_marker_type=self.marker_type.currentText(),
                tns_id=self.tns_id.text().strip() or None,
                tns_name=self.tns_name.text().strip() or None,
            )
        client = self.tns_client

        def task():
            return client.get_object(objname, photometry=True, spectra=False)

        def done(details):
            if details:
                self.current_object_details = details
                self._display_details(objname, details)
            else:
                QMessageBox.information(self, "Info", f"Aucun détail trouvé pour {objname}")

        def err(msg: str):
            QMessageBox.critical(self, "Erreur", f"Erreur récupération détails:\n{msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    def _display_details(self, objname: str, details: dict) -> None:
        lines = [f"=== Détails TNS: {objname} ===", ""]
        if "objname" in details:
            lines.append(f"Nom: {details.get('objname', 'N/A')}")
        for key, label in (("ra", "RA"), ("dec", "Dec")):
            if key in details:
                val = details[key]
                if isinstance(val, dict):
                    lines.append(f"{label}: {val.get('value', 'N/A')}°")
                else:
                    lines.append(f"{label}: {val}°")
        if "discoverydate" in details:
            lines.append(f"Date de découverte: {details.get('discoverydate', 'N/A')}")
        if "discoverymag" in details:
            lines.append(f"Magnitude de découverte: {details.get('discoverymag', 'N/A')}")
        if "objtype" in details:
            objtype = details["objtype"]
            if isinstance(objtype, dict):
                lines.append(f"Type: {objtype.get('name', 'N/A')}")
            else:
                lines.append(f"Type: {objtype}")
        if "redshift" in details:
            lines.append(f"Redshift: {details.get('redshift', 'N/A')}")
        lines.append("")
        lines.append("=== Données complètes (JSON) ===")
        lines.append("")
        lines.append(json.dumps(details, indent=2, ensure_ascii=False))
        self.details.setPlainText("\n".join(lines))
