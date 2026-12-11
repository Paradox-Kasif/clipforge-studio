"""Global Windows hotkey listener for zero-alt-tab auto-clipping & raw OBS replay saves."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

logger = logging.getLogger(__name__)

_MODIFIER_ALIASES: dict[str, str] = {
    "ctrl": "<ctrl>",
    "control": "<ctrl>",
    "lctrl": "<ctrl>",
    "rctrl": "<ctrl>",
    "alt": "<alt>",
    "option": "<alt>",
    "lalt": "<alt>",
    "ralt": "<alt>",
    "shift": "<shift>",
    "lshift": "<shift>",
    "rshift": "<shift>",
    "cmd": "<cmd>",
    "win": "<cmd>",
    "super": "<cmd>",
    "meta": "<cmd>",
}
_MODIFIER_ORDER = ("<ctrl>", "<alt>", "<shift>", "<cmd>")

_SPECIAL_KEY_ALIASES: dict[str, str] = {
    "enter": "<enter>",
    "return": "<enter>",
    "space": "<space>",
    "spacebar": "<space>",
    "tab": "<tab>",
    "esc": "<esc>",
    "escape": "<esc>",
    "backspace": "<backspace>",
    "delete": "<delete>",
    "del": "<delete>",
    "insert": "<insert>",
    "ins": "<insert>",
    "home": "<home>",
    "end": "<end>",
    "pageup": "<page_up>",
    "page_up": "<page_up>",
    "pgup": "<page_up>",
    "pagedown": "<page_down>",
    "page_down": "<page_down>",
    "pgdn": "<page_down>",
    "pause": "<pause>",
    "printscreen": "<print_screen>",
    "print_screen": "<print_screen>",
    "prtsc": "<print_screen>",
    "up": "<up>",
    "arrowup": "<up>",
    "down": "<down>",
    "arrowdown": "<down>",
    "left": "<left>",
    "arrowleft": "<left>",
    "right": "<right>",
    "arrowright": "<right>",
    "caps_lock": "<caps_lock>",
    "capslock": "<caps_lock>",
    "num_lock": "<num_lock>",
    "numlock": "<num_lock>",
    "scroll_lock": "<scroll_lock>",
    "scrolllock": "<scroll_lock>",
}
for _fn in range(1, 25):
    _SPECIAL_KEY_ALIASES[f"f{_fn}"] = f"<f{_fn}>"


def normalize_hotkey_combo(raw: str) -> str:
    """
    Normalize a user-entered or recorded hotkey string into canonical pynput format.
    Examples:
      'Ctrl+Alt+F9' -> '<ctrl>+<alt>+<f9>'
      '<alt>+<ctrl>+R' -> '<ctrl>+<alt>+r'
      'F10' -> '<f10>'
    Raises ValueError if empty or missing a primary key.
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        raise ValueError("Hotkey combination cannot be empty.")

    tokens = [tok.strip() for tok in cleaned.split("+") if tok.strip()]
    modifiers: set[str] = set()
    primary_keys: list[str] = []

    for tok in tokens:
        inner = tok.strip("<>").strip().lower()
        if not inner:
            continue
        if inner in _MODIFIER_ALIASES:
            modifiers.add(_MODIFIER_ALIASES[inner])
        elif inner in _SPECIAL_KEY_ALIASES:
            primary_keys.append(_SPECIAL_KEY_ALIASES[inner])
        elif len(inner) == 1 and inner.isprintable():
            primary_keys.append(inner)
        else:
            raise ValueError(
                f"Unsupported hotkey token '{tok}'. Use modifiers (Ctrl/Alt/Shift) + F1-F24, letters, digits, or standard keys."
            )

    if not primary_keys:
        raise ValueError("Hotkey must include a main key (e.g., F9, F10, R), not only modifiers.")
    if len(primary_keys) > 1:
        raise ValueError("Hotkey can only include one main key alongside modifiers.")

    ordered = [m for m in _MODIFIER_ORDER if m in modifiers]
    ordered.append(primary_keys[0])
    return "+".join(ordered)


