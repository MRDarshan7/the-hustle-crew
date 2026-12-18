"""Encrypted startup cache seeder for Landtitle AI synthetic demo bundles."""

from __future__ import annotations

import gzip
import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import db
from .config import PROJECT_ROOT, Settings
from .crypto import EnvelopeCryptoError

logger = logging.getLogger("landtitle.cache_seed")

SEED_MAGIC = b"LTSEED01"
SEED_AAD = b"landtitle-demo-cache-seed-v1"
DEFAULT_SEED_PATH = PROJECT_ROOT / "backend" / "seed" / "demo_cache_seed.json.enc"


def decrypt_seed_payload(seed_path: Path, kek: bytes) -> Dict[str, Any]:
    """Read, AES-256-GCM decrypt, and gunzip the encrypted demo cache seed purely in RAM."""
    if len(kek) != 32:
        raise EnvelopeCryptoError("KEK must be 32 bytes for seed decryption.")
    raw = seed_path.read_bytes()
    header_len = len(SEED_MAGIC) + 12
    if not raw.startswith(SEED_MAGIC) or len(raw) <= header_len + 16:
        raise ValueError("Seed file header or payload length is invalid.")
    nonce = raw[len(SEED_MAGIC) : header_len]
    ciphertext = raw[header_len:]
    compressed = AESGCM(kek).decrypt(nonce, ciphertext, SEED_AAD)
    json_bytes = gzip.decompress(compressed)
    payload = json.loads(json_bytes.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Seed JSON root must be an object.")
    return payload


def seed_demo_cache_if_needed(
    db_path: Path,
    settings: Settings,
    *,
    seed_path: Optional[Path] = None,
) -> Dict[str, int]:
    """Populate extraction_cache and pipeline_cache via INSERT OR IGNORE without overwriting local rows."""
    if not settings.SEED_CACHE_ON_STARTUP:
        logger.info("Demo cache startup seed skipped: SEED_CACHE_ON_STARTUP=false.")
        return {"inserted": 0, "skipped": 0}

    target_seed = seed_path or DEFAULT_SEED_PATH
    if not target_seed.is_file():
        logger.warning("Demo cache startup seed skipped: seed file not found.")
        return {"inserted": 0, "skipped": 0}

    try:
        kek = settings.resolve_master_key_bytes()
    except EnvelopeCryptoError:
        logger.warning(
            "Demo cache startup seed skipped: valid LANDTITLE_MASTER_KEY not configured."
        )
        return {"inserted": 0, "skipped": 0}

    try:
        payload = decrypt_seed_payload(target_seed, kek)
    except (InvalidTag, ValueError, OSError, json.JSONDecodeError) as exc:
        logger.warning(
            "Demo cache startup seed skipped: decryption/verification failed (%s).",
            type(exc).__name__,
        )
        return {"inserted": 0, "skipped": 0}

    extraction_rows = payload.get("extraction_cache") or []
    pipeline_rows = payload.get("pipeline_cache") or []
    total_rows = len(extraction_rows) + len(pipeline_rows)
    if total_rows == 0:
        logger.info("Demo cache seed complete: inserted=0 skipped=0")
        return {"inserted": 0, "skipped": 0}

    inserted = 0
    with db.get_connection(db_path) as conn:
        before_changes = conn.total_changes
        for row in extraction_rows:
            conn.execute(
                """
                INSERT OR IGNORE INTO extraction_cache (
                    sha256, extractor_version, silo, document_type,
                    extraction_json, family_summary_json, model_name, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["sha256"],
                    row["extractor_version"],
                    row.get("silo"),
                    row.get("document_type"),
                    row["extraction_json"],
                    row.get("family_summary_json"),
                    row.get("model_name"),
                    row["created_at"],
                ),
            )
        for row in pipeline_rows:
            conn.execute(
                """
                INSERT OR IGNORE INTO pipeline_cache (
                    doc_set_sha256, pipeline_version, extractions_json,
                    audit_payload_json, register_matrix_json, co_heirs_json,
                    artifacts_json, language_detected_json, provider_trace_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["doc_set_sha256"],
                    row["pipeline_version"],
                    row["extractions_json"],
                    row["audit_payload_json"],
                    row.get("register_matrix_json"),
                    row["co_heirs_json"],
                    row["artifacts_json"],
                    row.get("language_detected_json"),
                    row.get("provider_trace_json"),
                    row["created_at"],
                ),
            )
        inserted = conn.total_changes - before_changes

    skipped = max(0, total_rows - inserted)
    logger.info("Demo cache seed complete: inserted=%d skipped=%d", inserted, skipped)
    return {"inserted": inserted, "skipped": skipped}
