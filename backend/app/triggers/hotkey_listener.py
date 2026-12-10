"""Global Windows hotkey listener for zero-alt-tab in-game clipping."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

logger = logging.getLogger(__name__)


class HotkeyService:
    """Runs a lightweight pynput GlobalHotKeys daemon thread (Vanguard-safe OS hook)."""

    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
        self._lock = threading.RLock()
        self._listener = None
        self._combo = "<ctrl>+<alt>+<f9>"
        self._enabled = False
        self._last_fired = 0.0
        self._last_error: str | None = None

    def start(self, combo: str = "<ctrl>+<alt>+<f9>") -> dict[str, object]:
        with self._lock:
            self.stop()
            self._combo = combo
            self._last_error = None
            try:
                from pynput import keyboard  # type: ignore

                def _fire() -> None:
                    now = time.monotonic()
                    if now - self._last_fired < 3.0:
                        return
                    self._last_fired = now
                    logger.info("Global hotkey triggered: %s", self._combo)
                    self._on_trigger()

                self._listener = keyboard.GlobalHotKeys({combo: _fire})
                self._listener.daemon = True
                self._listener.start()
                self._enabled = True
            except Exception as exc:
                self._enabled = False
                self._last_error = str(exc)
                logger.warning("Failed to register global hotkey '%s': %s", combo, exc)
            return self.get_status()

    def stop(self) -> dict[str, object]:
        with self._lock:
            self._enabled = False
            if self._listener is not None:
                try:
                    self._listener.stop()
                except Exception:
                    pass
                self._listener = None
            return self.get_status()

    def get_status(self) -> dict[str, object]:
        return {
            "enabled": self._enabled,
            "combo": self._combo,
            "last_error": self._last_error,
        }
