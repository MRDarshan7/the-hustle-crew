"""Application configuration loaded via pydantic-settings and .env.

Supports multi-key comma-separated `GEMINI_API_KEYS` (with fallback to
`GEMINI_API_KEY`) and `GROQ_API_KEYS`, plus model selection settings.
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, List, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]

DEFAULT_GEMINI_FLASH_MODEL = "gemini-3-flash-preview"
DEFAULT_GEMINI_PRO_MODEL = "gemini-3-flash-preview"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


def _parse_csv_items(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    seen = set()
    items: List[str] = []
    for part in raw.split(","):
        cleaned = part.strip().strip('"').strip("'")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            items.append(cleaned)
    return items


class Settings(BaseSettings):
    """Runtime settings for the Landtitle AI backend."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Landtitle AI"
    APP_VERSION: str = "0.2.0"
    APP_ENV: str = "development"

    CORS_ORIGINS: Annotated[List[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    DATABASE_PATH: Optional[str] = None
    DATABASE_URL: Optional[str] = None
    DATA_DIR: str = "data"
    UPLOADS_DIR: str = "backend/uploads"
    BUNDLES_DIR: Optional[str] = None
    RAW_REFERENCES_DIR: Optional[str] = None
    SCHEMAS_DIR: Optional[str] = None

    # Multi-key Gemini + Groq configuration
    GEMINI_API_KEYS: Optional[str] = None
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_FLASH_MODEL: str = DEFAULT_GEMINI_FLASH_MODEL
    GEMINI_PRO_MODEL: str = DEFAULT_GEMINI_PRO_MODEL

    GROQ_API_KEYS: Optional[str] = None
    GROQ_MODEL: str = DEFAULT_GROQ_MODEL

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> List[str]:
        if value is None or value == "":
            return ["http://localhost:5173", "http://127.0.0.1:5173"]
        if isinstance(value, list):
            return [str(v).strip() for v in value if str(v).strip()]
        if isinstance(value, str):
            trimmed = value.strip()
            if trimmed.startswith("["):
                parsed = json.loads(trimmed)
                return [str(v).strip() for v in parsed if str(v).strip()]
            return _parse_csv_items(trimmed)
        return ["http://localhost:5173", "http://127.0.0.1:5173"]

    @field_validator("GEMINI_FLASH_MODEL", mode="before")
    @classmethod
    def _default_flash_model(cls, value: Any) -> str:
        s = str(value).strip() if value is not None else ""
        return s or DEFAULT_GEMINI_FLASH_MODEL

    @field_validator("GEMINI_PRO_MODEL", mode="before")
    @classmethod
    def _default_pro_model(cls, value: Any) -> str:
        s = str(value).strip() if value is not None else ""
        return s or DEFAULT_GEMINI_PRO_MODEL

    @field_validator("GROQ_MODEL", mode="before")
    @classmethod
    def _default_groq_model(cls, value: Any) -> str:
        s = str(value).strip() if value is not None else ""
        return s or DEFAULT_GROQ_MODEL

    def _resolve_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @property
    def resolved_database_path(self) -> Path:
        raw = self.DATABASE_PATH
        if not raw and self.DATABASE_URL:
            raw = self.DATABASE_URL.removeprefix("sqlite:///")
        return self._resolve_path(raw or "backend/landtitle.db")

    @property
    def resolved_uploads_dir(self) -> Path:
        return self._resolve_path(self.UPLOADS_DIR)

    @property
    def resolved_bundles_dir(self) -> Path:
        if self.BUNDLES_DIR:
            return self._resolve_path(self.BUNDLES_DIR)
        return self._resolve_path(self.DATA_DIR) / "bundles"

    @property
    def resolved_raw_references_dir(self) -> Path:
        if self.RAW_REFERENCES_DIR:
            return self._resolve_path(self.RAW_REFERENCES_DIR)
        return self._resolve_path(self.DATA_DIR) / "raw_references"

    @property
    def resolved_schemas_dir(self) -> Path:
        if self.SCHEMAS_DIR:
            return self._resolve_path(self.SCHEMAS_DIR)
        return self._resolve_path(self.DATA_DIR) / "schemas"

    @property
    def gemini_keys_list(self) -> List[str]:
        keys = _parse_csv_items(self.GEMINI_API_KEYS)
        if not keys and self.GEMINI_API_KEY:
            keys = _parse_csv_items(self.GEMINI_API_KEY)
        return keys

    @property
    def groq_keys_list(self) -> List[str]:
        return _parse_csv_items(self.GROQ_API_KEYS)

    @property
    def gemini_configured(self) -> bool:
        return len(self.gemini_keys_list) > 0

    @property
    def groq_configured(self) -> bool:
        return len(self.groq_keys_list) > 0


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
