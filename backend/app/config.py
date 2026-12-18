"""Application configuration loaded via pydantic-settings and .env.

Supports multi-key comma-separated `GEMINI_API_KEYS` (with fallback to
`GEMINI_API_KEY`) and `GROQ_API_KEYS`, plus model selection settings.
"""

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, List, Optional, Tuple

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]

DEFAULT_GEMINI_FLASH_MODEL = "gemini-3-flash-preview"
DEFAULT_GEMINI_PRO_MODEL = "gemini-3-flash-preview"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "google/gemini-3-flash-preview"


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
    CORS_ORIGIN_REGEX: str = ""

    DATABASE_PATH: Optional[str] = None
    DATABASE_URL: Optional[str] = None
    DATA_DIR: str = "data"
    UPLOAD_DIR: Optional[str] = None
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

    # OpenRouter configuration (primary when enabled & keys configured)
    OPENROUTER_ENABLED: bool = True
    OPENROUTER_API_KEYS: Optional[str] = None
    OPENROUTER_API_KEY: Optional[str] = None
    NEW_API_KEY: Optional[str] = None
    OPENROUTER_BASE_URL: str = DEFAULT_OPENROUTER_BASE_URL
    OPENROUTER_MODEL: str = DEFAULT_OPENROUTER_MODEL

    # AES-256-GCM Envelope Encryption
    ENCRYPTION_ENABLED: bool = True
    ENCRYPTION_KEY_VERSION: str = "v1"
    LANDTITLE_MASTER_KEY: Optional[str] = None

    # Optional ML-DSA-65 Detached Dossier Signing
    PQC_SIGNING_ENABLED: bool = True
    PQC_MLDSA_SEED_B64: Optional[str] = None
    PQC_MLDSA_PUBKEY_B64: Optional[str] = None

    # Encrypted startup demo cache seed (no extra Render var needed)
    SEED_CACHE_ON_STARTUP: bool = True

    # Versioned Partner Integration API (/api/v1/*)
    EXTERNAL_API_KEYS: Optional[str] = None
    ENABLE_API_DOCS: bool = True
    INTEGRATION_RATE_LIMIT_POST_PER_MIN: int = 5
    INTEGRATION_RATE_LIMIT_READ_PER_MIN: int = 30
    INTEGRATION_MAX_UPLOAD_MB: int = 15

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> List[str]:
        default_origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
        if value is None or value == "":
            return default_origins
        if isinstance(value, list):
            cleaned = [str(v).strip().rstrip("/") for v in value if str(v).strip().rstrip("/")]
            return cleaned or default_origins
        if isinstance(value, str):
            trimmed = value.strip()
            if not trimmed:
                return default_origins
            if trimmed.startswith("["):
                parsed = json.loads(trimmed)
                cleaned = [str(v).strip().rstrip("/") for v in parsed if str(v).strip().rstrip("/")]
                return cleaned or default_origins
            cleaned = [item.rstrip("/") for item in _parse_csv_items(trimmed) if item.rstrip("/")]
            return cleaned or default_origins
        return default_origins

    @field_validator("CORS_ORIGIN_REGEX", mode="before")
    @classmethod
    def _parse_cors_origin_regex(cls, value: Any) -> str:
        return str(value).strip() if value is not None else ""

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

    @field_validator("OPENROUTER_BASE_URL", mode="before")
    @classmethod
    def _default_openrouter_base_url(cls, value: Any) -> str:
        s = str(value).strip().rstrip("/") if value is not None else ""
        return s or DEFAULT_OPENROUTER_BASE_URL

    @field_validator("OPENROUTER_MODEL", mode="before")
    @classmethod
    def _default_openrouter_model(cls, value: Any) -> str:
        s = str(value).strip() if value is not None else ""
        return s or DEFAULT_OPENROUTER_MODEL

    @field_validator(
        "OPENROUTER_ENABLED",
        "ENCRYPTION_ENABLED",
        "PQC_SIGNING_ENABLED",
        "SEED_CACHE_ON_STARTUP",
        "ENABLE_API_DOCS",
        mode="before",
    )
    @classmethod
    def _default_openrouter_enabled(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return True
        return value

    @field_validator("ENCRYPTION_KEY_VERSION", mode="before")
    @classmethod
    def _default_encryption_key_version(cls, value: Any) -> str:
        s = str(value).strip() if value is not None else ""
        return s or "v1"

    def _resolve_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @property
    def resolved_database_path(self) -> Path:
        raw = self.DATABASE_PATH.strip() if self.DATABASE_PATH else None
        if not raw and self.DATABASE_URL:
            raw = self.DATABASE_URL.removeprefix("sqlite:///").strip()
        return self._resolve_path(raw or "backend/landtitle_ai.db")

    @property
    def resolved_uploads_dir(self) -> Path:
        raw = (self.UPLOAD_DIR.strip() if self.UPLOAD_DIR else None) or (
            self.UPLOADS_DIR.strip() if self.UPLOADS_DIR else None
        )
        return self._resolve_path(raw or "backend/uploads")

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

    @property
    def openrouter_keys_list(self) -> List[str]:
        keys = _parse_csv_items(self.OPENROUTER_API_KEYS)
        if not keys and self.OPENROUTER_API_KEY:
            keys = _parse_csv_items(self.OPENROUTER_API_KEY)
        if not keys and self.NEW_API_KEY:
            keys = _parse_csv_items(self.NEW_API_KEY)
        return keys

    @property
    def openrouter_configured(self) -> bool:
        return bool(self.OPENROUTER_ENABLED and len(self.openrouter_keys_list) > 0)

    @property
    def pqc_signing_ready(self) -> bool:
        if not self.PQC_SIGNING_ENABLED:
            return False
        try:
            from .pqc_signer import is_mldsa65_supported, validate_seed_b64

            if not is_mldsa65_supported():
                return False
            validate_seed_b64(self.PQC_MLDSA_SEED_B64)
            return True
        except Exception:
            return False

    @property
    def parsed_external_api_keys(self) -> List[Tuple[str, str]]:
        """Parse comma-separated `client_id:secret` pairs (deriving deterministic client_id if omitted)."""
        if not self.EXTERNAL_API_KEYS:
            return []
        entries: List[Tuple[str, str]] = []
        seen_secrets: set[str] = set()
        for raw_item in self.EXTERNAL_API_KEYS.split(","):
            item = raw_item.strip().strip('"').strip("'")
            if not item:
                continue
            if ":" in item:
                cid_part, sec_part = item.split(":", 1)
                cid = cid_part.strip()
                secret = sec_part.strip()
                if not secret:
                    continue
                if not cid:
                    cid = f"client-{hashlib.sha256(secret.encode('utf-8')).hexdigest()[:8]}"
            else:
                secret = item
                cid = f"client-{hashlib.sha256(secret.encode('utf-8')).hexdigest()[:8]}"
            if secret not in seen_secrets:
                seen_secrets.add(secret)
                entries.append((cid, secret))
        return entries

    def resolve_master_key_bytes(self) -> bytes:
        from .crypto import load_kek

        return load_kek(self.LANDTITLE_MASTER_KEY)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
