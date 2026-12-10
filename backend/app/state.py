"""Application runtime state container wired into FastAPI lifespan."""

from __future__ import annotations

from pathlib import Path

from .db import Database
from .pipeline.gemini_analyzer import analyze_valorant_clip
from .pipeline.scheduler import DripSchedulerService
from .pipeline.vod_scanner import VodScannerService
from .pipeline.worker import PipelineWorker
from .publishers.media_stager import MediaStager
from .triggers.coordinator import TriggerCoordinator
from .ws_manager import EventHub


class AppContext:
    def __init__(self, db_path: Path | None = None, *, start_background: bool = True) -> None:
        self.db = Database(db_path=db_path)
        self.hub = EventHub()
        self.stager = MediaStager()
        self.worker = PipelineWorker(db=self.db, hub=self.hub, stager=self.stager)
        self.scheduler = DripSchedulerService(db=self.db, hub=self.hub, stager=self.stager)
        self.coordinator = TriggerCoordinator(
            db=self.db,
            hub=self.hub,
            enqueue_clip=lambda cid: self.worker.enqueue(cid, render_only=False),
        )
        self.scanner = VodScannerService(
            db=self.db,
            hub=self.hub,
            coordinator=self.coordinator,
            gemini_analyze_fn=analyze_valorant_clip,
        )
        if start_background:
            self.worker.start()
            self.scheduler.start()

    def shutdown(self) -> None:
        self.coordinator.shutdown()
        self.scheduler.stop()
        self.worker.stop()
        self.stager.shutdown()
