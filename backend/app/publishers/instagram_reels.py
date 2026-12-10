"""Instagram Reels publisher supporting both Instagram Login (graph.instagram.com) and Facebook Login (graph.facebook.com)."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings
from .media_stager import MediaStager

logger = logging.getLogger(__name__)

FB_GRAPH_BASE = "https://graph.facebook.com/v22.0"
IG_GRAPH_BASE = "https://graph.instagram.com/v22.0"


def _select_graph_base(access_token: str) -> tuple[str, bool]:
    """Return (api_base_url, is_instagram_login_token)."""
    token = access_token.strip()
    if token.startswith("IG"):
        return IG_GRAPH_BASE, True
    return FB_GRAPH_BASE, False


def _resolve_ig_user_id(client: httpx.Client, settings: Settings) -> tuple[str, str, bool]:
    """
    Resolve (api_base, ig_user_id, is_ig_login).
    For Instagram Login tokens (IGAA...), automatically fetches user_id from /me if left blank or 'me'.
    """
    token = settings.instagram_access_token.strip()
    base, is_ig_login = _select_graph_base(token)
    user_id = settings.instagram_user_id.strip()

    if is_ig_login and (not user_id or user_id.lower() == "me"):
        resp = client.get(
            f"{base}/me",
            params={"fields": "user_id,username", "access_token": token},
        )
        data = resp.json()
        if resp.status_code != 200 or "error" in data:
            msg = data.get("error", {}).get("message", resp.text)
            raise RuntimeError(f"Could not resolve Instagram user ID from token: {msg}")
        resolved = str(data.get("user_id") or data.get("id") or "")
        if not resolved:
            raise RuntimeError("Instagram /me response did not include user_id.")
        return base, resolved, True

    if not user_id:
        raise RuntimeError(
            "Instagram User ID is required for Facebook Login (EAA...) tokens. "
            "Paste your 1784... Instagram Business Account ID in Settings."
        )
    return base, user_id, is_ig_login


def check_instagram_connection(settings: Settings) -> dict[str, Any]:
    """Verify Instagram Access Token and User ID across either Instagram Login or Facebook Login APIs."""
    token = settings.instagram_access_token.strip()
    if not token:
        return {
            "configured": False,
            "connected": False,
            "username": "",
            "error": "Instagram Access Token is not configured.",
        }
    base, is_ig_login = _select_graph_base(token)
    user_id = settings.instagram_user_id.strip()
    if not is_ig_login and not user_id:
        return {
            "configured": False,
            "connected": False,
            "username": "",
            "error": "Instagram Business User ID is required when using a Facebook (EAA...) token.",
        }

    try:
        with httpx.Client(timeout=15.0) as client:
            if is_ig_login:
                node = "me" if (not user_id or user_id.lower() == "me") else user_id
                fields = "user_id,username" if node == "me" else "id,username"
            else:
                node = user_id
                fields = "id,username,name"

            resp = client.get(
                f"{base}/{node}",
                params={"fields": fields, "access_token": token},
            )
            data = resp.json()
            if resp.status_code != 200 or "error" in data:
                msg = data.get("error", {}).get("message", resp.text)
                return {
                    "configured": True,
                    "connected": False,
                    "username": "",
                    "error": msg,
                }
            return {
                "configured": True,
                "connected": True,
                "username": data.get("username", ""),
                "user_id": str(data.get("user_id") or data.get("id") or user_id),
                "account_type": data.get("account_type", "BUSINESS/CREATOR"),
                "api_mode": "instagram_login" if is_ig_login else "facebook_login",
                "error": None,
            }
    except Exception as exc:
        return {
            "configured": True,
            "connected": False,
            "username": "",
            "error": str(exc),
        }


def publish_instagram_reel(
    *,
    video_path: str | Path,
    caption: str,
    hashtags: list[str] | None,
    settings: Settings,
    stager: MediaStager,
    cover_path: str | Path | None = None,
) -> dict[str, Any]:
    """
    Publish a 9:16 vertical MP4 to Instagram Reels:
      1. Stage temporary HTTPS URL for MP4 (+ optional custom 9:16 JPEG cover_url)
      2. Create REELS media container
      3. Poll container status until FINISHED
      4. Call media_publish and fetch permalink
    """
    token = settings.instagram_access_token.strip()
    if not token:
        raise RuntimeError(
            "Instagram Access Token is not configured. Set it in Settings -> Instagram Reels."
        )

    video_file = Path(video_path)
    if not video_file.exists():
        raise FileNotFoundError(f"Rendered video not found: {video_file}")

    hashtag_line = " ".join(f"#{t.lstrip('#')}" for t in (hashtags or []) if t.strip())
    full_caption = f"{caption.strip()}\n\n{hashtag_line}".strip()[:2200]

    staged = stager.stage_for_instagram(video_file, settings)
    staged_cover = None
    if cover_path and Path(cover_path).exists():
        staged_cover = stager.stage_file_for_instagram(
            Path(cover_path), settings, ext="jpg", content_type="image/jpeg"
        )

    try:
        with httpx.Client(timeout=30.0) as client:
            base, ig_user_id, _is_ig_login = _resolve_ig_user_id(client, settings)

            # Step 1: Create container
            container_payload: dict[str, str] = {
                "media_type": "REELS",
                "video_url": staged.public_url,
                "caption": full_caption,
                "share_to_feed": "true",
                "access_token": token,
            }
            if staged_cover:
                container_payload["cover_url"] = staged_cover.public_url

            create_resp = client.post(
                f"{base}/{ig_user_id}/media",
                data=container_payload,
            )
            create_data = create_resp.json()
            if create_resp.status_code != 200 or "id" not in create_data:
                err_msg = create_data.get("error", {}).get("message", create_resp.text)
                raise RuntimeError(f"Instagram container creation failed: {err_msg}")
            creation_id = str(create_data["id"])

            # Step 2: Poll processing status
            deadline = time.monotonic() + 240.0
            while time.monotonic() < deadline:
                status_resp = client.get(
                    f"{base}/{creation_id}",
                    params={
                        "fields": "status_code,status",
                        "access_token": token,
                    },
                )
                sdata = status_resp.json()
                code = sdata.get("status_code", "")
                if code == "FINISHED":
                    break
                if code in {"ERROR", "EXPIRED"}:
                    raise RuntimeError(f"Instagram video ingestion failed ({code}): {sdata}")
                time.sleep(4.0)
            else:
                raise TimeoutError("Timed out waiting for Instagram to process Reels video container.")

            # Step 3: Publish container
            pub_resp = client.post(
                f"{base}/{ig_user_id}/media_publish",
                data={
                    "creation_id": creation_id,
                    "access_token": token,
                },
            )
            pub_data = pub_resp.json()
            if pub_resp.status_code != 200 or "id" not in pub_data:
                err_msg = pub_data.get("error", {}).get("message", pub_resp.text)
                raise RuntimeError(f"Instagram Reels publish failed: {err_msg}")
            media_id = str(pub_data["id"])

            # Optional permalink lookup
            permalink = f"https://www.instagram.com/reel/{media_id}/"
            try:
                meta_resp = client.get(
                    f"{base}/{media_id}",
                    params={
                        "fields": "permalink",
                        "access_token": token,
                    },
                )
                if meta_resp.status_code == 200 and meta_resp.json().get("permalink"):
                    permalink = str(meta_resp.json()["permalink"])
            except Exception:
                pass

            return {
                "media_id": media_id,
                "url": permalink,
                "cover_applied": staged_cover is not None,
            }
    finally:
        stager.cleanup(staged, settings)
        if staged_cover:
            stager.cleanup(staged_cover, settings)