class HotkeyService:
    """Runs a lightweight pynput GlobalHotKeys daemon thread supporting dual independent bindings."""

    def __init__(
        self,
        on_trigger: Callable[[], None],
        on_raw_replay: Callable[[], None] | None = None,
    ) -> None:
        self._on_trigger = on_trigger
        self._on_raw_replay = on_raw_replay
        self._lock = threading.RLock()
        self._listener = None

        self._combo = "<ctrl>+<alt>+<f9>"
        self._enabled = False
        self._last_error: str | None = None

        self._raw_combo = "<ctrl>+<alt>+<f10>"
        self._raw_enabled = False
        self._raw_last_error: str | None = None

        self._last_fired: dict[str, float] = {}

    def start(self, combo: str = "<ctrl>+<alt>+<f9>") -> dict[str, object]:
        """Backwards-compatible single-hotkey start helper."""
        return self.configure(
            auto_clip_enabled=True,
            auto_clip_combo=combo,
            raw_replay_enabled=self._raw_enabled,
            raw_replay_combo=self._raw_combo,
        )

    def configure(
        self,
        *,
        auto_clip_enabled: bool,
        auto_clip_combo: str,
        raw_replay_enabled: bool = False,
        raw_replay_combo: str = "<ctrl>+<alt>+<f10>",
    ) -> dict[str, object]:
        with self._lock:
            self.stop()
            self._last_error = None
            self._raw_last_error = None

            norm_auto: str | None = None
            norm_raw: str | None = None

            if auto_clip_combo.strip():
                try:
                    norm_auto = normalize_hotkey_combo(auto_clip_combo)
                    self._combo = norm_auto
                except ValueError as exc:
                    self._combo = auto_clip_combo.strip()
                    if auto_clip_enabled:
                        self._last_error = str(exc)
            else:
                self._combo = "<ctrl>+<alt>+<f9>"

            if raw_replay_combo.strip():
                try:
                    norm_raw = normalize_hotkey_combo(raw_replay_combo)
                    self._raw_combo = norm_raw
                except ValueError as exc:
                    self._raw_combo = raw_replay_combo.strip()
                    if raw_replay_enabled:
                        self._raw_last_error = str(exc)
            else:
                self._raw_combo = "<ctrl>+<alt>+<f10>"

            bindings: dict[str, Callable[[], None]] = {}

            if auto_clip_enabled and norm_auto:
                def _fire_auto() -> None:
                    now = time.monotonic()
                    if now - self._last_fired.get("auto_clip", 0.0) < 3.0:
                        return
                    self._last_fired["auto_clip"] = now
                    logger.info("Global Auto-Clip hotkey triggered: %s", self._combo)
                    self._on_trigger()

                bindings[norm_auto] = _fire_auto

            if raw_replay_enabled and norm_raw and self._on_raw_replay is not None:
                if norm_raw in bindings:
                    self._raw_last_error = (
                        "Raw Replay hotkey cannot match the Auto-Clip hotkey. Assign a different key combo."
                    )
                    logger.warning("Raw Replay hotkey collision on '%s'", norm_raw)
                else:
                    def _fire_raw() -> None:
                        now = time.monotonic()
                        if now - self._last_fired.get("raw_replay", 0.0) < 3.0:
                            return
                        self._last_fired["raw_replay"] = now
                        logger.info("Global Raw Replay hotkey triggered: %s", self._raw_combo)
                        if self._on_raw_replay:
                            self._on_raw_replay()

                    bindings[norm_raw] = _fire_raw

            if not bindings:
                return self.get_status()

            try:
                from pynput import keyboard  # type: ignore

                self._listener = keyboard.GlobalHotKeys(bindings)
                self._listener.daemon = True
                self._listener.start()
                self._enabled = bool(auto_clip_enabled and norm_auto and norm_auto in bindings)
                self._raw_enabled = bool(
                    raw_replay_enabled
                    and norm_raw
                    and norm_raw in bindings
                    and self._raw_last_error is None
                )
            except Exception as exc:
                self._enabled = False
                self._raw_enabled = False
                if auto_clip_enabled:
                    self._last_error = str(exc)
                if raw_replay_enabled:
                    self._raw_last_error = str(exc)
                logger.warning("Failed to register global hotkeys %s: %s", list(bindings.keys()), exc)

            return self.get_status()

    def stop(self) -> dict[str, object]:
        with self._lock:
            self._enabled = False
            self._raw_enabled = False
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
            "raw_replay_enabled": self._raw_enabled,
            "raw_replay_combo": self._raw_combo,
            "raw_replay_last_error": self._raw_last_error,
        }
