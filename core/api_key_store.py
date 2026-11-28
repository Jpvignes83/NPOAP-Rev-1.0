# -*- coding: utf-8 -*-
"""Stockage toolkit-agnostic de la clé API Astrometry.net."""

from __future__ import annotations

from pathlib import Path

API_KEY_PATH = Path.home() / ".astrometry_api_key"


def load_api_key() -> str | None:
    """Lit la clé depuis ``API_KEY_PATH``, ou ``None`` si absente / vide."""
    if not API_KEY_PATH.exists():
        return None
    try:
        key = API_KEY_PATH.read_text(encoding="utf-8").strip()
    except OSError as exc:
        print(f"Erreur lecture clé API locale : {exc}")
        return None
    return key or None


def store_api_key(key: str) -> None:
    """Écrit la clé (strip) dans ``API_KEY_PATH``. Lève ``OSError`` si échec."""
    API_KEY_PATH.write_text(key.strip(), encoding="utf-8")
