"""ClipForge FastAPI server entrypoint."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import APP_ROOT, PROJECT_ROOT
from .routes import clips, layouts, live, scanner, scheduler, settings, storage, thumbnails
from .state import AppContext

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def create_app(db_path: Path | None = None, *, start_background: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ctx = AppContext(db_path=db_path, start_background=start_background)
        ctx.hub.set_loop(asyncio.get_running_loop())
        app.state.ctx = ctx
        try:
            yield
        finally:
            ctx.shutdown()

    app = FastAPI(
        title="ClipForge Studio API",
        version="1.2.0",
        description="Automated YouTube & Kick stream clipping, Valorant hype detection, 9:16 NVENC rendering, cat meme captions, and Shorts/Reels publishing.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(live.router)
    app.include_router(clips.router)
    app.include_router(layouts.router)
    app.include_router(scanner.router)
    app.include_router(settings.router)
    app.include_router(thumbnails.router)
    app.include_router(scheduler.router)
    app.include_router(storage.router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "clipforge"}

    @app.websocket("/ws/events")
    async def websocket_events(ws: WebSocket) -> None:
        hub = app.state.ctx.hub
        await hub.connect(ws)
        try:
            while True:
                # Keepalive receive loop (client can send ping)
                await ws.receive_text()
        except WebSocketDisconnect:
            hub.disconnect(ws)
        except Exception:
            hub.disconnect(ws)

    # Serve production React build if compiled in frontend/dist
    frontend_dist = PROJECT_ROOT / "frontend" / "dist"
    if not (frontend_dist / "index.html").exists():
        alt_dist = APP_ROOT / "frontend" / "dist"
        if (alt_dist / "index.html").exists():
            frontend_dist = alt_dist
    if frontend_dist.exists() and (frontend_dist / "index.html").exists():
        assets_dir = frontend_dist / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            if full_path.startswith("api/") or full_path.startswith("ws/"):
                return {"detail": "Not Found"}
            candidate = frontend_dist / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(frontend_dist / "index.html")

    return app


app = create_app()
