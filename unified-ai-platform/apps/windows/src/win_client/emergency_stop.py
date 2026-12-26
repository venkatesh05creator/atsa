"""Thread-safe emergency stop controller (SEC_002, SEC_003, SEC_004)."""

from __future__ import annotations

import threading
from typing import Any, Callable


class EmergencyStopController:
    """Coordinates immediate task interruption and input release."""

    def __init__(self) -> None:
        self._stopped = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[], Any]] = []
        self._reason: str | None = None

    @property
    def is_stopped(self) -> bool:
        return self._stopped.is_set()

    @property
    def reason(self) -> str | None:
        return self._reason

    def register_callback(self, fn: Callable[[], Any]) -> None:
        with self._lock:
            self._callbacks.append(fn)

    def trigger(self, reason: str = "Emergency stop activated") -> None:
        with self._lock:
            self._reason = reason
            self._stopped.set()
            callbacks = list(self._callbacks)
        for cb in callbacks:
            try:
                cb()
            except Exception:
                # Never let a cleanup hook prevent emergency stop completion
                pass

    def reset(self) -> None:
        with self._lock:
            self._reason = None
            self._stopped.clear()

    def ensure_active(self) -> None:
        if self._stopped.is_set():
            raise InterruptedError(self._reason or "Emergency stop is active.")
