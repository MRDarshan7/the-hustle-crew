"""Application configuration loaded via pydantic-settings and .env.

No API key is required at startup; live Gemini agent execution will be wired
in Phase 2.
"""

from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Runtime settings for the Landtitle AI backend."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Landtitle AI"
    APP_VERSION: str = "0.1.5"
    APP_ENV: str = "development"

    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    DATABASE_PATH: str = "backend/landtitle.db"
    UPLOADS_DIR: str = "backend/uploads"
    BUNDLES_DIR: str = "data/bundles"
    RAW_REFERENCES_DIR: str = "data/raw_references"
    SCHEMAS_DIR: str = "data/schemas"

    # Optional in Phase 1.5; required only when Phase 2 live Gemini pipeline runs.
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-2.5-flash"

    def _resolve_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @property
    def resolved_database_path(self) -> Path:
        return self._resolve_path(self.DATABASE_PATH)

    @property
    def resolved_uploads_dir(self) -> Path:
        return self._resolve_path(self.UPLOADS_DIR)

    @property
    def resolved_bundles_dir(self) -> Path:
        return self._resolve_path(self.BUNDLES_DIR)

    @property
    def resolved_raw_references_dir(self) -> Path:
        return self._resolve_path(self.RAW_REFERENCES_DIR)

    @property
    def resolved_schemas_dir(self) -> Path:
        return self._resolve_path(self.SCHEMAS_DIR)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
