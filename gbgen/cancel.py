"""Arrêt d'un run demandé depuis l'interface (bouton « Arrêter »)."""
from __future__ import annotations

import contextvars
import threading
import time


class Cancelled(BaseException):
    """Arrêt demandé : BaseException pour traverser les « except Exception » du pipeline sans être avalée."""


FLAG: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar("cancel_flag", default=None)


def check() -> None:
    ev = FLAG.get()
    if ev is not None and ev.is_set():
        raise Cancelled()


def sleep(seconds: float) -> None:
    """Attente des nouvelles tentatives, interrompue tout de suite par un arrêt."""
    ev = FLAG.get()
    if ev is None:
        time.sleep(seconds)
        return
    if ev.wait(seconds):
        raise Cancelled()
