# ClipForge Studio — Automated YouTube & Kick Stream Clipping Pipeline

**ClipForge Studio** turns live **YouTube** and **Kick** gaming streams (built for **Valorant** and multistreaming) and multi-hour local OBS recordings into vertical **1080×1920 (9:16) 60fps** highlights — complete with **Facecam + Gameplay + Killfeed layouts**, **word-level animated captions**, **2,170 transparent emotion-matched cat meme stickers**, **Voice Clipping ("Clip That")**, **Viral Hook Banners**, **Reaction Zoom-Punch**, **Auto-Ducked BGM**, **AI 9:16 Covers**, **Smart Peak-Time Drip Scheduling**, **Discord Auto-Drop**, and **1-click Raw & Edited Downloads**.

---

## Install (All-in-One Windows Desktop App)

Download the latest **`ClipForgeStudio-Setup-1.2.0.exe`** from the [**GitHub Releases**](https://github.com/Paradox-Kasif/clipforge-studio/releases) page and run it.

Everything is pre-bundled inside the installer — **no Python, Node.js, FFmpeg, or Cloudflared setup required**:
- Standalone Windows desktop app (`ClipForgeStudio.exe`) with System Tray controls
- Embedded Python 3.12 runtime + React Studio UI
- Bundled **FFmpeg**, **FFprobe**, and **Cloudflared**
- All **2,170 background-removed transparent cat meme stickers** (`data/assets/cat_memes`) + built-in **BGM & Intro SFX**

---

## Key Features

### Live Capture & Multi-Platform Triggers (Vanguard-Safe)
- **OBS Studio WebSocket v5:** Controls OBS's native Replay Buffer (crisp local 1080p60, zero game injection, 100% Riot Vanguard-safe).
- **YouTube Live Chat + Kick Live Chat (Simultaneous Multistreaming):** Attach YouTube (`pytchat`, 0 API quota), **Kick** (Kick Channel API + Pusher WebSocket), or **both at once** for `!clip` / `!clutch` commands, spam cooldowns, and automatic **Chat Hype Velocity** spike clipping.
- **Voice Clipping ("Clip That"):** 100% local `sounddevice` + `faster-whisper` (`tiny.en`) voice trigger (`<1%` idle CPU) with one-click ON/OFF toggle, mic picker, custom wake phrases, sensitivity gate, and cooldown.
- **Global In-Game Hotkey:** Press `Ctrl+Alt+F9` (customizable) anytime mid-round without alt-tabbing.
- **VOD & Recording Scanner:** Scans multi-hour local `.mkv`/`.mp4` OBS recordings, **YouTube VODs**, or **Kick VODs** (`yt-dlp`) for loudness spikes + optional Gemini AI verification.

### Viral 9:16 Studio Pipeline (RTX NVENC)
- **Visual 16:9 → 9:16 Layout Designer:** Drag & resize Facecam, Gameplay, and Killfeed crops on a live OBS frame with Shorts/Reels safe-zone guides across 3 templates (`Split Stacked`, `Fullscreen + PiP`, `Blurred Backdrop`).
- **Animated Captions + 2,170 Emotion-Matched Cat Meme Cutouts:** Word-level active-highlight ASS captions (`faster-whisper` or Gemini fallback) paired with compact, background-removed cat meme cutouts anchored snugly above the exact invoking Hinglish/English word with a subtle matte contrast outline (no neon/glow).
- **Retention & Audio Engine:** 0–2.5s **Viral Hook Banner**, split-second **Intro Zoom/Flash + SFX**, **Facecam Reaction Zoom-Punch** on loudest vocal peak, and **Auto-Ducked BGM** (`sidechaincompress`) with built-in audio previews & custom MP3/WAV uploads.
- **Per-Clip Post-Render Effect Switches:** Automated hands-free pipeline runs end-to-end on live captures, while every clip can be re-rendered afterward with individual toggles for captions, cat memes, reaction zoom, hook banner, intro FX/SFX, and BGM.
- **Manual Brand Logos, Images & Copyright Overlays:** Upload transparent PNG/WebP logos or custom images, add crisp copyright/text watermarks (`© @handle`), drag them directly on top of the 9:16 video preview with size, opacity, and start/end timing controls, and optionally save them as global defaults for all future clips.
- **1-Click Clip Downloads:** Download the **Edited 9:16 MP4**, **Raw Full Replay**, or **Raw Trimmed Moment** directly from Review Queue or Clip Studio.
- **Local Storage & OBS Replay Buffer Cleanup Manager:** Inspect disk usage across managed clips, temp/VOD caches, orphan files, and your OBS Replay Buffer folder — dispose heavy raw replays while keeping edited 9:16 clips, free media for already-published clips, or batch-delete unused OBS replays with safety confirmations.

### AI Covers, Scheduling & Distribution
- **AI Thumbnail & 9:16 Cover Studio:** Pro Esports Compositor (with `rembg` facecam cutout), Cloudflare FLUX, or Gemini image generation.
- **YouTube Shorts & Instagram Reels Publishing:** Official Google OAuth 2.0 (YouTube Data API v3) + Meta Instagram Graph API with automatic Cloudflare Quick Tunnel / R2 / S3 staging.
- **Smart Peak-Time Drip Scheduler:** Spaces clips across peak gaming time slots (`12:30`, `18:30`, `21:30` IST by default) with native YouTube `publishAt` + Instagram drip queue.
- **Discord Auto-Drop & Going Live Alerts:** Automatically posts newly published Shorts/Reels and sends YouTube or Kick branded Going Live announcements with an optional live OBS screenshot.

---

## Running From Source (Developers)

### Prerequisites
- Windows 10/11, Python 3.12+, Node.js 20+, FFmpeg (`winget install Gyan.FFmpeg`)

### Setup & Run
```powershell
# 1. Backend
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 2. Frontend
cd ..\frontend
npm install
npm run build

# 3. Start ClipForge Studio
cd ..
.\Start-ClipForge.bat
```
Open `http://127.0.0.1:8000` (or run `powershell -File start.ps1 -DevMode` for Vite hot-reload on `:5173`).

### Building the Windows Installer Yourself
Requires [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install JRSoftware.InnoSetup`) and `pyinstaller` in `backend\.venv`:
```powershell
powershell -ExecutionPolicy Bypass -File .\installer\build_installer.ps1
```
Output installer: `dist_installer\ClipForgeStudio-Setup-1.2.0.exe`.

---

## Testing
```powershell
cd backend
.\.venv\Scripts\pytest -v
```
