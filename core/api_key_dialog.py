# -*- coding: utf-8 -*-
"""Clé API Astrometry.net — logique fichier + shim Tk (compat GUI actuelle).

Le stockage pur est dans ``core.api_key_store``. Les dialogues Tk restent ici
pour ne pas casser ``gui.home_tab`` et les appels existants. L’UI Qt vit dans
``gui_qt.api_key_dialog``.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog

from core.api_key_store import API_KEY_PATH, load_api_key, store_api_key

__all__ = [
    "API_KEY_PATH",
    "APIKeyDialog",
    "ask_api_key",
    "get_astrometry_api_key",
    "load_api_key",
    "store_api_key",
]


def ask_api_key():
    """Ouvre une boîte de dialogue Tk pour saisir la clé API Astrometry.net."""
    root = tk.Tk()
    root.withdraw()
    api_key = simpledialog.askstring(
        "Clé API Astrometry.net",
        "Veuillez entrer votre clé API Astrometry.net :",
    )
    root.destroy()
    return api_key


def get_astrometry_api_key():
    """Récupère la clé API : fichier local sinon demande à l'utilisateur (Tk)."""
    api_key = load_api_key()
    if api_key:
        return api_key

    api_key = ask_api_key()

    if api_key:
        try:
            store_api_key(api_key)
            messagebox.showinfo(
                "Clé API enregistrée",
                f"La clé a été sauvegardée dans :\n{API_KEY_PATH}",
            )
        except OSError as e:
            messagebox.showerror("Erreur", f"Impossible d'enregistrer la clé : {e}")
    else:
        messagebox.showwarning("Clé manquante", "Aucune clé API saisie.")

    return api_key


class APIKeyDialog(simpledialog.Dialog):
    """
    Boîte de dialogue modale Tk pour saisir/modifier la clé API Astrometry.net.

    Utilisation typique depuis la GUI Tk :
        dialog = APIKeyDialog(parent)
        if dialog.api_key:
            # nouvelle clé disponible
    """

    def __init__(self, parent, title="Clé API Astrometry.net"):
        self.api_key = None
        super().__init__(parent, title)

    def body(self, master):
        tk.Label(master, text="Entrez votre clé API Astrometry.net :").grid(
            row=0, column=0, padx=10, pady=(10, 5), sticky="w"
        )

        self.entry = tk.Entry(master, show="*", width=40)
        self.entry.grid(row=1, column=0, padx=10, pady=(0, 10))

        existing = load_api_key()
        if existing:
            self.entry.insert(0, existing)

        return self.entry

    def apply(self):
        key = self.entry.get().strip()
        self.api_key = key

        if not key:
            messagebox.showwarning("Clé API", "Aucune clé API saisie.")
            return

        try:
            store_api_key(key)
        except OSError as e:
            messagebox.showerror(
                "Clé API",
                f"Impossible d'enregistrer la clé API : {e}",
            )
