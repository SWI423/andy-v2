"""应用入口：创建 FastAPI 应用、挂路由、启动时初始化数据库。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.errors import register_exception_handlers
from app.api.health import router as health_router
from app.api.preferences import router as preferences_router
from app.api.settings import router as settings_router
from app.api.tasks import router as tasks_router
from app.api.views import router as views_router
from app.db.session import init_db, make_engine, make_session_factory
from app.services.scheduler import ReminderScheduler, scheduler_enabled

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    init_db()
    engine = make_engine()
    app.state.session_factory = make_session_factory(engine)
    scheduler: ReminderScheduler | None = None
    if scheduler_enabled():
        scheduler = ReminderScheduler(app.state.session_factory)
        scheduler.start()
        app.state.scheduler = scheduler
    try:
        yield
    finally:
        if scheduler is not None:
            await scheduler.stop()
        engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="Andy V2", version="0.1.0", lifespan=lifespan)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(tasks_router)
    app.include_router(views_router)
    app.include_router(settings_router)
    app.include_router(preferences_router)
    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
