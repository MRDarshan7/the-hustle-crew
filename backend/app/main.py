"""FastAPI application entrypoint for Landtitle AI."""

from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from . import db
from .config import get_settings
from .routers import cases as cases_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize SQLite schema on startup."""
    settings = get_settings()
    db.init_db(settings.resolved_database_path)
    yield


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    settings = get_settings()

    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "Phase 1 backend scaffold for Landtitle AI — Tamil Nadu Tangled Land Records "
            "and Temenos Transact / Origination Collateral Management pre-processor."
        ),
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    bundles_dir = settings.resolved_bundles_dir
    if bundles_dir.is_dir():
        application.mount(
            "/static/bundles",
            StaticFiles(directory=str(bundles_dir)),
            name="static-bundles",
        )

    application.include_router(cases_router.router)

    @application.get("/health", tags=["system"])
    def health_check() -> Dict[str, Any]:
        return {
            "status": "ok",
            "app": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "phase": "phase_1_scaffold",
            "gemini_key_configured": bool(settings.GEMINI_API_KEY),
            "bundles_dir_present": settings.resolved_bundles_dir.is_dir(),
        }

    return application


app = create_app()
