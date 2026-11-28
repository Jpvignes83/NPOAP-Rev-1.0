# -*- coding: utf-8 -*-
"""Contrôle NINA Qt (phase 6a) — API HTTP v2, cibles depuis Observation de la Nuit."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional, Tuple

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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

from config import get_nina_config, persist_nina_config
from core.nina_client import NinaClient, NinaConnectionConfig
from core.nina_sequence import (
    NinaSequencePlan,
    NinaSequenceRunner,
    NinaSequenceTarget,
    build_filter_steps,
    parse_filter_names_csv,
)
from gui_qt.helpers.worker import run_in_thread
from gui_qt.manual_help import add_manual_help_header
from gui_qt.theme import muted_label_qss

if TYPE_CHECKING:
    from gui_qt.night_observation.models import EphemerisObject
    from gui_qt.night_observation.tab import NightObservationTab

logger = logging.getLogger(__name__)


class NinaControlTab(QWidget):
    """Pilotage NINA (Tailscale / réseau local) — phase 6a."""

    def __init__(
        self,
        parent: QWidget | None = None,
        night_observation_tab: Optional["NightObservationTab"] = None,
    ) -> None:
        super().__init__(parent)
        self._night_tab = night_observation_tab
        _nina = get_nina_config()
        self._host = str(_nina.get("host", "127.0.0.1"))
        self._port = str(_nina.get("port", 1888))
        self._protocol = str(_nina.get("protocol", "http"))
        self._capture_duration = str(_nina.get("capture_duration_s", 30.0))
        self._capture_gain = str(_nina.get("capture_gain", 56.0))
        self._slew_center = bool(_nina.get("slew_center", False))
        self._seq_filters = str(_nina.get("seq_filters", "G,G bp,G rp"))
        self._seq_frames = str(_nina.get("seq_frames_per_filter", 3))
        self._seq_cool = bool(_nina.get("seq_cool_camera", True))
        self._seq_cool_temp = str(_nina.get("seq_cool_target_c", -5.0))
        self._seq_park = bool(_nina.get("seq_park_at_end", True))
        self._seq_connect = bool(_nina.get("seq_connect_at_start", True))
        self._seq_guider = bool(_nina.get("seq_start_guider", False))
        self._seq_af = bool(_nina.get("seq_auto_focus", False))
        self._nina_busy = False
        self._nina_abort_event = threading.Event()
        self._async_thread = None
        self._build_ui()

    def set_night_observation_tab(self, tab: Optional["NightObservationTab"]) -> None:
        self._night_tab = tab

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        add_manual_help_header(root, "14-controle-nina", self)

        intro = QLabel(
            "NINA doit être lancé sur le PC télescope (API avancée, port 1888). "
            "Slew et séquence utilisent les cibles cochées (☑) dans "
            "« Observation de la Nuit »."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(muted_label_qss())
        root.addWidget(intro)

        nina = QGroupBox("Connexion NINA (HTTP)")
        nl = QVBoxLayout(nina)

        conn = QHBoxLayout()
        self.host_edit = QLineEdit(self._host)
        self.port_edit = QLineEdit(self._port)
        self.port_edit.setMaximumWidth(70)
        self.protocol_combo = QComboBox()
        self.protocol_combo.addItems(["http", "https"])
        self.protocol_combo.setCurrentText(self._protocol)
        conn.addWidget(QLabel("Hôte:"))
        conn.addWidget(self.host_edit, 1)
        conn.addWidget(QLabel("Port:"))
        conn.addWidget(self.port_edit)
        conn.addWidget(QLabel("Protocole:"))
        conn.addWidget(self.protocol_combo)
        btn_save = QPushButton("Enregistrer")
        btn_save.clicked.connect(self._nina_save_config)
        conn.addWidget(btn_save)
        btn_test = QPushButton("Tester connexion")
        btn_test.clicked.connect(self._nina_test_connection)
        conn.addWidget(btn_test)
        btn_all = QPushButton("Connecter tout")
        btn_all.clicked.connect(self._nina_connect_all)
        conn.addWidget(btn_all)
        nl.addLayout(conn)

        self.status_lbl = QLabel("Non testé")
        self.status_lbl.setStyleSheet(muted_label_qss())
        nl.addWidget(self.status_lbl)

        act = QHBoxLayout()
        self.slew_center_cb = QCheckBox("Slew + centrage (plate-solve NINA)")
        self.slew_center_cb.setChecked(self._slew_center)
        act.addWidget(self.slew_center_cb)
        btn_slew = QPushButton("Slew vers cible cochée (1 seule)")
        btn_slew.clicked.connect(self._nina_slew_selected)
        act.addWidget(btn_slew)
        act.addStretch(1)
        nl.addLayout(act)

        cap = QHBoxLayout()
        self.dur_edit = QLineEdit(self._capture_duration)
        self.dur_edit.setMaximumWidth(70)
        self.gain_edit = QLineEdit(self._capture_gain)
        self.gain_edit.setMaximumWidth(70)
        cap.addWidget(QLabel("Capture test — durée (s):"))
        cap.addWidget(self.dur_edit)
        cap.addWidget(QLabel("Gain:"))
        cap.addWidget(self.gain_edit)
        btn_cap = QPushButton("Capture test")
        btn_cap.clicked.connect(self._nina_capture_test)
        cap.addWidget(btn_cap)
        cap.addStretch(1)
        nl.addLayout(cap)

        seq = QGroupBox("Séquence (cibles ☑ Observation de la Nuit)")
        sf = QFormLayout(seq)
        self.filters_edit = QLineEdit(self._seq_filters)
        self.frames_edit = QLineEdit(self._seq_frames)
        self.frames_edit.setMaximumWidth(60)
        filt_row = QHBoxLayout()
        filt_row.addWidget(self.filters_edit, 1)
        filt_row.addWidget(QLabel("Images/filtre :"))
        filt_row.addWidget(self.frames_edit)
        sf.addRow("Filtres NINA", filt_row)

        opt = QHBoxLayout()
        self.cool_cb = QCheckBox("Refroidir")
        self.cool_cb.setChecked(self._seq_cool)
        self.cool_temp = QLineEdit(self._seq_cool_temp)
        self.cool_temp.setMaximumWidth(60)
        self.connect_cb = QCheckBox("Connecter au début")
        self.connect_cb.setChecked(self._seq_connect)
        self.guider_cb = QCheckBox("Guidage")
        self.guider_cb.setChecked(self._seq_guider)
        self.af_cb = QCheckBox("AF / cible")
        self.af_cb.setChecked(self._seq_af)
        self.park_cb = QCheckBox("Park fin")
        self.park_cb.setChecked(self._seq_park)
        opt.addWidget(self.cool_cb)
        opt.addWidget(QLabel("°C :"))
        opt.addWidget(self.cool_temp)
        opt.addWidget(self.connect_cb)
        opt.addWidget(self.guider_cb)
        opt.addWidget(self.af_cb)
        opt.addWidget(self.park_cb)
        opt.addStretch(1)
        sf.addRow(opt)

        run = QHBoxLayout()
        btn_run = QPushButton("Lancer séquence")
        btn_run.clicked.connect(self._nina_run_sequence)
        run.addWidget(btn_run)
        btn_stop = QPushButton("Arrêter")
        btn_stop.clicked.connect(self._nina_stop_sequence)
        run.addWidget(btn_stop)
        btn_filt = QPushButton("Lister filtres NINA")
        btn_filt.clicked.connect(self._nina_list_filters)
        run.addWidget(btn_filt)
        self.progress_lbl = QLabel("")
        self.progress_lbl.setStyleSheet(muted_label_qss())
        run.addWidget(self.progress_lbl, 1)
        sf.addRow(run)
        nl.addWidget(seq)
        root.addWidget(nina)

        log_box = QGroupBox("Journal")
        ll = QVBoxLayout(log_box)
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMaximumBlockCount(2000)
        ll.addWidget(self.log_text)
        root.addWidget(log_box, 1)

    def _require_night_tab(self) -> "NightObservationTab":
        if self._night_tab is None:
            raise RuntimeError("L'onglet « Observation de la Nuit » n'est pas disponible.")
        return self._night_tab

    def _nina_log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        self.log_text.appendPlainText(line)
        self.log_text.moveCursor(QTextCursor.MoveOperation.End)

    def _nina_parse_connection_config(self) -> NinaConnectionConfig:
        host = self.host_edit.text().strip()
        try:
            port = int(self.port_edit.text().strip())
        except ValueError as exc:
            raise ValueError("Port NINA invalide") from exc
        protocol = (self.protocol_combo.currentText() or "http").strip().lower()
        return NinaConnectionConfig(host=host, port=port, protocol=protocol)

    def _nina_build_client(self) -> NinaClient:
        return NinaClient(self._nina_parse_connection_config())

    def _nina_save_config(self) -> None:
        try:
            cfg = self._nina_parse_connection_config()
            dur = float(self.dur_edit.text().strip().replace(",", "."))
            gain = float(self.gain_edit.text().strip().replace(",", "."))
            frames = int(self.frames_edit.text().strip())
            cool_t = float(self.cool_temp.text().strip().replace(",", "."))
            persist_nina_config(
                host=cfg.host,
                port=cfg.port,
                protocol=cfg.protocol,
                capture_duration_s=dur,
                capture_gain=gain,
                slew_center=self.slew_center_cb.isChecked(),
                seq_filters=self.filters_edit.text().strip(),
                seq_frames_per_filter=frames,
                seq_cool_camera=self.cool_cb.isChecked(),
                seq_cool_target_c=cool_t,
                seq_park_at_end=self.park_cb.isChecked(),
                seq_connect_at_start=self.connect_cb.isChecked(),
                seq_start_guider=self.guider_cb.isChecked(),
                seq_auto_focus=self.af_cb.isChecked(),
            )
            self._nina_log(f"Paramètres NINA enregistrés ({cfg.base_url})")
            QMessageBox.information(self, "NINA", "Configuration enregistrée dans config.json.")
        except Exception as e:
            QMessageBox.critical(self, "NINA", str(e))

    def _nina_set_busy(self, busy: bool) -> None:
        self._nina_busy = busy

    def _nina_run_async(self, label: str, worker) -> None:
        if self._nina_busy:
            QMessageBox.warning(self, "NINA", "Une opération NINA est déjà en cours.")
            return

        def task():
            self._nina_set_busy(True)
            try:
                return worker()
            finally:
                self._nina_set_busy(False)

        def on_ok(_result):
            pass

        def on_err(err: str):
            self._nina_on_error(label, err)

        self._nina_log(f"▶ {label}…")
        self._async_thread = run_in_thread(
            task, on_finished=on_ok, on_error=on_err, parent=self
        )

    def _nina_on_error(self, label: str, err: str) -> None:
        self._nina_log(f"✗ {label} : {err}")
        self.status_lbl.setText(f"Erreur : {err[:80]}")
        QMessageBox.critical(self, "NINA", f"{label}\n\n{err}")

    def _nina_on_success(self, message: str) -> None:
        self._nina_log(f"✓ {message}")
        self.status_lbl.setText(message[:120])

    def _nina_test_connection(self) -> None:
        def work():
            client = self._nina_build_client()
            return client.test_connection()

        def on_ok(test):
            self._nina_log(test.message)
            self.status_lbl.setText(test.message)
            if not test.success:
                QMessageBox.warning(self, "NINA", test.message)

        def on_err(err: str):
            self._nina_on_error("Test connexion", err)

        if self._nina_busy:
            QMessageBox.warning(self, "NINA", "Une opération NINA est déjà en cours.")
            return
        self._nina_log("▶ Test connexion…")
        self._async_thread = run_in_thread(
            work, on_finished=on_ok, on_error=on_err, parent=self
        )

    def _nina_connect_all(self) -> None:
        def work():
            client = self._nina_build_client()
            results = client.connect_all()
            lines = []
            for device, res in results:
                ok = "OK" if res.ok and not res.error else "échec"
                lines.append(f"{device}: {ok}")
            msg = "Connexion — " + ", ".join(lines)
            test = client.test_connection()
            return msg, test

        def on_ok(pair):
            msg, test = pair
            self._nina_log(msg)
            self._nina_on_success(test.message if test.success else msg)

        def on_err(err: str):
            self._nina_on_error("Connexion périphériques", err)

        if self._nina_busy:
            QMessageBox.warning(self, "NINA", "Une opération NINA est déjà en cours.")
            return
        self._nina_log("▶ Connexion périphériques…")
        self._async_thread = run_in_thread(
            work, on_finished=on_ok, on_error=on_err, parent=self
        )

    def _nina_resolve_slew_target(self) -> Tuple[str, float, float]:
        night = self._require_night_tab()
        selected = night._get_selected_objects()
        if len(selected) == 1:
            obj = selected[0]
            return obj.name, float(obj.ra), float(obj.dec)
        if len(selected) > 1:
            raise ValueError(
                "Cochez une seule cible dans « Observation de la Nuit » pour le slew."
            )
        manual = night._parse_manual_icrs_deg_for_export()
        if manual is not None:
            ra_deg, dec_deg = manual
            return "ICRS saisi", ra_deg, dec_deg
        raise ValueError(
            "Cochez une cible dans « Observation de la Nuit », "
            "ou renseignez les coordonnées ICRS manuelles."
        )

    def _nina_slew_selected(self) -> None:
        try:
            name, ra_deg, dec_deg = self._nina_resolve_slew_target()
        except Exception as e:
            QMessageBox.warning(self, "Slew", str(e))
            return
        center = self.slew_center_cb.isChecked()

        def work():
            client = self._nina_build_client()
            client.slew_to_target(name, ra_deg, dec_deg, center=center)
            msg = f"Slew terminé — {name} (RA {ra_deg:.4f}°, Dec {dec_deg:+.4f}°)"
            if center:
                msg += " [avec centrage]"
            return msg

        def on_ok(msg):
            self._nina_on_success(msg)

        def on_err(err: str):
            self._nina_on_error("Slew", err)

        if self._nina_busy:
            QMessageBox.warning(self, "NINA", "Une opération NINA est déjà en cours.")
            return
        self._nina_log("▶ Slew…")
        self._async_thread = run_in_thread(
            work, on_finished=on_ok, on_error=on_err, parent=self
        )

    def _nina_capture_test(self) -> None:
        def work():
            dur = float(self.dur_edit.text().strip().replace(",", "."))
            gain = float(self.gain_edit.text().strip().replace(",", "."))
            target_name = ""
            try:
                name, _, _ = self._nina_resolve_slew_target()
                target_name = name
            except ValueError:
                pass
            client = self._nina_build_client()
            _, equipment = client.get_equipment_info()
            if gain <= 0 and equipment:
                cam = equipment.get("Camera") or {}
                try:
                    default_g = float(cam.get("DefaultGain", cam.get("Gain", gain)))
                    if default_g > 0:
                        gain = default_g
                except (TypeError, ValueError):
                    pass
            filt = client.prepare_filter_for_light_capture(preferred="G", equipment=equipment)
            client.capture_checked(
                dur,
                gain,
                target_name=target_name,
                filter_name=filt,
                wait_complete=True,
            )
            msg = f"Capture terminée — {dur}s @ gain {gain:g}"
            if filt:
                msg += f", filtre {filt}"
            if target_name:
                msg += f" ({target_name})"
            return msg, filt, gain

        def on_ok(result):
            msg, filt, gain = result
            if filt:
                self._nina_log(f"Filtre pour capture : {filt}")
            self._nina_on_success(msg)

        def on_err(err: str):
            self._nina_on_error("Capture test", err)

        if self._nina_busy:
            QMessageBox.warning(self, "NINA", "Une opération NINA est déjà en cours.")
            return
        self._nina_log("▶ Capture test…")
        self._async_thread = run_in_thread(
            work, on_finished=on_ok, on_error=on_err, parent=self
        )

    def _get_selected_objects_ordered(self) -> List["EphemerisObject"]:
        night = self._require_night_tab()
        return night.get_selected_objects_ordered()

    def _nina_build_sequence_plan(self, targets: List["EphemerisObject"]) -> NinaSequencePlan:
        dur = float(self.dur_edit.text().strip().replace(",", "."))
        gain = float(self.gain_edit.text().strip().replace(",", "."))
        frames = int(self.frames_edit.text().strip())
        cool_t = float(self.cool_temp.text().strip().replace(",", "."))
        filter_names = parse_filter_names_csv(self.filters_edit.text())
        filter_steps = build_filter_steps(filter_names, frames)
        seq_targets = [
            NinaSequenceTarget(name=obj.name, ra_deg=float(obj.ra), dec_deg=float(obj.dec))
            for obj in targets
        ]
        return NinaSequencePlan(
            targets=seq_targets,
            filter_steps=filter_steps,
            duration_s=dur,
            gain=gain,
            center_slew=self.slew_center_cb.isChecked(),
            cool_camera=self.cool_cb.isChecked(),
            cool_target_c=cool_t,
            park_at_end=self.park_cb.isChecked(),
            connect_at_start=self.connect_cb.isChecked(),
            start_guider=self.guider_cb.isChecked(),
            auto_focus_per_target=self.af_cb.isChecked(),
        )

    def _nina_stop_sequence(self) -> None:
        if self._nina_busy:
            self._nina_abort_event.set()
            self._nina_log("Arrêt demandé…")
            self.progress_lbl.setText("Arrêt en cours…")
        else:
            QMessageBox.information(self, "NINA", "Aucune séquence en cours.")

    def _nina_list_filters(self) -> None:
        def work():
            client = self._nina_build_client()
            _, equipment = client.get_equipment_info()
            filters = client.list_filters(equipment)
            if not filters:
                return "Aucun filtre listé (roue non connectée ou API sans AvailableFilters)."
            return "Filtres NINA : " + ", ".join(
                f"{f.name} (id {f.filter_id})" for f in filters
            )

        def on_ok(msg: str):
            self._nina_log(msg)
            self.status_lbl.setText(msg[:120])

        def on_err(err: str):
            self._nina_on_error("Liste filtres", err)

        if self._nina_busy:
            QMessageBox.warning(self, "NINA", "Une opération NINA est déjà en cours.")
            return
        self._nina_log("▶ Liste filtres…")
        self._async_thread = run_in_thread(
            work, on_finished=on_ok, on_error=on_err, parent=self
        )

    def _nina_run_sequence(self) -> None:
        try:
            targets = self._get_selected_objects_ordered()
        except RuntimeError as e:
            QMessageBox.critical(self, "Séquence NINA", str(e))
            return
        if not targets:
            QMessageBox.warning(
                self,
                "Séquence NINA",
                "Cochez au moins une cible dans « Observation de la Nuit » (☑).",
            )
            return
        if self._nina_busy:
            QMessageBox.warning(self, "NINA", "Une opération NINA est déjà en cours.")
            return
        try:
            plan = self._nina_build_sequence_plan(targets)
        except Exception as e:
            QMessageBox.critical(self, "Séquence NINA", str(e))
            return

        n_targets = len(targets)
        n_frames = sum(s.frame_count for s in plan.filter_steps) * n_targets
        reply = QMessageBox.question(
            self,
            "Confirmer la séquence",
            f"Lancer la séquence sur {n_targets} cible(s) ?\n"
            f"Environ {n_frames} exposition(s) de {plan.duration_s}s "
            f"(gain {plan.gain}).\n\n"
            "NINA doit être prêt ; l'arrêt demande « Arrêter ».",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._nina_abort_event.clear()
        self.progress_lbl.setText("Séquence…")

        def work():
            self._nina_set_busy(True)
            try:
                client = self._nina_build_client()
                lines: list[str] = []
                runner = NinaSequenceRunner(
                    client,
                    plan,
                    log=lambda m: lines.append(str(m)),
                    should_abort=lambda: self._nina_abort_event.is_set(),
                    on_progress=lambda t: lines.append(f"[progress] {t}"),
                )
                result = runner.run()
                return result, lines
            finally:
                self._nina_set_busy(False)

        def on_ok(pair):
            result, lines = pair
            for line in lines:
                self._nina_log(line)
            if result.aborted:
                msg = (
                    f"Séquence interrompue — {result.targets_done} cible(s), "
                    f"{result.frames_taken} image(s) avant arrêt"
                )
                self._nina_log(f"■ {msg}")
                self.status_lbl.setText(msg)
                self.progress_lbl.setText("Interrompu")
                QMessageBox.information(self, "Séquence NINA", msg)
            else:
                msg = (
                    f"Séquence OK — {result.targets_done} cible(s), "
                    f"{result.frames_taken} image(s)"
                )
                self._nina_on_success(msg)
                self.progress_lbl.setText("Terminé")
                QMessageBox.information(self, "Séquence NINA", msg)

        def on_err(err: str):
            self.progress_lbl.setText("Erreur")
            self._nina_on_error("Séquence", err)

        self._nina_log(
            f"▶ Séquence : {n_targets} cible(s), "
            f"{sum(s.frame_count for s in plan.filter_steps)} img/cible"
        )
        self._async_thread = run_in_thread(
            work, on_finished=on_ok, on_error=on_err, parent=self
        )
