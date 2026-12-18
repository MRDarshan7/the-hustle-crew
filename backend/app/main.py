"""FastAPI application entrypoint for Landtitle AI."""

from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from . import db
from .cache_seed import seed_demo_cache_if_needed
from .config import get_settings
from .routers import cases as cases_router
from .routers import integrations as integrations_router
from .routers import security as security_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Ensure upload directory, SQLite schema, and optional demo cache seed on startup."""
    settings = get_settings()
    settings.resolved_uploads_dir.mkdir(parents=True, exist_ok=True)
    db_path = settings.resolved_database_path
    db.init_db(db_path)
    seed_demo_cache_if_needed(db_path, settings)
    yield


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    settings = get_settings()

    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "Landtitle AI — Tamil Nadu Tangled Land Record Unifier, "
            "3-Pillar Title Readiness Assistant (Fair Sale, Proper Inheritance, Bank Pledge), "
            "and versioned /api/v1 Partner Integration API."
        ),
        docs_url="/docs" if settings.ENABLE_API_DOCS else None,
        redoc_url="/redoc" if settings.ENABLE_API_DOCS else None,
        openapi_url="/openapi.json" if settings.ENABLE_API_DOCS else None,
        openapi_tags=[
            {"name": "cases", "description": "Workbench bundles, cases, uploads, and cures"},
            {"name": "security", "description": "ML-DSA-65 detached dossier signing and verification"},
            {"name": "Integrations v1", "description": "Versioned external partner REST API (/api/v1/*)"},
            {"name": "system", "description": "Service health checks"},
        ],
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Server-Timing"],
    )

    bundles_dir = settings.resolved_bundles_dir
    if bundles_dir.is_dir():
        application.mount(
            "/static/bundles",
            StaticFiles(directory=str(bundles_dir)),
            name="static-bundles",
        )

    application.include_router(cases_router.router)
    application.include_router(security_router.router)
    application.include_router(integrations_router.router)

    def _health_payload() -> Dict[str, Any]:
        resolved_bundles = settings.resolved_bundles_dir
        bundle_count = (
            sum(1 for entry in resolved_bundles.iterdir() if entry.is_dir())
            if resolved_bundles.is_dir()
            else 0
        )
        db_ok = db.check_db_health(settings.resolved_database_path)
        return {
            "status": "ok" if db_ok else "degraded",
            "app": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "db_status": "ok" if db_ok else "error",
            "bundle_count": bundle_count,
            "openrouter_configured": settings.openrouter_configured,
            "openrouter_keys_count": len(settings.openrouter_keys_list),
            "openrouter_model": settings.OPENROUTER_MODEL,
            "gemini_configured": settings.gemini_configured,
            "groq_configured": settings.groq_configured,
            "gemini_keys_count": len(settings.gemini_keys_list),
            "groq_keys_count": len(settings.groq_keys_list),
            "gemini_flash_model": settings.GEMINI_FLASH_MODEL,
            "gemini_pro_model": settings.GEMINI_PRO_MODEL,
            "groq_model": settings.GROQ_MODEL,
            "encryption_enabled": settings.ENCRYPTION_ENABLED,
            "encryption_algorithm": "AES-256-GCM" if settings.ENCRYPTION_ENABLED else "NONE",
            "encryption_key_version": settings.ENCRYPTION_KEY_VERSION,
            "pqc_signing_ready": settings.pqc_signing_ready,
        }

    @application.get("/api/health", tags=["system"])
    def api_health_check() -> Dict[str, Any]:
        return _health_payload()

    @application.get("/health", tags=["system"])
    def health_check() -> Dict[str, Any]:
        return _health_payload()

    return application


app = create_app()
