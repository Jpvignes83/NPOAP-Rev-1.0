# -*- coding: utf-8 -*-
"""Chargement ENABLED_TABS (miroir de gui.main_window, sans Tk)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

# None = pas encore chargé ; dict (éventuellement vide) = déjà lu
_ENABLED_TABS_CACHE: dict | None = None
_ENABLED_TABS_FROM_FILE: bool = False


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def load_enabled_tabs() -> dict:
    """Charge les onglets actifs depuis la racine du projet.

    Ordre :
      1. ``tabs_enabled.json`` (écrit par le build autonome — prioritaire)
      2. ``config/tabs_config.py`` lu par chemin fichier

    Important : ne pas faire ``from config.tabs_config import ...`` car la racine
    expose déjà ``config.py`` (module) qui masque le dossier ``config/``.
    """
    global _ENABLED_TABS_CACHE, _ENABLED_TABS_FROM_FILE
    if _ENABLED_TABS_CACHE is not None:
        return _ENABLED_TABS_CACHE

    root = project_root()
    enabled: dict = {}

    json_path = root / "tabs_enabled.json"
    if json_path.is_file():
        try:
            import json

            data = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                enabled = {str(k): bool(v) for k, v in data.items()}
        except Exception:
            enabled = {}

    if not enabled:
        path = root / "config" / "tabs_config.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location("npoap_tabs_config_qt", path)
            if spec is not None and spec.loader is not None:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                raw = getattr(mod, "ENABLED_TABS", None)
                if isinstance(raw, dict):
                    enabled = dict(raw)

    _ENABLED_TABS_FROM_FILE = bool(enabled)
    _ENABLED_TABS_CACHE = enabled
    if enabled:
        on = [k for k, v in enabled.items() if v]
        print(f"[NPOAP-Qt] Onglets actifs ({len(on)}): {', '.join(on)}", flush=True)
    return _ENABLED_TABS_CACHE


def tab_enabled(key: str, default: bool = True) -> bool:
    """Lit tabs_enabled.json / config/tabs_config.py (build autonome)."""
    try:
        tabs = load_enabled_tabs()
        if _ENABLED_TABS_FROM_FILE:
            return bool(tabs.get(key, False))
        return bool(tabs.get(key, default))
    except Exception:
        return default


# Ordre / libellés alignés sur gui.main_window (phase ≥6a = … + Nuit + Occultations + NINA)
TAB_PLACEHOLDERS: list[tuple[str, str]] = [
    ("ephemerides", "Observation de la Nuit"),
    ("nina_control", "Contrôle NINA"),
    ("data_reduction", "Réduction de Données"),
    ("photometry_exoplanets", "Photométrie Exoplanètes"),
    ("beer", "Analyse LC"),
    ("asteroid_photometry", "Photométrie Astéroïdes"),
    ("occultations", "Occultation"),
    ("transient_photometry", "Photométrie Transitoires"),
    ("binary_stars", "Étoiles Binaires"),
    ("easy_lucky_imaging", "Easy Lucky Imaging"),
    ("variable_stars", "Étoiles Variables"),
    ("cluster_analysis", "Analyse d'amas"),
    ("spectroscopy", "Spectroscopie"),
    ("catalogues", "Catalogues"),
]
