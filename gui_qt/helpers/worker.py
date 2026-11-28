# -*- coding: utf-8 -*-
"""Worker QThread + signaux (remplace Thread + widget.after sous Tk)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal, Slot


class Worker(QObject):
    """Exécute ``fn(*args, **kwargs)`` hors thread UI."""

    finished = Signal(object)
    error = Signal(str)
    progress = Signal(str)

    def __init__(
        self,
        fn: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    @Slot()
    def run(self) -> None:
        kwargs = dict(self._kwargs)
        # Permet à l'appelant de passer progress=None : on branche le signal Qt.
        if "progress" in kwargs and kwargs["progress"] is None:
            kwargs["progress"] = lambda msg: self.progress.emit(str(msg))
        try:
            result = self._fn(*self._args, **kwargs)
        except Exception as exc:
            self.error.emit(str(exc))
            return
        self.finished.emit(result)


def run_in_thread(
    fn: Callable[..., Any],
    *args: Any,
    on_finished: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
    on_progress: Callable[[str], None] | None = None,
    parent: QObject | None = None,
    **kwargs: Any,
) -> tuple[QThread, Worker]:
    """Démarre ``fn`` dans un ``QThread`` et connecte les callbacks UI.

    Le couple (thread, worker) est renvoyé pour que l'appelant garde une
    référence tant que le travail n'est pas fini.
    """
    thread = QThread(parent)
    worker = Worker(fn, *args, **kwargs)
    worker.moveToThread(thread)

    thread.started.connect(worker.run)
    if on_finished is not None:
        worker.finished.connect(on_finished)
    if on_error is not None:
        worker.error.connect(on_error)
    if on_progress is not None:
        worker.progress.connect(on_progress)

    worker.finished.connect(thread.quit)
    worker.error.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    worker.error.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    return thread, worker
