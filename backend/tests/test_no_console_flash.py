"""Regression tests ensuring ClipForge never flashes Windows console windows on polls or renders."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.config import LOW_PRIORITY_NO_WINDOW_FLAGS, NO_WINDOW_FLAGS
from app.pipeline import renderer


def test_detect_available_encoder_cached_and_no_window() -> None:
    renderer.detect_available_encoder.cache_clear()
    fake_res = MagicMock(stdout=" V..... h264_nvenc NVIDIA NVENC H.264 encoder\n")

    with patch.object(renderer.subprocess, "run", return_value=fake_res) as mock_run:
        results = [renderer.detect_available_encoder("h264_nvenc") for _ in range(10)]

    assert results == ["h264_nvenc"] * 10
    assert mock_run.call_count == 1
    kwargs = mock_run.call_args.kwargs
    if sys.platform == "win32":
        assert kwargs.get("creationflags", 0) & subprocess.CREATE_NO_WINDOW
    renderer.detect_available_encoder.cache_clear()


def test_windows_no_window_flags_defined() -> None:
    if sys.platform == "win32":
        assert NO_WINDOW_FLAGS == subprocess.CREATE_NO_WINDOW
        assert LOW_PRIORITY_NO_WINDOW_FLAGS & subprocess.CREATE_NO_WINDOW
        assert LOW_PRIORITY_NO_WINDOW_FLAGS & subprocess.BELOW_NORMAL_PRIORITY_CLASS
    else:
        assert NO_WINDOW_FLAGS == 0


def test_all_backend_app_subprocess_calls_pass_creationflags() -> None:
    """Guarantee every subprocess.run / subprocess.Popen in backend/app sets creationflags."""
    app_dir = Path(__file__).resolve().parent.parent / "app"
    missing: list[str] = []

    for py_file in sorted(app_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "subprocess"
                and func.attr in {"run", "Popen", "check_call", "check_output", "call"}
            ):
                kw_names = {kw.arg for kw in node.keywords}
                if "creationflags" not in kw_names:
                    missing.append(f"{py_file.name}:{node.lineno} subprocess.{func.attr}()")

    assert missing == [], f"Subprocess calls missing creationflags (causes cmd window flash): {missing}"
