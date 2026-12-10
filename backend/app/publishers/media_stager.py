"""Public HTTPS media staging for Instagram Reels Graph API ingestion."""

from __future__ import annotations

import logging
import re
import secrets
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from ..config import NO_WINDOW_FLAGS, Settings

logger = logging.getLogger(__name__)


@dataclass
class StagedMedia:
    public_url: str
    cleanup_token: str | None = None
    s3_key: str | None = None


class PublicMediaRegistry:
    """Short-lived signed token store for exposing a single rendered MP4 via /api/public/media/{token}.mp4."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tokens: dict[str, tuple[Path, float]] = {}

    def register(self, file_path: Path, ttl_sec: int = 900) -> str:
        token = secrets.token_urlsafe(24)
        with self._lock:
            self._prune()
            self._tokens[token] = (file_path.resolve(), time.monotonic() + ttl_sec)
        return token

    def resolve(self, token: str) -> Path | None:
        with self._lock:
            self._prune()
            entry = self._tokens.get(token)
            if not entry:
                return None
            path, exp = entry
            if time.monotonic() > exp or not path.exists():
                self._tokens.pop(token, None)
                return None
            return path

    def revoke(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            self._tokens.pop(token, None)

    def _prune(self) -> None:
        now = time.monotonic()
        expired = [k for k, (_, exp) in self._tokens.items() if now > exp]
        for k in expired:
            self._tokens.pop(k, None)


class CloudflareTunnelHelper:
    """Manages an optional on-demand Cloudflare Quick Tunnel (cloudflared) to expose localhost HTTPS."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._public_url: str | None = None

    def _find_exe(self) -> str | None:
        exe = shutil.which("cloudflared")
        if exe:
            return exe
        for candidate in (
            Path(r"C:\Program Files (x86)\cloudflared\cloudflared.exe"),
            Path(r"C:\Program Files\cloudflared\cloudflared.exe"),
        ):
            if candidate.exists():
                return str(candidate)
        return None

    def is_available(self) -> bool:
        return self._find_exe() is not None

    def ensure_running(self, local_port: int = 8000, timeout_sec: float = 20.0) -> str:
        with self._lock:
            if self._proc and self._proc.poll() is None and self._public_url:
                return self._public_url
            self.stop()
            exe = self._find_exe()
            if not exe:
                raise RuntimeError(
                    "cloudflared is not installed. Install it via `winget install Cloudflare.cloudflared`, "
                    "or switch Instagram Staging Provider to S3/R2 or Custom Public URL in Settings."
                )
            self._proc = subprocess.Popen(
                [exe, "tunnel", "--url", f"http://127.0.0.1:{local_port}", "--no-autoupdate"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                creationflags=NO_WINDOW_FLAGS,
            )
            url_pat = re.compile(r"(https://[a-zA-Z0-9-]+\.trycloudflare\.com)")
            deadline = time.monotonic() + timeout_sec
            assert self._proc.stdout is not None
            while time.monotonic() < deadline:
                line = self._proc.stdout.readline()
                if not line:
                    if self._proc.poll() is not None:
                        break
                    time.sleep(0.1)
                    continue
                m = url_pat.search(line)
                if m:
                    self._public_url = m.group(1)
                    logger.info("Cloudflare Quick Tunnel active: %s", self._public_url)
                    return self._public_url
            self.stop()
            raise RuntimeError("Timed out waiting for Cloudflare Quick Tunnel HTTPS URL.")

    def stop(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
                self._proc = None
            self._public_url = None


class MediaStager:
    """Pluggable media staging service supplying temporary HTTPS URLs for Instagram Graph API."""

    def __init__(self) -> None:
        self.registry = PublicMediaRegistry()
        self.tunnel = CloudflareTunnelHelper()

    def stage_for_instagram(self, file_path: Path, settings: Settings) -> StagedMedia:
        return self.stage_file_for_instagram(
            file_path, settings, ext="mp4", content_type="video/mp4"
        )

    def stage_file_for_instagram(
        self,
        file_path: Path,
        settings: Settings,
        *,
        ext: str = "mp4",
        content_type: str = "video/mp4",
    ) -> StagedMedia:
        provider = settings.instagram_staging_provider
        clean_ext = ext.lstrip(".")

        if provider == "s3":
            return self._stage_s3(file_path, settings, content_type=content_type)

        if provider == "custom_url":
            base = settings.public_media_base_url.strip().rstrip("/")
            if not base.startswith("https://"):
                raise RuntimeError(
                    "Custom Public Media Base URL must start with https:// (e.g., https://clips.yourdomain.com)."
                )
            token = self.registry.register(file_path)
            return StagedMedia(
                public_url=f"{base}/api/public/media/{token}.{clean_ext}",
                cleanup_token=token,
            )

        # Default: cloudflare_tunnel
        tunnel_base = self.tunnel.ensure_running(local_port=settings.clipforge_port)
        token = self.registry.register(file_path)
        return StagedMedia(
            public_url=f"{tunnel_base}/api/public/media/{token}.{clean_ext}",
            cleanup_token=token,
        )

    def _stage_s3(
        self,
        file_path: Path,
        settings: Settings,
        *,
        content_type: str = "video/mp4",
    ) -> StagedMedia:
        import boto3  # type: ignore

        if not settings.s3_bucket or not settings.s3_access_key_id or not settings.s3_secret_access_key:
            raise RuntimeError("S3 / Cloudflare R2 credentials are incomplete in Settings.")

        key = f"clipforge-staging/{secrets.token_hex(12)}_{file_path.name}"
        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
        )
        client.upload_file(
            str(file_path),
            settings.s3_bucket,
            key,
            ExtraArgs={"ContentType": content_type},
        )
        if settings.s3_public_base_url.strip():
            public_url = f"{settings.s3_public_base_url.strip().rstrip('/')}/{key}"
        else:
            public_url = client.generate_presigned_url(
                "get_object",
                Params={"Bucket": settings.s3_bucket, "Key": key},
                ExpiresIn=900,
            )
        return StagedMedia(public_url=public_url, s3_key=key)

    def cleanup(self, staged: StagedMedia, settings: Settings) -> None:
        if staged.cleanup_token:
            self.registry.revoke(staged.cleanup_token)
        if staged.s3_key and settings.s3_bucket:
            try:
                import boto3  # type: ignore

                client = boto3.client(
                    "s3",
                    endpoint_url=settings.s3_endpoint_url or None,
                    aws_access_key_id=settings.s3_access_key_id,
                    aws_secret_access_key=settings.s3_secret_access_key,
                )
                client.delete_object(Bucket=settings.s3_bucket, Key=staged.s3_key)
            except Exception as exc:
                logger.warning("Failed to delete S3 staging object %s: %s", staged.s3_key, exc)

    def shutdown(self) -> None:
        self.tunnel.stop()
