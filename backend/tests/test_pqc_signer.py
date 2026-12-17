"""Tests for optional FIPS 204 ML-DSA-65 detached dossier signing and verification."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.config import get_settings
from backend.app.main import create_app
from backend.app.pqc_signer import (
    LEGAL_NOTICE,
    MLDSA65_ALGORITHM,
    build_signed_dossier_manifest,
    is_mldsa65_supported,
    verify_signed_dossier_manifest,
)


pytestmark = pytest.mark.skipif(
    not is_mldsa65_supported(),
    reason="ML-DSA-65 requires cryptography>=48",
)


def test_mldsa65_sign_verify_and_tamper_detection() -> None:
    seed_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
    artifacts = {
        "tahsildar_mutation_petition.md": "# Mutation Petition\nSurvey 114/2B.",
        "civil_court_legal_dossier.md": "# Legal Dossier\nPreserve partition trail.",
    }
    scores = {"title_readiness_score": 45, "overall_status": "CONDITIONAL_CURE_NEEDED"}

    manifest = build_signed_dossier_manifest(
        case_id="CASE-PQC1",
        artifacts_dict=artifacts,
        scores_summary=scores,
        seed_b64=seed_b64,
    )
    assert manifest["algorithm"] == MLDSA65_ALGORITHM
    assert manifest["legal_notice"] == LEGAL_NOTICE
    assert len(base64.b64decode(manifest["public_key_b64"])) == 1952
    assert len(base64.b64decode(manifest["signature_b64"])) == 3309

    # Valid manifest + matching artifact text
    res_ok = verify_signed_dossier_manifest(manifest, artifacts_content=artifacts)
    assert res_ok["valid"] is True

    # Flip 1 byte in canonical payload_json
    payload_bytes = bytearray(manifest["payload_json"].encode("utf-8"))
    payload_bytes[5] ^= 0x01
    tampered_payload = dict(manifest)
    tampered_payload["payload_json"] = payload_bytes.decode("utf-8", errors="replace")
    assert verify_signed_dossier_manifest(tampered_payload)["valid"] is False

    # Mutate supplied artifact text (1-byte content change)
    mutated_artifacts = dict(artifacts)
    mutated_artifacts["tahsildar_mutation_petition.md"] += " "
    assert (
        verify_signed_dossier_manifest(manifest, artifacts_content=mutated_artifacts)[
            "valid"
        ]
        is False
    )

    # Mutate outer artifact_hashes_sha256 map
    tampered_hashes = dict(manifest)
    tampered_hashes["artifact_hashes_sha256"] = {
        **manifest["artifact_hashes_sha256"],
        "tahsildar_mutation_petition.md": "0" * 64,
    }
    assert verify_signed_dossier_manifest(tampered_hashes)["valid"] is False


def test_dossier_signature_and_verify_endpoints_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "pqc_endpoints.db"
    seed_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("PQC_SIGNING_ENABLED", "true")
    monkeypatch.setenv("PQC_MLDSA_SEED_B64", seed_b64)
    get_settings.cache_clear()

    app = create_app()
    with TestClient(app) as client:
        case_row = db.create_case(
            db_file,
            case_name="PQC Signed Dossier Case",
            status="COMPLETED",
        )
        case_id = case_row["case_id"]
        db.save_case_artifact(
            db_file,
            case_id=case_id,
            artifact_type="tahsildar_mutation_petition",
            title="Tahsildar Mutation Petition",
            content_markdown="# Respected Sir/Madam,\nRequest Patta transfer.",
            language="en",
        )
        db.save_readiness_assessment(
            db_file,
            case_id=case_id,
            title_readiness_score=68,
            overall_status="CONDITIONAL_CURE_NEEDED",
            collateral_status="CONDITIONAL",
            assessment={
                "title_readiness_score": 68,
                "overall_status": "CONDITIONAL_CURE_NEEDED",
                "collateral_status": "CONDITIONAL",
                "fair_sale": {"score": 62},
                "proper_inheritance": {"score": 70},
                "bank_pledge": {"score": 65},
            },
        )

        # JSON manifest fetch + download disposition header
        sig_resp = client.get(f"/api/cases/{case_id}/dossier-signature")
        assert sig_resp.status_code == 200
        manifest = sig_resp.json()
        assert manifest["case_id"] == case_id
        assert "tahsildar_mutation_petition.md" in manifest["artifact_hashes_sha256"]

        dl_resp = client.get(f"/api/cases/{case_id}/dossier-signature?download=1")
        assert dl_resp.status_code == 200
        assert f"dossier_manifest_{case_id}.pqc.json" in dl_resp.headers["content-disposition"]
        dl_manifest = json.loads(dl_resp.text)
        assert dl_manifest["public_key_b64"] == manifest["public_key_b64"]
        assert dl_manifest["artifact_hashes_sha256"] == manifest["artifact_hashes_sha256"]
        assert client.post("/api/dossier/verify", json=dl_manifest).json()["valid"] is True

        # Verify endpoint with valid manifest
        verify_ok = client.post("/api/dossier/verify", json=manifest)
        assert verify_ok.status_code == 200
        assert verify_ok.json()["valid"] is True

        # Verify endpoint rejects tampered manifest
        bad_manifest = dict(manifest)
        bad_manifest["signature_b64"] = "A" * len(manifest["signature_b64"])
        verify_bad = client.post("/api/dossier/verify", json=bad_manifest)
        assert verify_bad.status_code == 200
        assert verify_bad.json()["valid"] is False

    # Disabled signing returns 503 cleanly
    monkeypatch.setenv("PQC_SIGNING_ENABLED", "false")
    get_settings.cache_clear()
    app_disabled = create_app()
    with TestClient(app_disabled) as client_dis:
        health = client_dis.get("/api/health").json()
        assert health["pqc_signing_ready"] is False
        resp_503 = client_dis.get("/api/cases/ANY/dossier-signature")
        assert resp_503.status_code == 503

    get_settings.cache_clear()
