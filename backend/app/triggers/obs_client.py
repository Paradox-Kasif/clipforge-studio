"""OBS Studio WebSocket v5 controller for Replay Buffer capture & live frame snapshots."""

from __future__ import annotations

import base64
import logging
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..config import FRAMES_DIR, RAW_CLIPS_DIR
from ..pipeline.renderer import probe_media

logger = logging.getLogger(__name__)


def wait_for_file_ready(path: Path, timeout_sec: float = 15.0) -> bool:
    """Wait until OBS has finished flushing the replay buffer file to disk."""
    deadline = time.monotonic() + timeout_sec
    last_size = -1
    stable_ticks = 0
    while time.monotonic() < deadline:
        if path.exists():
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            if size > 0 and size == last_size:
                stable_ticks += 1
                if stable_ticks >= 2:
                    try:
                        info = probe_media(path)
                        if info.duration_sec > 0.2:
                            return True
                    except Exception:
                        pass
            else:
                stable_ticks = 0
                last_size = size
        time.sleep(0.35)
    return path.exists() and path.stat().st_size > 0


class OBSController:
    """Thread-safe OBS Studio WebSocket v5 wrapper using obsws-python."""

    def __init__(self, on_replay_saved: Callable[[Path], None] | None = None) -> None:
        self._lock = threading.RLock()
        self._req_client: Any = None
        self._evt_client: Any = None
        self._connected = False
        self._host = "127.0.0.1"
        self._port = 4455
        self._password = ""
        self._last_error: str | None = None
        self._on_replay_saved = on_replay_saved
        self._pending_replay_event = threading.Event()
        self._last_saved_path: Path | None = None
        self._replay_buffer_duration_sec: int | None = None
        self._output_mode: str = ""

    def set_replay_callback(self, cb: Callable[[Path], None]) -> None:
        self._on_replay_saved = cb

    def connect(self, host: str, port: int, password: str = "") -> dict[str, Any]:
        """Connect to OBS Studio's built-in WebSocket v5 server."""
        with self._lock:
            self.disconnect()
            self._host = host
            self._port = port
            self._password = password
            self._last_error = None
            try:
                import obsws_python as obs  # type: ignore

                self._req_client = obs.ReqClient(
                    host=host,
                    port=port,
                    password=password,
                    timeout=5,
                )
                self._evt_client = obs.EventClient(
                    host=host,
                    port=port,
                    password=password,
                    timeout=5,
                )
                self._evt_client.callback.register(self._handle_replay_buffer_saved)
                self._connected = True
                self._replay_buffer_duration_sec = self._read_replay_buffer_duration_locked()
                logger.info("Connected to OBS WebSocket at %s:%s", host, port)
                return self.get_status()
            except Exception as exc:
                self._connected = False
                self._last_error = str(exc)
                self._req_client = None
                self._evt_client = None
                logger.warning("OBS connection failed: %s", exc)
                return self.get_status()

    def disconnect(self) -> None:
        with self._lock:
            self._connected = False
            for client in (self._evt_client, self._req_client):
                if client is not None:
                    try:
                        client.disconnect()
                    except Exception:
                        pass
            self._evt_client = None
            self._req_client = None
            self._replay_buffer_duration_sec = None
            self._output_mode = ""

    def _read_replay_buffer_duration_locked(self) -> int | None:
        """Best-effort read of OBS Replay Buffer Max Time (RecRBTime) via OBS WebSocket v5."""
        if not self._connected or self._req_client is None:
            return None
        mode = ""
        try:
            mode_resp = self._req_client.get_profile_parameter("Output", "Mode")
            mode = str(
                getattr(mode_resp, "parameter_value", None)
                or getattr(mode_resp, "default_parameter_value", "")
                or ""
            ).strip()
            self._output_mode = mode
        except Exception:
            mode = ""

        categories = (
            ("AdvOut", "SimpleOutput")
            if mode.lower() == "advanced"
            else ("SimpleOutput", "AdvOut")
        )
        for cat in categories:
            try:
                resp = self._req_client.get_profile_parameter(cat, "RecRBTime")
                raw = (
                    getattr(resp, "parameter_value", None)
                    or getattr(resp, "default_parameter_value", None)
                )
                if raw is not None and str(raw).strip():
                    val = int(round(float(str(raw).strip())))
                    if 5 <= val <= 3600:
                        return val
            except Exception:
                continue
        return None

    def set_replay_buffer_duration(
        self,
        seconds: int,
        *,
        restart_if_active: bool = True,
    ) -> dict[str, Any]:
        """Update OBS Replay Buffer duration (RecRBTime) and optionally restart buffer to apply live."""
        sec = max(10, min(600, int(seconds)))
        with self._lock:
            if not self._connected or self._req_client is None:
                return {
                    "applied_to_obs": False,
                    "restarted_buffer": False,
                    "duration_sec": sec,
                    "message": (
                        f"Saved {sec}s target in ClipForge. Connect OBS to apply automatically, "
                        "or set Maximum Replay Time in OBS Settings -> Output -> Replay Buffer."
                    ),
                }

            was_active = False
            try:
                rb = self._req_client.get_replay_buffer_status()
                was_active = bool(getattr(rb, "output_active", False))
            except Exception:
                was_active = False

            updated_any = False
            for cat in ("SimpleOutput", "AdvOut"):
                try:
                    self._req_client.set_profile_parameter(cat, "RecRBTime", str(sec))
                    updated_any = True
                except Exception:
                    continue

            restarted = False
            if updated_any and was_active and restart_if_active:
                try:
                    self._req_client.stop_replay_buffer()
                    deadline = time.monotonic() + 3.0
                    while time.monotonic() < deadline:
                        time.sleep(0.25)
                        st = self._req_client.get_replay_buffer_status()
                        if not getattr(st, "output_active", False):
                            break
                    self._req_client.start_replay_buffer()
                    time.sleep(0.3)
                    restarted = True
                except Exception as exc:
                    logger.warning("Could not restart OBS Replay Buffer after duration update: %s", exc)

            if updated_any:
                self._replay_buffer_duration_sec = self._read_replay_buffer_duration_locked() or sec
                msg = (
                    f"Updated OBS Replay Buffer to {sec}s and restarted buffer live."
                    if restarted
                    else f"Updated OBS Replay Buffer profile to {sec}s (takes effect next time Replay Buffer starts)."
                )
            else:
                msg = (
                    f"Saved {sec}s in ClipForge, but OBS did not accept profile change. "
                    "Verify OBS Settings -> Output -> Replay Buffer."
                )

            return {
                "applied_to_obs": updated_any,
                "restarted_buffer": restarted,
                "duration_sec": self._replay_buffer_duration_sec or sec,
                "message": msg,
            }

    def _handle_replay_buffer_saved(self, data: Any) -> None:
        """OBS EventClient callback triggered when ReplayBufferSaved fires."""
        saved_path_str = getattr(data, "saved_replay_path", None)
        if not saved_path_str:
            return
        saved_path = Path(saved_path_str)
        logger.info("OBS ReplayBufferSaved event received: %s", saved_path)
        self._last_saved_path = saved_path
        self._pending_replay_event.set()
        if self._on_replay_saved:
            threading.Thread(
                target=self._dispatch_saved_replay,
                args=(saved_path,),
                daemon=True,
            ).start()

    def _dispatch_saved_replay(self, saved_path: Path) -> None:
        if wait_for_file_ready(saved_path):
            if self._on_replay_saved:
                self._on_replay_saved(saved_path)

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            status: dict[str, Any] = {
                "connected": self._connected,
                "host": self._host,
                "port": self._port,
                "replay_buffer_active": False,
                "replay_buffer_duration_sec": self._replay_buffer_duration_sec,
                "output_mode": self._output_mode,
                "streaming": False,
                "recording": False,
                "current_scene": "",
                "record_directory": "",
                "obs_version": "",
                "last_error": self._last_error,
            }
            if not self._connected or self._req_client is None:
                return status
            try:
                ver = self._req_client.get_version()
                status["obs_version"] = getattr(ver, "obs_version", "")
                scene = self._req_client.get_current_program_scene()
                status["current_scene"] = getattr(scene, "current_program_scene_name", "")
                try:
                    rb = self._req_client.get_replay_buffer_status()
                    status["replay_buffer_active"] = bool(getattr(rb, "output_active", False))
                except Exception:
                    status["replay_buffer_active"] = False
                try:
                    st = self._req_client.get_stream_status()
                    status["streaming"] = bool(getattr(st, "output_active", False))
                except Exception:
                    pass
                try:
                    rec = self._req_client.get_record_status()
                    status["recording"] = bool(getattr(rec, "output_active", False))
                except Exception:
                    pass
                try:
                    rdir = self._req_client.get_record_directory()
                    status["record_directory"] = getattr(rdir, "record_directory", "")
                except Exception:
                    pass
            except Exception as exc:
                self._connected = False
                self._last_error = str(exc)
                status["connected"] = False
                status["last_error"] = str(exc)
            return status

    def start_replay_buffer(self) -> dict[str, Any]:
        with self._lock:
            if not self._connected or self._req_client is None:
                raise RuntimeError("OBS Studio is not connected")
            self._req_client.start_replay_buffer()
            time.sleep(0.3)
            return self.get_status()

    def stop_replay_buffer(self) -> dict[str, Any]:
        with self._lock:
            if not self._connected or self._req_client is None:
                raise RuntimeError("OBS Studio is not connected")
            self._req_client.stop_replay_buffer()
            time.sleep(0.3)
            return self.get_status()

    def save_replay_buffer_raw(
        self,
        *,
        fallback_replay_dir: str = "",
        timeout_sec: float = 15.0,
    ) -> Path:
        """
        Trigger OBS SaveReplayBuffer and wait for OBS's own replay file to finish flushing.
        Does NOT copy into ClipForge's auto-clip folder or enqueue any automated processing.
        """
        with self._lock:
            if not self._connected or self._req_client is None:
                raise RuntimeError("OBS Studio is not connected")
            rb_status = self._req_client.get_replay_buffer_status()
            if not getattr(rb_status, "output_active", False):
                raise RuntimeError(
                    "OBS Replay Buffer is not active. Start Replay Buffer in OBS or from Live Control first."
                )
            self._pending_replay_event.clear()
            self._last_saved_path = None
            before_ts = time.time()
            self._req_client.save_replay_buffer()

        # Wait for OBS event first; fallback to GetLastReplayBufferReplay or directory scan
        self._pending_replay_event.wait(timeout=min(8.0, timeout_sec))
        saved_path = self._last_saved_path

        if saved_path is None:
            with self._lock:
                if self._req_client is not None:
                    try:
                        resp = self._req_client.get_last_replay_buffer_replay()
                        p_str = getattr(resp, "saved_replay_path", "")
                        if p_str:
                            saved_path = Path(p_str)
                    except Exception:
                        pass

        if saved_path is None and fallback_replay_dir:
            folder = Path(fallback_replay_dir)
            if folder.exists():
                candidates = [
                    p
                    for p in folder.iterdir()
                    if p.is_file()
                    and p.suffix.lower() in {".mp4", ".mkv", ".mov", ".flv"}
                    and p.stat().st_mtime >= before_ts - 2.0
                ]
                if candidates:
                    saved_path = max(candidates, key=lambda p: p.stat().st_mtime)

        if saved_path is None:
            raise RuntimeError("Timed out waiting for OBS Replay Buffer file path")

        if not wait_for_file_ready(saved_path, timeout_sec=timeout_sec):
            raise RuntimeError(f"OBS replay file did not finish writing: {saved_path}")

        return saved_path

    def save_replay_and_wait(
        self,
        *,
        fallback_replay_dir: str = "",
        timeout_sec: float = 15.0,
    ) -> Path:
        """
        Trigger OBS SaveReplayBuffer, wait for flush, and copy into ClipForge's managed data/raw folder.
        """
        saved_path = self.save_replay_buffer_raw(
            fallback_replay_dir=fallback_replay_dir,
            timeout_sec=timeout_sec,
        )
        # Copy into ClipForge's raw clips folder so OBS cleanup never deletes queued clips
        RAW_CLIPS_DIR.mkdir(parents=True, exist_ok=True)
        dest_name = f"obs_{int(time.time())}_{saved_path.name}"
        dest_path = RAW_CLIPS_DIR / dest_name
        shutil.copy2(saved_path, dest_path)
        return dest_path

    def capture_live_frame(self) -> Path:
        """Capture a 1920x1080 JPEG screenshot of the active OBS Program Scene for the Crop Designer."""
        with self._lock:
            if not self._connected or self._req_client is None:
                raise RuntimeError("OBS Studio is not connected")
            scene = self._req_client.get_current_program_scene()
            scene_name = getattr(scene, "current_program_scene_name", "")
            if not scene_name:
                raise RuntimeError("Could not determine active OBS scene")
            resp = self._req_client.get_source_screenshot(
                name=scene_name,
                img_format="jpg",
                width=1920,
                height=1080,
                quality=90,
            )
            data_url: str = getattr(resp, "image_data", "")
            if "," in data_url:
                data_url = data_url.split(",", 1)[1]
            img_bytes = base64.b64decode(data_url)
            FRAMES_DIR.mkdir(parents=True, exist_ok=True)
            out_path = FRAMES_DIR / "obs_live_frame.jpg"
            out_path.write_bytes(img_bytes)
            return out_path
