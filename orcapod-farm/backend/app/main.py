"""FastAPI application factory and lifespan initialization for OrcaPod."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Receive, Scope, Send

from app import __version__
from app.adapters.manager import TelemetryManager
from app.api import filaments, ingest, matrix, operations, printers, profiles, slicer, system
from app.config import Settings, get_settings
from app.db.database import create_db_engine, create_session_factory, get_db, init_db
from app.seed.defaults import seed_defaults
from app.slicer.inbox import scan_inbox_directory
from app.slicer.runner import recover_interrupted_batches


class SPAStaticFiles(StaticFiles):
    """Serve prebuilt Vite assets while falling back cleanly for SPA client routes."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            raw_path = str(scope.get("path", "")).lstrip("/")
            if (
                raw_path in {"api", "ws"}
                or raw_path.startswith("api/")
                or raw_path.startswith("ws/")
            ):
                response = JSONResponse({"detail": "Not Found"}, status_code=404)
                await response(scope, receive, send)
                return
        await super().__call__(scope, receive, send)

    async def get_response(self, path: str, scope: Scope):  # type: ignore[override]
        try:
            response = await super().get_response(path, scope)
            if response.status_code == 404:
                return await super().get_response("index.html", scope)
            return response
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise


def create_app(
    database_url: str | None = None,
    settings_override: Settings | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    settings = settings_override or get_settings()
    resolved_url = database_url or settings.resolved_database_url
    engine = create_db_engine(resolved_url)
    session_factory = create_session_factory(engine)

    application = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Local-first 3D print farm orchestrator and Printer x Filament Matrix.",
    )
    application.state.settings = settings
    application.state.engine = engine
    application.state.session_factory = session_factory

    telemetry_manager = TelemetryManager(
        session_factory=session_factory,
        settings=settings,
        app_state=application.state,
    )
    application.state.telemetry_manager = telemetry_manager

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        settings.ensure_directories()
        init_db(engine)
        with session_factory() as db:
            seed_defaults(db)
            recover_interrupted_batches(db)
            try:
                scan_inbox_directory(db, settings)
            except Exception:  # noqa: BLE001
                pass

        telemetry_manager.set_event_loop(asyncio.get_running_loop())
        poller_task: asyncio.Task[None] | None = None
        if settings.enable_telemetry_poller:
            poller_task = asyncio.create_task(telemetry_manager.run_periodic_loop())
        try:
            yield
        finally:
            if poller_task is not None:
                poller_task.cancel()
                try:
                    await poller_task
                except asyncio.CancelledError:
                    pass
            engine.dispose()

    application.router.lifespan_context = lifespan

    def _override_get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    application.dependency_overrides[get_db] = _override_get_db

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(system.router, prefix="/api")
    application.include_router(profiles.router, prefix="/api")
    application.include_router(printers.router, prefix="/api")
    application.include_router(filaments.router, prefix="/api")
    application.include_router(matrix.router, prefix="/api")
    application.include_router(slicer.router, prefix="/api")
    application.include_router(ingest.router, prefix="/api")
    application.include_router(operations.router, prefix="/api")
    application.add_api_websocket_route("/ws/monitor", operations.monitor_websocket)

    dist_dir = settings.resolved_frontend_dist_dir
    if dist_dir is not None:
        application.mount("/", SPAStaticFiles(directory=str(dist_dir), html=True), name="frontend-spa")

    return application


app = create_app()
