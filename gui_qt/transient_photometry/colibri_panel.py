# -*- coding: utf-8 -*-
"""Panneau Astro-COLIBRI Qt — recherche transitoires + export NINA / GLADE+."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_qt.helpers.filedialog import get_existing_directory
from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)

try:
    from core.astro_colibri_client import AstroColibriClient

    ASTRO_COLIBRI_AVAILABLE = True
except ImportError:
    AstroColibriClient = None  # type: ignore[misc, assignment]
    ASTRO_COLIBRI_AVAILABLE = False

try:
    from core.glade_alert_targets import transient_details_to_glade_export
except Exception:
    transient_details_to_glade_export = None


class ColibriPanel(QWidget):
    """Recherche Astro-COLIBRI (UID, dates, table, détails, NINA / GLADE+)."""

    def __init__(self, parent: QWidget | None = None, base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.base_dir = Path(base_dir) if base_dir else Path.home()
        self.search_results: list[dict] = []
        self._worker_refs: list = []
        self._build_ui()
        self._load_colibri_config()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)

        title = QLabel("Recherche Astro-COLIBRI")
        title.setStyleSheet("font-size: 13px; font-weight: 600;")
        root.addWidget(title)

        if not ASTRO_COLIBRI_AVAILABLE:
            warn = QLabel("Module core.astro_colibri_client indisponible.")
            warn.setStyleSheet("color: #C45C5C;")
            root.addWidget(warn)

        cfg = QGroupBox("Configuration")
        cf = QFormLayout(cfg)
        self.uid_edit = QLineEdit()
        self.uid_edit.setPlaceholderText("UID (requis, 100 req/jour — astro-colibri.com)")
        cf.addRow("UID :", self.uid_edit)
        b_save = QPushButton("Sauvegarder")
        b_save.clicked.connect(self._save_colibri_config)
        cf.addRow(b_save)
        root.addWidget(cfg)

        search = QGroupBox("Recherche par dates")
        sf = QFormLayout(search)
        self.date_start = QLineEdit()
        self.date_start.setPlaceholderText("YYYY-MM-DD")
        self.date_end = QLineEdit()
        self.date_end.setPlaceholderText("YYYY-MM-DD")
        sf.addRow("Date début :", self.date_start)
        sf.addRow("Date fin :", self.date_end)
        b_search = QPushButton("Rechercher")
        b_search.clicked.connect(self._search_colibri)
        if not ASTRO_COLIBRI_AVAILABLE:
            b_search.setEnabled(False)
            b_search.setToolTip("core.astro_colibri_client indisponible")
        sf.addRow(b_search)
        root.addWidget(search)

        results = QGroupBox("Résultats")
        rl = QVBoxLayout(results)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Nom", "RA", "Dec", "Type", "Temps"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.doubleClicked.connect(lambda *_: self._get_transient_details())
        rl.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        b_details = QPushButton("Détails")
        b_details.clicked.connect(self._get_transient_details)
        b_refresh = QPushButton("Actualiser")
        b_refresh.clicked.connect(self._refresh_results)
        b_nina = QPushButton("NINA.json")
        b_nina.clicked.connect(self._export_transient_to_nina)
        btn_row.addWidget(b_details)
        btn_row.addWidget(b_refresh)
        btn_row.addWidget(b_nina)
        btn_row.addStretch(1)
        rl.addLayout(btn_row)
        root.addWidget(results, 1)

        self.status = QLabel("")
        self.status.setStyleSheet(muted_label_qss())
        root.addWidget(self.status)

    # ----- config -----

    def _load_colibri_config(self) -> None:
        try:
            import config

            uid = getattr(config, "ASTRO_COLIBRI_UID", "") or ""
            self.uid_edit.setText(str(uid))
        except Exception as exc:
            logger.error("Erreur chargement config Astro-COLIBRI: %s", exc)

    def _save_colibri_config(self) -> None:
        try:
            import config

            uid = self.uid_edit.text().strip()
            config.persist_astro_colibri_uid(uid)
            QMessageBox.information(
                self,
                "Succès",
                "UID Astro-COLIBRI sauvegardé dans config.py (rappelé à l'ouverture).",
            )
        except Exception as exc:
            logger.error("Erreur sauvegarde config Astro-COLIBRI: %s", exc)
            QMessageBox.critical(self, "Erreur", f"Impossible de sauvegarder:\n{exc}")

    # ----- recherche -----

    def _search_colibri(self) -> None:
        if not ASTRO_COLIBRI_AVAILABLE or AstroColibriClient is None:
            QMessageBox.critical(self, "Erreur", "Module Astro-COLIBRI indisponible")
            return
        date_start = self.date_start.text().strip() or None
        date_end = self.date_end.text().strip() or None
        if not date_start or not date_end:
            QMessageBox.warning(
                self,
                "Attention",
                "Indiquez la date de début et la date de fin (YYYY-MM-DD).",
            )
            return
        try:
            datetime.strptime(date_start, "%Y-%m-%d")
            datetime.strptime(date_end, "%Y-%m-%d")
        except ValueError:
            QMessageBox.critical(self, "Erreur", "Format de date invalide. Utilisez YYYY-MM-DD")
            return
        uid = self.uid_edit.text().strip() or None
        if not uid:
            QMessageBox.warning(
                self,
                "Attention",
                "Un UID Astro-COLIBRI est requis pour la recherche par dates "
                "(inscription gratuite sur astro-colibri.com, 100 req/jour).",
            )
            return

        self.status.setText("Recherche Astro-COLIBRI…")

        def task():
            client = AstroColibriClient(uid=uid)
            time_min = f"{date_start}T00:00:00"
            time_max = f"{date_end}T23:59:59"
            return client.latest_transients(time_min=time_min, time_max=time_max) or []

        def done(results):
            self.search_results = list(results) if results else []
            self._display_results()
            if not self.search_results:
                QMessageBox.information(self, "Info", "Aucun résultat trouvé")
                self.status.setText("Aucun résultat.")
            else:
                self.status.setText(f"{len(self.search_results)} résultat(s).")

        def err(msg: str):
            self.status.setText(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", f"Erreur recherche Astro-COLIBRI:\n{msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    @staticmethod
    def _format_time(t: Any) -> str:
        if t is None or t == "":
            return "N/A"
        if isinstance(t, (int, float)) and t > 0:
            try:
                if t > 1e12:
                    return datetime.utcfromtimestamp(t / 1000.0).strftime("%Y-%m-%d %H:%M")
                return datetime.utcfromtimestamp(t).strftime("%Y-%m-%d %H:%M")
            except Exception:
                return str(t)
        return str(t)

    def _display_results(self) -> None:
        self.table.setRowCount(0)
        for evt in self.search_results:
            row = self.table.rowCount()
            self.table.insertRow(row)
            name = evt.get("source_name") or evt.get("trigger_id") or "—"
            ra_val = evt.get("ra")
            dec_val = evt.get("dec")
            ra_str = f"{float(ra_val):.4f}" if ra_val is not None else "N/A"
            dec_str = f"{float(dec_val):.4f}" if dec_val is not None else "N/A"
            typ = (
                evt.get("type")
                or evt.get("classification")
                or evt.get("event_type")
                or "—"
            )
            t = self._format_time(evt.get("time") or evt.get("timestamp"))
            for col, text in enumerate((str(name), ra_str, dec_str, str(typ), t)):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, col, item)

    def _refresh_results(self) -> None:
        if self.search_results:
            self._display_results()

    def _selected_event(self) -> Optional[dict]:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        idx = rows[0].row()
        if idx < 0 or idx >= len(self.search_results):
            return None
        return self.search_results[idx]

    # ----- détails -----

    def _get_transient_details(self) -> None:
        evt = self._selected_event()
        if evt is None:
            QMessageBox.warning(self, "Attention", "Sélectionnez un objet dans la liste")
            return
        if not ASTRO_COLIBRI_AVAILABLE or AstroColibriClient is None:
            QMessageBox.critical(self, "Erreur", "Module Astro-COLIBRI indisponible")
            return
        tid = evt.get("trigger_id")
        name = evt.get("source_name")
        uid = self.uid_edit.text().strip() or None
        self.status.setText("Chargement des détails…")

        def task():
            client = AstroColibriClient(uid=uid)
            return client.get_event(trigger_id=tid, source_name=name)

        def done(details):
            if details:
                self.status.setText("")
                self._show_transient_details(details)
            else:
                self.status.setText("Aucun détail.")
                QMessageBox.information(self, "Info", "Aucun détail trouvé")

        def err(msg: str):
            self.status.setText(f"Erreur : {msg}")
            QMessageBox.critical(self, "Erreur", f"Erreur récupération détails:\n{msg}")

        th, wk = run_in_thread(task, on_finished=done, on_error=err, parent=self)
        self._worker_refs.append((th, wk))

    @staticmethod
    def _deg_to_ra_hms(ra_deg: Any) -> str:
        if ra_deg is None:
            return "—"
        try:
            ra = float(ra_deg) % 360.0
            h = int(ra / 15.0)
            m = int((ra / 15.0 - h) * 60.0)
            s = ((ra / 15.0 - h) * 60.0 - m) * 60.0
            return f"{h:02d}:{m:02d}:{s:06.3f}"
        except (TypeError, ValueError):
            return str(ra_deg)

    @staticmethod
    def _deg_to_dec_dms(dec_deg: Any) -> str:
        if dec_deg is None:
            return "—"
        try:
            d = float(dec_deg)
            sign = "+" if d >= 0 else "-"
            d = abs(d)
            dd = int(d)
            m = int((d - dd) * 60.0)
            s = ((d - dd) * 60.0 - m) * 60.0
            return f"{sign}{dd:02d}:{m:02d}:{s:05.2f}"
        except (TypeError, ValueError):
            return str(dec_deg)

    @staticmethod
    def _time_from_obs(obs: Any) -> Optional[str]:
        if not isinstance(obs, dict):
            return None
        for key in ("time", "date", "mjd", "timestamp", "obs_time", "obs_date"):
            val = obs.get(key)
            if val is not None and val != "" and val != -1:
                return str(val)
        return None

    @staticmethod
    def _mag_from_obs(obs: Any) -> Optional[str]:
        if not isinstance(obs, dict):
            return None
        for key in ("mag", "magnitude", "mag_value", "mag_abs"):
            val = obs.get(key)
            if val is not None and val != "" and val != -1:
                try:
                    return str(float(val))
                except (TypeError, ValueError):
                    return str(val)
        return None

    def _photometry_last_time_and_mag(self, photometry: Any) -> Optional[tuple[str, str]]:
        """Dernière magnitude / temps (structure Astro-COLIBRI first/peak/last)."""
        if not photometry or not isinstance(photometry, dict):
            return None
        collected: list[tuple[Any, str, str]] = []

        def _parse_cmp(t: Any) -> Any:
            if isinstance(t, (int, float)) and t > 0:
                return float(t)
            s = str(t).strip()
            if not s:
                return None
            try:
                return float(s)
            except ValueError:
                return s

        top_last = photometry.get("last")
        if isinstance(top_last, dict):
            t = self._time_from_obs(top_last)
            m = self._mag_from_obs(top_last)
            if t:
                collected.append((_parse_cmp(t), t, m or "—"))

        for key, val in photometry.items():
            if key in ("first", "peak", "last") and val is top_last:
                continue
            if not isinstance(val, dict):
                continue
            last_obs = val.get("last")
            if not isinstance(last_obs, dict):
                continue
            t = self._time_from_obs(last_obs)
            m = self._mag_from_obs(last_obs)
            if t:
                collected.append((_parse_cmp(t), t, m or "—"))

        if not collected and isinstance(photometry.get("points"), list) and photometry["points"]:
            last_pt = photometry["points"][-1]
            t = self._time_from_obs(last_pt)
            m = self._mag_from_obs(last_pt)
            if t:
                collected.append((_parse_cmp(t), t, m or "—"))

        if not collected:
            return None

        def sort_key(item: tuple[Any, str, str]):
            comp = item[0]
            if isinstance(comp, (int, float)):
                return (1, comp)
            return (0, str(comp))

        collected.sort(key=sort_key)
        best = collected[-1]
        return (best[1], best[2])

    def _show_transient_details(self, details: dict) -> None:
        name = details.get("source_name") or details.get("trigger_id") or "Transient"
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Détails Astro-COLIBRI: {name}")
        dlg.resize(480, 280)
        lay = QVBoxLayout(dlg)

        identification = (
            details.get("astro_colibri_id")
            or details.get("identifier")
            or details.get("source_name")
            or details.get("trigger_id")
            or "—"
        )
        classification = details.get("classification") or details.get("type") or "—"
        last = self._photometry_last_time_and_mag(details.get("photometry"))
        last_mag = last[1] if last else "—"
        last_time = last[0] if last else "—"
        lines = [
            f"Identification: {identification}",
            f"Classification: {classification}",
            f"RA (hh:mm:ss): {self._deg_to_ra_hms(details.get('ra'))}",
            f"Dec (dd:mm:ss): {self._deg_to_dec_dms(details.get('dec'))}",
            f"Dernière magnitude: {last_mag}",
            f"Photometry last magnitude time: {last_time}",
        ]
        text = QPlainTextEdit("\n".join(lines))
        text.setReadOnly(True)
        lay.addWidget(text)

        row = QHBoxLayout()
        b_close = QPushButton("Fermer")
        b_close.clicked.connect(dlg.reject)
        b_glade = QPushButton("Top 10 GLADE+ → NINA (JSON)")
        b_glade.clicked.connect(lambda: self._export_glade_nina(details))
        row.addWidget(b_close)
        row.addWidget(b_glade)
        lay.addLayout(row)
        dlg.exec()

    # ----- export NINA / GLADE -----

    @staticmethod
    def _ra_dec_deg_to_nina_input(ra_deg: float, dec_deg: float) -> dict:
        ra_h = float(ra_deg) % 360.0 / 15.0
        ra_hours = int(ra_h)
        ra_m = (ra_h - ra_hours) * 60.0
        ra_minutes = int(ra_m)
        ra_seconds = (ra_m - ra_minutes) * 60.0
        dec = float(dec_deg)
        negative_dec = dec < 0
        ad = abs(dec)
        dec_degrees = int(ad)
        dec_m = (ad - dec_degrees) * 60.0
        dec_minutes = int(dec_m)
        dec_seconds = (dec_m - dec_minutes) * 60.0
        return {
            "RAHours": ra_hours,
            "RAMinutes": ra_minutes,
            "RASeconds": round(ra_seconds, 4),
            "NegativeDec": negative_dec,
            "DecDegrees": -dec_degrees if negative_dec else dec_degrees,
            "DecMinutes": dec_minutes,
            "DecSeconds": round(dec_seconds, 4),
        }

    def _build_nina_payload(self, target_name: str, ra_deg: float, dec_deg: float) -> dict:
        """Charge le template NINA si présent, sinon construit un DeepSkyObjectContainer."""
        coords = self._ra_dec_deg_to_nina_input(ra_deg, dec_deg)
        template_candidates = [
            self.base_dir / "templates" / "nina_target_template.json",
            Path(__file__).resolve().parents[2] / "templates" / "nina_target_template.json",
        ]
        for template_path in template_candidates:
            if not template_path.exists():
                continue
            try:
                with open(template_path, "r", encoding="utf-8") as f:
                    nina_data = json.load(f)
            except (OSError, ValueError) as exc:
                logger.warning("Template NINA illisible (%s): %s", template_path, exc)
                continue
            if "Target" in nina_data and isinstance(nina_data["Target"], dict):
                nina_data["Target"]["TargetName"] = target_name
                if "InputCoordinates" in nina_data["Target"]:
                    for k, v in coords.items():
                        nina_data["Target"]["InputCoordinates"][k] = v
            nina_data["Name"] = target_name
            items = nina_data.get("Items") or {}
            values = items.get("$values") or []
            if values and isinstance(values[0], dict) and "Coordinates" in values[0]:
                for k, v in coords.items():
                    values[0]["Coordinates"][k] = v
            return nina_data

        return {
            "$id": "1",
            "$type": "NINA.Sequencer.Container.DeepSkyObjectContainer, NINA.Sequencer",
            "Target": {
                "$id": "2",
                "$type": "NINA.Astrometry.InputTarget, NINA.Astrometry",
                "Expanded": True,
                "TargetName": target_name,
                "PositionAngle": 0.0,
                "InputCoordinates": {
                    "$id": "3",
                    "$type": "NINA.Astrometry.InputCoordinates, NINA.Astrometry",
                    **coords,
                },
            },
            "Name": target_name,
            "Items": {
                "$id": "6",
                "$type": (
                    "System.Collections.ObjectModel.ObservableCollection`1"
                    "[[NINA.Sequencer.SequenceItem.ISequenceItem, NINA.Sequencer]], "
                    "System.Collections.ObjectModel"
                ),
                "$values": [],
            },
            "Parent": None,
            "ErrorBehavior": 0,
            "Attempts": 1,
        }

    def _export_transient_to_nina(self) -> None:
        evt = self._selected_event()
        if evt is None:
            QMessageBox.warning(self, "Attention", "Sélectionnez une cible dans la liste")
            return
        name = evt.get("source_name") or evt.get("trigger_id") or "Transient"
        ra = evt.get("ra")
        dec = evt.get("dec")
        if ra is None or dec is None:
            QMessageBox.warning(self, "Attention", "Coordonnées (RA/Dec) manquantes pour cette cible")
            return
        try:
            ra_f = float(ra)
            dec_f = float(dec)
        except (TypeError, ValueError):
            QMessageBox.critical(self, "Erreur", "Coordonnées invalides")
            return

        nina_dir = (Path.home() / "Documents" / "N.I.N.A" / "Targets").resolve()
        try:
            nina_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(
                self, "Erreur", f"Impossible de créer le répertoire NINA Targets:\n{exc}"
            )
            return

        safe_name = "".join(c if c.isalnum() or c in " ._-" else "_" for c in str(name)).strip() or "target"
        safe_name = safe_name.replace(" ", "_")
        filepath = (nina_dir / f"{safe_name}.json").resolve()
        try:
            payload = self._build_nina_payload(str(name), ra_f, dec_f)
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
            try:
                if os.name == "nt":
                    os.startfile(nina_dir)  # type: ignore[attr-defined]
            except Exception:
                pass
            QMessageBox.information(
                self,
                "Succès",
                f"Fichier créé.\n\nDossier : {nina_dir}\n\nChemin complet:\n{filepath}",
            )
        except OSError as exc:
            logger.error("Export NINA: %s", exc)
            QMessageBox.critical(self, "Erreur", f"Impossible d'écrire le fichier:\n{exc}")

    def _export_glade_nina(self, details: dict) -> None:
        try:
            float(details.get("ra"))
            float(details.get("dec"))
        except (TypeError, ValueError):
            QMessageBox.warning(
                self,
                "GLADE+ / NINA",
                "Les coordonnées RA/Dec ne sont pas disponibles pour cet événement.",
            )
            return
        if transient_details_to_glade_export is None:
            QMessageBox.warning(
                self,
                "GLADE+",
                "Module core.glade_alert_targets indisponible dans cette distribution.",
            )
            return
        dest = get_existing_directory(
            self, "Dossier de sortie pour les JSON NINA (GLADE+)", str(Path.home())
        )
        if not dest:
            return
        try:
            _targets, paths = transient_details_to_glade_export(details, Path(dest))
            if not paths:
                QMessageBox.warning(
                    self,
                    "GLADE+",
                    "Aucune galaxie candidate. Vérifiez Gladeplus.h5 sous "
                    "%USERPROFILE%\\.npoap\\catalogues\\.",
                )
                return
            QMessageBox.information(
                self,
                "NINA",
                f"{len(paths)} fichier(s) créé(s) :\n\n" + "\n".join(str(p) for p in paths),
            )
        except FileNotFoundError as exc:
            QMessageBox.critical(self, "GLADE+", str(exc))
        except Exception as exc:
            logger.exception("Export GLADE NINA (COLIBRI Qt)")
            QMessageBox.critical(self, "Erreur", str(exc))
