"""Factory e instância FastAPI para Radar da Inovação (Posit Connect Cloud `app:app` e Docker/local)."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from app.collectors.registry import collect_all_sources
from app.config import APP_TITLE, get_settings
from app.db import get_db, init_database
from app.routes.admin_routes import router as admin_router
from app.routes.auth_routes import router as auth_router
from app.routes.data_routes import router as data_router
from app.routes.dev_routes import router as dev_router
from app.routes.pages import router as pages_router
from app.routes.reports_routes import router as reports_router
from app.services.scheduler import AutoCollectionScheduler

_SETTINGS = get_settings()
_SCHEDULER: AutoCollectionScheduler | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _SCHEDULER
    db = get_db()
    init_database(db)
    _SCHEDULER = AutoCollectionScheduler(
        db_getter=get_db,
        collect_runner=lambda: collect_all_sources(get_db()),
    )
    _SCHEDULER.start()
    try:
        yield
    finally:
        if _SCHEDULER is not None:
            _SCHEDULER.stop()


def create_app() -> FastAPI:
    application = FastAPI(title=APP_TITLE, version="12.0.0-py", lifespan=lifespan)
    application.add_middleware(GZipMiddleware, minimum_size=1024)

    application.mount("/static", StaticFiles(directory=str(_SETTINGS["static_dir"])), name="static")
    if (_SETTINGS["static_dir"] / "unit_logos").exists():
        application.mount("/unit_logos", StaticFiles(directory=str(_SETTINGS["static_dir"] / "unit_logos")), name="unit_logos")

    application.include_router(pages_router)
    application.include_router(auth_router)
    application.include_router(data_router)
    application.include_router(reports_router)
    application.include_router(admin_router)
    application.include_router(dev_router)
    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8765, reload=False)
