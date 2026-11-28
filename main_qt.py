# -*- coding: utf-8 -*-
"""Point d'entrée Qt (phase 7 — défaut produit) — process séparé, pas de cohabitation Tk.

HOPS reste une UI Tk lancée hors process (``gui_qt.hops_panel``) : ne pas retirer
``tkinter`` d'astroenv.
"""

# Avant tout import chargeant CuPy : certaines entrées site-packages ont metadata=None,
# ce qui fait planter cupy._detect_duplicate_installation (AttributeError sur .get).
import importlib.metadata as _importlib_metadata

_orig_distributions = _importlib_metadata.distributions


def _distributions_skip_null_metadata():
    for dist in _orig_distributions():
        if getattr(dist, "metadata", None) is not None:
            yield dist


_importlib_metadata.distributions = _distributions_skip_null_metadata  # type: ignore[assignment]


def main() -> int:
    import os
    import sys
    from pathlib import Path

    _npoap_dir = Path(__file__).resolve().parent
    if str(_npoap_dir) not in sys.path:
        sys.path.insert(0, str(_npoap_dir))

    print(f"Interpréteur Python : {sys.executable}", flush=True)
    _conda_env = os.environ.get("CONDA_DEFAULT_ENV", "").strip()
    if _conda_env:
        print(f"Environnement conda : {_conda_env}", flush=True)
    print(f"Répertoire NPOAP : {_npoap_dir}", flush=True)
    print("Lancement de NPOAP (Qt phase 7 — UI NPOAP sans Tk)...", flush=True)
    print(flush=True)

    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        print(
            "ERREUR: PySide6 introuvable. Installez-le dans astroenv :\n"
            '  python -m pip install "PySide6>=6.6" "pyqtgraph>=0.13"',
            flush=True,
        )
        print(f"Détail : {exc}", flush=True)
        return 1

    try:
        import pyqtgraph  # noqa: F401
    except ImportError as exc:
        print(
            "ERREUR: pyqtgraph introuvable. Installez-le dans astroenv :\n"
            '  python -m pip install "pyqtgraph>=0.13"',
            flush=True,
        )
        print(f"Détail : {exc}", flush=True)
        return 1

    from gui_qt.main_window import MainWindow
    from gui_qt.theme import apply_theme

    app = QApplication(sys.argv)
    app.setApplicationName("NPOAP")
    app.setOrganizationName("NPOAP")
    apply_theme(app)

    window = MainWindow()
    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
