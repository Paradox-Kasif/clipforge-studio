"""YouTube Shorts publisher using official Google OAuth 2.0 and YouTube Data API v3."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from ..config import TOKENS_DIR, resolve_project_path

logger = logging.getLogger(__name__)

# Allow local loopback OAuth callback (http://127.0.0.1:8000) and extra granted scopes
os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
TOKEN_FILE = TOKENS_DIR / "youtube_token.json"
PKCE_FILE = TOKENS_DIR / "youtube_pkce.json"


def _save_pkce(state: str, verifier: str) -> None:
    TOKENS_DIR.mkdir(parents=True, exist_ok=True)
    data: dict[str, str] = {}
    if PKCE_FILE.exists():
        try:
            data = json.loads(PKCE_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data[state] = verifier
    data["__latest__"] = verifier
    PKCE_FILE.write_text(json.dumps(data), encoding="utf-8")


def _pop_pkce(state: str | None) -> str | None:
    if not PKCE_FILE.exists():
        return None
    try:
        data: dict[str, str] = json.loads(PKCE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None
    verifier = data.pop(state, None) if state else None
    if not verifier:
        verifier = data.get("__latest__")
    if data:
        PKCE_FILE.write_text(json.dumps(data), encoding="utf-8")
    else:
        PKCE_FILE.unlink(missing_ok=True)
    return verifier


def _load_credentials():
    from google.auth.transport.requests import Request  # type: ignore
    from google.oauth2.credentials import Credentials  # type: ignore

    if not TOKEN_FILE.exists():
        return None
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), YOUTUBE_SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds if creds and creds.valid else None


def get_youtube_auth_status(client_secrets_path: str) -> dict[str, Any]:
    secrets_file = resolve_project_path(client_secrets_path)
    creds = None
    error: str | None = None
    channel_title = ""
    try:
        creds = _load_credentials()
        if creds:
            from googleapiclient.discovery import build  # type: ignore

            yt = build("youtube", "v3", credentials=creds)
            resp = yt.channels().list(part="snippet", mine=True).execute()
            items = resp.get("items", [])
            if items:
                channel_title = items[0].get("snippet", {}).get("title", "")
    except Exception as exc:
        error = str(exc)

    return {
        "client_secrets_configured": secrets_file.exists(),
        "client_secrets_path": str(secrets_file),
        "authenticated": creds is not None,
        "channel_title": channel_title,
        "error": error,
    }


def create_youtube_auth_url(client_secrets_path: str, redirect_uri: str) -> tuple[str, str]:
    """Generate Google OAuth 2.0 consent URL for YouTube upload permissions."""
    from google_auth_oauthlib.flow import Flow  # type: ignore

    secrets_file = resolve_project_path(client_secrets_path)
    if not secrets_file.exists():
        raise FileNotFoundError(
            f"Google OAuth client_secrets.json not found at {secrets_file}. "
            "Download it from Google Cloud Console (YouTube Data API v3) and upload it in Settings."
        )

    flow = Flow.from_client_secrets_file(
        str(secrets_file),
        scopes=YOUTUBE_SCOPES,
        redirect_uri=redirect_uri,
    )
    auth_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    if flow.code_verifier:
        _save_pkce(state, flow.code_verifier)
    return auth_url, state


def complete_youtube_oauth(
    client_secrets_path: str,
    redirect_uri: str,
    code: str,
    state: str | None = None,
) -> dict[str, Any]:
    """Exchange OAuth authorization code for persistent refreshable credentials."""
    from google_auth_oauthlib.flow import Flow  # type: ignore

    secrets_file = resolve_project_path(client_secrets_path)
    verifier = _pop_pkce(state)
    flow = Flow.from_client_secrets_file(
        str(secrets_file),
        scopes=YOUTUBE_SCOPES,
        redirect_uri=redirect_uri,
        state=state,
        code_verifier=verifier,
    )
    flow.fetch_token(code=code)
    creds = flow.credentials
    TOKENS_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    PKCE_FILE.unlink(missing_ok=True)
    return get_youtube_auth_status(client_secrets_path)


def disconnect_youtube() -> None:
    if TOKEN_FILE.exists():
        TOKEN_FILE.unlink()


def _wait_for_video_processing(youtube: Any, video_id: str, timeout_sec: float = 90.0) -> bool:
    """Wait until YouTube finishes processing the Short before calling thumbnails.set."""
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        resp = youtube.videos().list(part="processingDetails", id=video_id).execute()
        items = resp.get("items", [])
        if items:
            status = items[0].get("processingDetails", {}).get("processingStatus")
            if status == "succeeded":
                return True
            if status in {"failed", "terminated"}:
                return False
        time.sleep(5.0)
    return False


def upload_youtube_short(
    *,
    video_path: str | Path,
    title: str,
    description: str,
    hashtags: list[str] | None = None,
    privacy_status: str = "unlisted",
    publish_at_iso: str | None = None,
    thumbnail_path: str | Path | None = None,
) -> dict[str, Any]:
    """Upload a vertical 9:16 MP4 as a YouTube Short via YouTube Data API v3 (+ optional custom thumbnail)."""
    from googleapiclient.discovery import build  # type: ignore
    from googleapiclient.http import MediaFileUpload  # type: ignore

    video_file = Path(video_path)
    if not video_file.exists():
        raise FileNotFoundError(f"Rendered video not found: {video_file}")

    creds = _load_credentials()
    if not creds:
        raise RuntimeError(
            "YouTube account is not connected. Complete OAuth sign-in in Settings -> YouTube Shorts."
        )

    clean_tags = [t.lstrip("#").strip() for t in (hashtags or []) if t.strip()]
    if "shorts" not in [t.lower() for t in clean_tags]:
        clean_tags.insert(0, "Shorts")

    final_title = title.strip() or "Valorant Highlight #Shorts"
    if "#shorts" not in final_title.lower() and len(final_title) <= 91:
        final_title = f"{final_title} #Shorts"
    final_title = final_title[:100]

    hashtag_line = " ".join(f"#{t}" for t in clean_tags[:10])
    final_desc = description.strip()
    if hashtag_line and hashtag_line not in final_desc:
        final_desc = f"{final_desc}\n\n{hashtag_line}".strip()

    status_obj: dict[str, Any] = {
        "privacyStatus": "private" if publish_at_iso else privacy_status,
        "selfDeclaredMadeForKids": False,
    }
    if publish_at_iso:
        status_obj["publishAt"] = publish_at_iso

    body = {
        "snippet": {
            "title": final_title,
            "description": final_desc,
            "tags": clean_tags[:15],
            "categoryId": "20",  # Gaming
        },
        "status": status_obj,
    }

    youtube = build("youtube", "v3", credentials=creds)
    media = MediaFileUpload(
        str(video_file),
        mimetype="video/mp4",
        resumable=True,
        chunksize=4 * 1024 * 1024,
    )
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _status, response = request.next_chunk()

    video_id = str(response["id"])
    thumbnail_applied = False
    thumbnail_note = ""

    if thumbnail_path and Path(thumbnail_path).exists():
        try:
            processed = _wait_for_video_processing(youtube, video_id, timeout_sec=90.0)
            if processed:
                thumb_media = MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg")
                youtube.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
                thumbnail_applied = True
            else:
                thumbnail_note = "YouTube processing timed out before applying custom thumbnail."
        except Exception as thumb_exc:
            logger.warning("Custom thumbnail upload skipped for YouTube video %s: %s", video_id, thumb_exc)
            thumbnail_note = f"Short uploaded, but custom thumbnail failed (verify YouTube phone verification): {thumb_exc}"

    return {
        "video_id": video_id,
        "url": f"https://youtube.com/shorts/{video_id}",
        "thumbnail_applied": thumbnail_applied,
        "thumbnail_note": thumbnail_note,
    }
