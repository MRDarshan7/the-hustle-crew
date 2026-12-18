"""Tests for AES-256-GCM encrypted startup demo cache seed."""

from __future__ import annotations

import base64
import hashlib
import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.cache_seed import DEFAULT_SEED_PATH, decrypt_seed_payload, seed_demo_cache_if_needed
from backend.app.config import PROJECT_ROOT, get_settings
from backend.app.main import create_app


def test_encrypted_seed_cold_boot_idempotent_and_tamper_resilient(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert DEFAULT_SEED_PATH.is_file(), "Expected generated encrypted seed artifact."

    local_db = PROJECT_ROOT / "backend" / "landtitle_ai.db"
    local_db_sha_before = (
        hashlib.sha256(local_db.read_bytes()).hexdigest() if local_db.is_file() else None
    )

    test_db = tmp_path / "cold_seed_test.db"
    uploads_dir = tmp_path / "uploads"
    monkeypatch.setenv("DATABASE_PATH", str(test_db))
    monkeypatch.setenv("UPLOAD_DIR", str(uploads_dir))
    monkeypatch.setenv("SEED_CACHE_ON_STARTUP", "true")
    get_settings.cache_clear()

    settings = get_settings()
    kek = settings.resolve_master_key_bytes()
    expected_payload = decrypt_seed_payload(DEFAULT_SEED_PATH, kek)
    expected_pc = len(expected_payload["pipeline_cache"])
    expected_ec = len(expected_payload["extraction_cache"])
    assert expected_pc == 4
    assert expected_ec == 23

    # 1. Cold empty DB startup seeds all rows cleanly without adding any cases
    app = create_app()
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert len(client.get("/api/cases").json()) == 0

    conn = sqlite3.connect(str(test_db))
    pc_count = conn.execute("SELECT COUNT(*) FROM pipeline_cache").fetchone()[0]
    ec_count = conn.execute("SELECT COUNT(*) FROM extraction_cache").fetchone()[0]
    conn.close()
    assert pc_count == expected_pc
    assert ec_count == expected_ec

    # 2. Modify an existing local cache row, then verify second run is idempotent and preserves it
    first_sha = expected_payload["extraction_cache"][0]["sha256"]
    with db.get_connection(test_db) as conn:
        conn.execute(
            "UPDATE extraction_cache SET silo = 'CUSTOM_LOCAL_KEEP' WHERE sha256 = ?",
            (first_sha,),
        )

    res2 = seed_demo_cache_if_needed(test_db, settings)
    assert res2 == {"inserted": 0, "skipped": expected_pc + expected_ec}
    with db.get_connection(test_db) as conn:
        kept_silo = conn.execute(
            "SELECT silo FROM extraction_cache WHERE sha256 = ?",
            (first_sha,),
        ).fetchone()[0]
    assert kept_silo == "CUSTOM_LOCAL_KEEP"

    # 3. Missing/wrong key and tampered seed skip gracefully without crashing startup
    bad_db = tmp_path / "wrong_key_test.db"
    monkeypatch.setenv("DATABASE_PATH", str(bad_db))
    monkeypatch.setenv(
        "LANDTITLE_MASTER_KEY", base64.b64encode(os.urandom(32)).decode("ascii")
    )
    get_settings.cache_clear()
    with TestClient(create_app()) as client_wrong_key:
        assert client_wrong_key.get("/api/health").status_code == 200
    with db.get_connection(bad_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM pipeline_cache").fetchone()[0] == 0

    # Tampered seed file fails tag auth cleanly
    tampered_seed = tmp_path / "tampered.enc"
    raw_seed = bytearray(DEFAULT_SEED_PATH.read_bytes())
    raw_seed[-1] ^= 0xFF
    tampered_seed.write_bytes(bytes(raw_seed))
    res_tampered = seed_demo_cache_if_needed(bad_db, settings, seed_path=tampered_seed)
    assert res_tampered == {"inserted": 0, "skipped": 0}

    get_settings.cache_clear()
    if local_db_sha_before is not None:
        assert hashlib.sha256(local_db.read_bytes()).hexdigest() == local_db_sha_before
