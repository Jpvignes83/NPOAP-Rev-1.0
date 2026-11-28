# -*- coding: utf-8 -*-
"""Cordes multiples + modèle OBJ + fit_shape SORA (phase 6c2) — shell Qt, sans Tk."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import config
from gui_qt.helpers.filedialog import get_open_file_name
from gui_qt.helpers.worker import run_in_thread
from gui_qt.theme import muted_label_qss

logger = logging.getLogger(__name__)


def _obs_from_config() -> tuple[str, float, float, float]:
    o = getattr(config, "OBSERVATORY", None) or {}
    name = str(o.get("name", "") or "").strip() or "Site"
    try:
        lat = float(o.get("latitude", o.get("lat", 0.0)))
    except (TypeError, ValueError):
        lat = 0.0
    try:
        lon = float(o.get("longitude", o.get("lon", 0.0)))
    except (TypeError, ValueError):
        lon = 0.0
    try:
        elev = float(o.get("elevation", o.get("elev", 0.0)))
    except (TypeError, ValueError):
        elev = 0.0
    return name, lon, lat, elev


def _parse_float(raw: str, default: float) -> float:
    try:
        return float((raw or "").strip().replace(",", "."))
    except (TypeError, ValueError):
        return default


def _parse_int(raw: str, default: int) -> int:
    try:
        return int(float((raw or "").strip().replace(",", ".")))
    except (TypeError, ValueError):
        return default


class OccultationsChordsPanel(QWidget):
    """UI cordes / OBJ / fit_shape branchée sur un Occultation SORA."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        project_root: Path | None = None,
        get_current_lc: Callable[[], Any] | None = None,
        append_log: Callable[[str], None] | None = None,
        set_status: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.project_root = Path(project_root) if project_root else Path.home()
        self.get_current_lc = get_current_lc
        self.append_log = append_log or (lambda _m: None)
        self.set_status = set_status or (lambda _m: None)
        self._occ: Any = None
        self._worker_refs: list = []
        self._build_ui()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Colonne A — Occultation
        setup = QGroupBox("2. Occultation (Star + Body)")
        sf = QFormLayout(setup)
        sf.setContentsMargins(6, 6, 6, 6)

        self.star_code = QLineEdit()
        self.star_code.setPlaceholderText("Gaia source_id")
        self.star_coord = QLineEdit()
        self.star_coord.setPlaceholderText("hh mm ss.ss +dd mm ss.ss")
        self.body_name = QLineEdit()
        self.body_name.setPlaceholderText("SBDB / spkid")
        self.occ_time = QLineEdit()
        self.occ_time.setPlaceholderText("UTC ISO")
        self.ephem_mode = QLineEdit("horizons")
        self.ephem_mode.setPlaceholderText("horizons | vide")

        sf.addRow("Gaia :", self.star_code)
        sf.addRow("Coord :", self.star_coord)
        sf.addRow("Corps :", self.body_name)
        sf.addRow("Temps :", self.occ_time)
        sf.addRow("Éphém. :", self.ephem_mode)
        b_create = QPushButton("Créer Occultation")
        b_create.clicked.connect(self._create_occultation)
        sf.addRow(b_create)
        root.addWidget(setup, 1)

        # Colonne B — Cordes
        chords = QGroupBox("3. Cordes multiples")
        cl = QVBoxLayout(chords)
        cl.setContentsMargins(6, 6, 6, 6)
        hint = QLabel("Observer + LC courante ou fichier.")
        hint.setWordWrap(True)
        hint.setStyleSheet(muted_label_qss())
        cl.addWidget(hint)

        cf = QFormLayout()
        self.chord_name = QLineEdit("corde_1")
        name0, lon0, lat0, h0 = _obs_from_config()
        self.obs_name = QLineEdit(name0)
        self.obs_lon = QLineEdit(f"{lon0:.6f}")
        self.obs_lat = QLineEdit(f"{lat0:.6f}")
        self.obs_h = QLineEdit(f"{h0:.1f}")
        self.chord_lc_path = QLineEdit()
        self.chord_exptime = QLineEdit("0.1")
        self.chord_usecols = QLineEdit("0,1")
        cf.addRow("Nom :", self.chord_name)
        cf.addRow("Site :", self.obs_name)
        cf.addRow("Lon/Lat/h :", self._triple(self.obs_lon, self.obs_lat, self.obs_h))
        row_lc = QHBoxLayout()
        row_lc.addWidget(self.chord_lc_path, 1)
        b_pick = QPushButton("LC…")
        b_pick.clicked.connect(self._pick_chord_lc)
        row_lc.addWidget(b_pick)
        rw = QWidget()
        rw.setLayout(row_lc)
        cf.addRow("Fichier :", rw)
        cf.addRow("Exp./cols :", self._pair(self.chord_exptime, self.chord_usecols))
        cl.addLayout(cf)

        brow = QHBoxLayout()
        b_add_cur = QPushButton("LC courante")
        b_add_cur.clicked.connect(self._add_chord_from_current_lc)
        brow.addWidget(b_add_cur)
        b_add_file = QPushButton("Fichier")
        b_add_file.clicked.connect(self._add_chord_from_file)
        brow.addWidget(b_add_file)
        b_plot = QPushButton("Tracer")
        b_plot.clicked.connect(self._plot_chords)
        brow.addWidget(b_plot)
        cl.addLayout(brow)

        self.chords_table = QTableWidget(0, 4)
        self.chords_table.setHorizontalHeaderLabels(["Nom", "Obs.", "Lon", "Lat"])
        self.chords_table.horizontalHeader().setStretchLastSection(True)
        self.chords_table.setMaximumHeight(120)
        cl.addWidget(self.chords_table, 1)
        root.addWidget(chords, 1)

        # Colonne C — OBJ + fit_shape
        shape = QGroupBox("4. Modèle OBJ + fit_shape")
        sh = QFormLayout(shape)
        sh.setContentsMargins(6, 6, 6, 6)
        obj_row = QHBoxLayout()
        self.obj_path = QLineEdit()
        self.obj_path.setPlaceholderText("fichier .obj")
        obj_row.addWidget(self.obj_path, 1)
        b_obj = QPushButton("…")
        b_obj.clicked.connect(self._pick_obj)
        obj_row.addWidget(b_obj)
        b_prev = QPushButton("3D")
        b_prev.clicked.connect(self._preview_obj)
        obj_row.addWidget(b_prev)
        ow = QWidget()
        ow.setLayout(obj_row)
        sh.addRow("OBJ :", ow)

        self.fit_cf = QLineEdit("0")
        self.fit_dcf = QLineEdit("50")
        self.fit_cg = QLineEdit("0")
        self.fit_dcg = QLineEdit("50")
        self.fit_scale = QLineEdit("1")
        self.fit_dscale = QLineEdit("0.2")
        self.fit_loop = QLineEdit("20000")
        self.fit_sigma = QLineEdit("1")
        self.fit_merr = QLineEdit("0")
        sh.addRow("c_f / dc_f :", self._pair(self.fit_cf, self.fit_dcf))
        sh.addRow("c_g / dc_g :", self._pair(self.fit_cg, self.fit_dcg))
        sh.addRow("scale / dscale :", self._pair(self.fit_scale, self.fit_dscale))
        sh.addRow("loop/σ/err :", self._triple(self.fit_loop, self.fit_sigma, self.fit_merr))

        fit_row = QHBoxLayout()
        b_apply = QPushButton("Appliquer OBJ")
        b_apply.clicked.connect(self._apply_obj_to_body)
        fit_row.addWidget(b_apply)
        b_fit = QPushButton("fit_shape")
        b_fit.clicked.connect(self._run_fit_shape)
        fit_row.addWidget(b_fit)
        sh.addRow(fit_row)

        tip = QLabel("≥1 corde + Body.shape (.obj). Loops longs possibles.")
        tip.setWordWrap(True)
        tip.setStyleSheet(muted_label_qss())
        sh.addRow(tip)
        root.addWidget(shape, 1)

    @staticmethod
    def _pair(a: QLineEdit, b: QLineEdit) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(a)
        h.addWidget(QLabel("/"))
        h.addWidget(b)
        return w

    @staticmethod
    def _triple(a: QLineEdit, b: QLineEdit, c: QLineEdit) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(a)
        h.addWidget(b)
        h.addWidget(c)
        return w

    def _require_occ(self) -> bool:
        if self._occ is None:
            QMessageBox.warning(self, "Occultation", "Créez d'abord une Occultation SORA.")
            return False
        return True

    def _create_occultation(self) -> None:
        code = (self.star_code.text() or "").strip()
        coord = (self.star_coord.text() or "").strip()
        body = (self.body_name.text() or "").strip()
        time_s = (self.occ_time.text() or "").strip()
        if not body:
            QMessageBox.warning(self, "Occultation", "Nom du corps requis.")
            return
        if not time_s:
            QMessageBox.warning(self, "Occultation", "Temps UTC requis.")
            return
        if not code and not coord:
            QMessageBox.warning(self, "Occultation", "Indiquez un code Gaia ou des coordonnées.")
            return
        ephem = (self.ephem_mode.text() or "").strip() or None
        self.set_status("Création Occultation SORA…")

        def work():
            from sora import Body, Occultation, Star

            if code:
                star = Star(code=code, verbose=False)
            else:
                star = Star(coord=coord, local=True, nomad=False, verbose=False)
            body_kw: dict[str, Any] = {"name": body}
            if ephem:
                body_kw["ephem"] = ephem
            obj = (self.obj_path.text() or "").strip()
            if obj and Path(obj).is_file():
                body_kw["shape"] = obj
            body_obj = Body(**body_kw)
            return Occultation(star=star, body=body_obj, time=time_s)

        def done(occ):
            self._occ = occ
            self._refresh_chords_table()
            self.append_log(f"\nOccultation créée: body={body} time={time_s}\n{occ}\n")
            self.set_status("Occultation prête — ajoutez des cordes.")

        def on_err(err: str):
            self.set_status(f"Création Occultation échouée: {err}")
            QMessageBox.critical(self, "Occultation", err)

        self._worker_refs.append(
            run_in_thread(work, on_finished=done, on_error=on_err, parent=self)
        )

    def _make_observer(self) -> Any:
        from sora import Observer

        return Observer(
            name=(self.obs_name.text() or "Site").strip() or "Site",
            lon=_parse_float(self.obs_lon.text(), 0.0),
            lat=_parse_float(self.obs_lat.text(), 0.0),
            height=_parse_float(self.obs_h.text(), 0.0),
        )

    def _load_lc_from_path(self, path: Path) -> Any:
        from sora import LightCurve

        exptime = _parse_float(self.chord_exptime.text(), 0.1)
        raw_cols = (self.chord_usecols.text() or "0,1").replace(";", ",")
        usecols = [int(p.strip()) for p in raw_cols.split(",") if p.strip()]
        if len(usecols) != 2:
            raise ValueError("usecols : 2 colonnes (temps, flux).")
        return LightCurve(
            name=path.stem, file=str(path), exptime=float(exptime), usecols=usecols
        )

    def _add_chord(self, lc: Any, name: str) -> None:
        if not self._require_occ():
            return
        obs = self._make_observer()
        try:
            self._occ.chords.add_chord(name=name, observer=obs, lightcurve=lc)
        except Exception as ex:
            logger.error("add_chord: %s", ex, exc_info=True)
            QMessageBox.critical(self, "Corde", str(ex))
            return
        self._refresh_chords_table()
        self.append_log(f"Corde ajoutée: {name} @ {obs.name}\n")
        self.set_status(f"Corde « {name} » ajoutée.")

    def _add_chord_from_current_lc(self) -> None:
        if not self._require_occ():
            return
        lc = self.get_current_lc() if self.get_current_lc else None
        if lc is None:
            QMessageBox.warning(
                self,
                "Corde",
                "Aucune LC courante — chargez une LightCurve dans le panneau du dessus "
                "ou utilisez « Ajouter corde (fichier) ».",
            )
            return
        name = (self.chord_name.text() or "").strip() or getattr(lc, "name", "corde")
        self._add_chord(lc, name)

    def _pick_chord_lc(self) -> None:
        base = self.project_root / "output"
        path = get_open_file_name(
            self,
            "Courbe de lumière (corde)",
            str(base if base.is_dir() else self.project_root),
            "Données (*.dat *.txt *.csv);;Tous (*.*)",
        )
        if path:
            self.chord_lc_path.setText(path)

    def _add_chord_from_file(self) -> None:
        if not self._require_occ():
            return
        path = Path((self.chord_lc_path.text() or "").strip())
        if not path.is_file():
            QMessageBox.warning(self, "Corde", "Fichier LC introuvable.")
            return
        try:
            lc = self._load_lc_from_path(path)
        except Exception as ex:
            QMessageBox.critical(self, "Corde", str(ex))
            return
        name = (self.chord_name.text() or "").strip() or path.stem
        self._add_chord(lc, name)

    def _refresh_chords_table(self) -> None:
        self.chords_table.setRowCount(0)
        if self._occ is None:
            return
        items: list[Any] = []
        cl = self._occ.chords
        try:
            if hasattr(cl, "values"):
                items = list(cl.values())
            else:
                items = list(cl)
        except Exception as ex:
            logger.warning("Liste cordes: %s", ex)
            items = []
        for ch in items:
            row = self.chords_table.rowCount()
            self.chords_table.insertRow(row)
            name = getattr(ch, "name", str(ch))
            obs = getattr(ch, "observer", None)
            oname = getattr(obs, "name", "") if obs is not None else ""
            lon = getattr(obs, "lon", "") if obs is not None else ""
            lat = getattr(obs, "lat", "") if obs is not None else ""
            self.chords_table.setItem(row, 0, QTableWidgetItem(str(name)))
            self.chords_table.setItem(row, 1, QTableWidgetItem(str(oname)))
            self.chords_table.setItem(row, 2, QTableWidgetItem(str(lon)))
            self.chords_table.setItem(row, 3, QTableWidgetItem(str(lat)))

    def _plot_chords(self) -> None:
        if not self._require_occ():
            return
        try:
            self._occ.plot_chords()
            self.set_status("plot_chords — fenêtre matplotlib.")
        except Exception as ex:
            self.set_status(f"plot_chords échoué: {ex}")
            QMessageBox.warning(self, "Cordes", str(ex))

    def _pick_obj(self) -> None:
        path = get_open_file_name(
            self,
            "Modèle de forme OBJ",
            str(self.project_root),
            "OBJ (*.obj);;Tous (*.*)",
        )
        if path:
            self.obj_path.setText(path)

    def _preview_obj(self) -> None:
        try:
            from gui_qt.asteroid_photometry.damit_shape_viewer import DamitShapeViewerDialog
        except Exception as ex:
            QMessageBox.critical(self, "Prévisualisation", f"Viewer indisponible: {ex}")
            return
        initial = (self.obj_path.text() or "").strip()
        init_dir = str(Path(initial).parent) if initial else str(self.project_root)
        dlg = DamitShapeViewerDialog(initial_dir=init_dir, parent=self)
        dlg.exec()

    def _apply_obj_to_body(self) -> None:
        if not self._require_occ():
            return
        path = (self.obj_path.text() or "").strip()
        if not path or not Path(path).is_file():
            QMessageBox.warning(self, "OBJ", "Fichier .obj introuvable.")
            return
        try:
            body = getattr(self._occ, "body", None)
            if body is None:
                raise RuntimeError("Occultation sans body.")
            # Prefer assigning path / Shape3D
            try:
                from sora.body.shape import Shape3D

                body.shape = Shape3D(path)
            except Exception:
                body.shape = path
            self.append_log(f"Shape OBJ appliqué: {path}\n")
            self.set_status("OBJ appliqué au Body.")
        except Exception as ex:
            logger.error("apply OBJ: %s", ex, exc_info=True)
            QMessageBox.critical(self, "OBJ", str(ex))

    def _run_fit_shape(self) -> None:
        if not self._require_occ():
            return
        body = getattr(self._occ, "body", None)
        if body is None or getattr(body, "shape", None) is None:
            path = (self.obj_path.text() or "").strip()
            if path and Path(path).is_file():
                self._apply_obj_to_body()
            else:
                QMessageBox.warning(
                    self,
                    "fit_shape",
                    "Body sans shape — choisissez un fichier .obj et appliquez-le.",
                )
                return
        kwargs = dict(
            center_f=_parse_float(self.fit_cf.text(), 0.0),
            dcenter_f=_parse_float(self.fit_dcf.text(), 50.0),
            center_g=_parse_float(self.fit_cg.text(), 0.0),
            dcenter_g=_parse_float(self.fit_dcg.text(), 50.0),
            scale=_parse_float(self.fit_scale.text(), 1.0),
            dscale=_parse_float(self.fit_dscale.text(), 0.2),
            loop=max(100, _parse_int(self.fit_loop.text(), 20000)),
            sigma_result=_parse_float(self.fit_sigma.text(), 1.0),
            model_error=_parse_float(self.fit_merr.text(), 0.0),
        )
        occ = self._occ
        self.set_status(f"fit_shape en cours (loop={kwargs['loop']})…")

        def work():
            return occ.fit_shape(**kwargs)

        def done(chi2):
            fitted = getattr(occ, "fitted_params", None)
            chi2p = getattr(occ, "chi2_params", None)
            self.append_log(
                "\nfit_shape terminé:\n"
                f"{chi2}\n"
                f"fitted_params: {fitted}\n"
                f"chi2_params: {chi2p}\n"
            )
            self.set_status("fit_shape terminé.")
            try:
                if hasattr(chi2, "plot_chi2"):
                    chi2.plot_chi2()
            except Exception as ex:
                logger.info("plot_chi2 post fit_shape: %s", ex)

        def on_err(err: str):
            self.set_status(f"fit_shape échoué: {err}")
            QMessageBox.critical(self, "fit_shape", err)

        self._worker_refs.append(
            run_in_thread(work, on_finished=done, on_error=on_err, parent=self)
        )
