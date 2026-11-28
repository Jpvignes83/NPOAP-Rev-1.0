# -*- coding: utf-8 -*-
"""Phase 7 — retrait UI Tk NPOAP (défaut Qt) ; HOPS conserve tkinter.

Document de suivi (pas d'UI).
"""

from __future__ import annotations

PHASE_7_DELIVERED = (
    "LANCER_NPOAP_ASTROENV.bat → main_qt.py (défaut Qt)",
    "LANCER_NPOAP_TK_ASTROENV.bat + main.py = repli UI Tk historique (gui/* conservé)",
    "Titre / messages phase 7 ; pas de suppression de tkinter (HOPS externe)",
    "Install : PySide6>=6.6 + pyqtgraph>=0.13 dans requirements* / lite / README / ACK",
)

# Vide pour la slice « défaut Qt ». gui/* non effacé (repli + référence).
PHASE_7_DEFERRED = (
    "Suppression éventuelle de gui/* / main.py Tk après période de coexistence "
    "(hors slice : garder le repli tant que des utilisateurs / CI s'en servent)",
    "Port Qt natif de HOPS (sinon tkinter reste obligatoire dans astroenv)",
)

# Rappel produit
HOPS_REQUIRES_TKINTER = True
