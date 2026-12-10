# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Primary user (now):** Solo Indian YouTube gaming streamer (multi-hour Valorant streams on Windows 11 with an NVIDIA RTX GPU and OBS Studio), turning live clutches, multi-kills, and funny whiffs into 9:16 YouTube Shorts and Instagram Reels.
- **Secondary user (future, optional):** Other PC gaming streamers if the project is later shared or open-sourced; onboarding and configuration should stay clear and self-contained without introducing multi-tenant cloud accounts.

## Product Purpose

ClipForge Studio automates the end-to-end journey from live gameplay moment to scheduled vertical short-form video: capturing replays locally through OBS, detecting hype moments via chat or audio, analyzing and captioning clips with AI, compositing 1080×1920 60fps 9:16 videos with facecam/gameplay/killfeed layouts and retention effects, generating click-worthy thumbnails/covers, spacing uploads into peak gaming hours, and notifying Discord to drive first-30-minute engagement. Success means hands-free capture during stream and fast, frictionless review, optional effect re-rendering, and peak-time publishing afterward.

## Positioning

A local-first, zero-subscription Windows streamer studio that combines Riot Vanguard-safe OBS Replay Buffer capture, zero-API-quota YouTube Live Chat `!clip` + hype velocity detection, RTX NVENC 60fps 9:16 rendering with Indian Hinglish gaming virality defaults, native YouTube `publishAt` + Instagram Reels peak-time drip scheduling, and instant Discord Auto-Drop—without monthly cloud clipping SaaS fees, watermarks, or uploading hours of raw VODs before trimming.

## Operating Context

- **During stream (second monitor):** App stays open on a secondary display for instant glanceability of OBS connection, Replay Buffer status, live YouTube chat `!clip` feed, chat hype velocity, GPU pipeline status (`Pause Renders While In-Game`), 1-click manual clip capture, and 1-click Discord "Going Live" alerts.
- **Post-stream (desktop & local Wi-Fi phone/tablet):** Batch review in Review Queue, quick preview of rendered 9:16 clips, metadata/trim/caption/hook tweaks, selective per-clip effect toggles (e.g. disabling Facecam Reaction Zoom, Hook Banner, Intro SFX/Zoom, or BGM for a specific clip and re-rendering in seconds), 9:16 cover & 16:9 thumbnail generation, and 1-click Auto-Schedule into IST peak gaming windows (`12:30`, `18:30`, `21:30` `Asia/Kolkata`).
- **Offline testing & tuning:** Built-in synthetic Valorant clip simulator and demo layout frames allow testing the entire render pipeline without an active stream or external API keys.
- **Runtime environment:** Local Windows FastAPI backend (`uvicorn` on `127.0.0.1:8000`) serving the compiled React SPA, SQLite database (`data/clipforge.db`), FFmpeg with `h264_nvenc`, `faster-whisper`, Pillow + `rembg`, optional Gemini API / Cloudflare Workers AI, and `cloudflared` quick tunnels for Instagram Reels media staging.

## Capabilities and Constraints

- **Confirmed workflows & modules:** Live Control, Review Queue + Clip Detail Drawer, Smart Peak-Time Drip Scheduler, 9:16 Layout Designer, AI Thumbnails Studio, VOD & Recording Scanner, and Settings (OBS, Triggers/SFX/BGM with Listen/Stop audio previews, Gemini AI & Captions, Drip Scheduler, Discord Alerts, YouTube Shorts OAuth 2.0, Instagram Reels Graph API v22.0).
- **Non-negotiable technical constraints:**
  - **Riot Vanguard safety & zero FPS loss:** Capture strictly via OBS WebSocket v5 Replay Buffer and standard OS hotkeys (`pynput`); never hook, read memory from, or inject into Valorant. FFmpeg runs at `BELOW_NORMAL_PRIORITY_CLASS` with an instant pause toggle while in-game.
  - **Hands-free automated initial pipeline:** Automated triggers (`!clip`, hype spikes, hotkey, VOD extract) must run straight through analysis, captioning, and 9:16 rendering using global defaults without blocking for confirmation; per-clip effect switches exist strictly for post-render re-rendering.
  - **Local Wi-Fi phone/tablet access:** Screens and controls must remain usable on mobile/tablet viewports in addition to desktop monitors (note: LAN binding beyond `127.0.0.1` is an open configuration decision if remote Wi-Fi testing is enabled later).
  - **Zero-cost / Free-Tier friendly:** Works fully offline/free using local `faster-whisper`, local Pro Esports Compositor (`rembg` + Pillow), synthesized intro SFX & BGM loops, and Gemini Free Tier text/video models, with optional paid/cloud upgrades.
- **Open decisions:**
  - Public distribution/open-source licensing, packaging, and documentation polish are deferred until personal stream workflow needs are settled.
  - Optional LAN host binding (`0.0.0.0`) + lightweight local auth if accessing ClipForge over home Wi-Fi from a phone/tablet.

## Brand Commitments

- **Product name:** ClipForge Studio (keep as-is).
- **Language commitment:** All application UI, navigation, labels, documentation, and error messages must be strictly in **English**. **Hinglish / Indian Valorant gaming style** is strictly reserved for generated clip titles, viral hook banners, thumbnail text, and spoken captions (with a Global English option in Settings).

## Evidence on Hand

- Working full-stack application in `e:\Gemini\Clipping` (`backend/`, `frontend/`, `Start-ClipForge.bat`, `start.ps1`, `README.md`).
- Real local creator database (`data/clipforge.db`) with connected OBS Studio WebSocket v5, YouTube Shorts OAuth 2.0, Instagram Reels (`@paradox.kasif`), saved Valorant layout presets, and real captured OBS gameplay replay data.
- Synthesized studio WAV intro SFX (`data/assets/`) and copyright-free BGM loops (`data/assets/bgm/`) with in-browser audio preview.
- Automated verification suite (`backend/tests/`, 28 passing pytest tests covering rendering, captions, chat triggers, thumbnails, scheduler, Discord webhooks, per-clip switches, and audio previews).
- **Absences not to fabricate:** No external user testimonials, public customer metrics, commercial pricing tiers, or third-party press quotes exist.

## Product Principles

1. **Never interrupt the live stream:** Automation runs quietly in the background at low process priority; live telemetry must be scannable in a single glance on a second monitor.
2. **Automate first, override per clip:** Let the default pipeline produce a ready-to-post 9:16 cut hands-free, then give fast, reversible post-render switches when a specific clip calls for a cleaner edit.
3. **Zero-friction local ownership:** Keep capture, rendering, audio, and scheduling local, fast on consumer RTX hardware, and free of SaaS lock-in or quota waste.
4. **Built for Indian gaming reach, clear in English:** Keep the tool interface crisp and universally readable in English while tuning content defaults (Hinglish hooks, IST peak slots, Discord first-30-minute drops) for real audience growth.
5. **Works at the desk and from the couch:** Support both dense desktop triage/layout editing and quick touch-friendly review/scheduling from a phone or tablet on local Wi-Fi.
