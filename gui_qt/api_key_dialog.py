# -*- coding: utf-8 -*-
"""Dialogue Qt pour la clé API Astrometry.net (stockage via core.api_key_store)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from core.api_key_store import (
    API_KEY_PATH,
    load_api_key,
    store_api_key,
)


class APIKeyDialog(QDialog):
    """Équivalent Qt de ``core.api_key_dialog.APIKeyDialog`` (Tk)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        title: str = "Clé API Astrometry.net",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.api_key: str | None = None

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.entry = QLineEdit()
        self.entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.entry.setMinimumWidth(320)
        existing = load_api_key()
        if existing:
            self.entry.setText(existing)
        form.addRow("Clé API Astrometry.net :", self.entry)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self) -> None:
        key = self.entry.text().strip()
        self.api_key = key or None
        if not key:
            QMessageBox.warning(self, "Clé API", "Aucune clé API saisie.")
            return
        try:
            store_api_key(key)
        except OSError as exc:
            QMessageBox.critical(
                self,
                "Clé API",
                f"Impossible d'enregistrer la clé API : {exc}",
            )
            return
        self.accept()


def ask_api_key(parent: QWidget | None = None) -> str | None:
    """Demande la clé via QInputDialog / dialogue dédié."""
    dialog = APIKeyDialog(parent)
    if dialog.exec():
        return dialog.api_key
    return None


def get_astrometry_api_key(parent: QWidget | None = None) -> str | None:
    """Fichier local sinon dialogue Qt."""
    existing = load_api_key()
    if existing:
        return existing

    api_key = ask_api_key(parent)
    if api_key:
        try:
            store_api_key(api_key)
            QMessageBox.information(
                parent,
                "Clé API enregistrée",
                f"La clé a été sauvegardée dans :\n{API_KEY_PATH}",
            )
        except OSError as exc:
            QMessageBox.critical(
                parent,
                "Erreur",
                f"Impossible d'enregistrer la clé : {exc}",
            )
    else:
        QMessageBox.warning(parent, "Clé manquante", "Aucune clé API saisie.")
    return api_key
