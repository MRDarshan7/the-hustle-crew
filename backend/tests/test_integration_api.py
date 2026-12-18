"""Comprehensive integration tests for the versioned /api/v1 Partner API."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.api_auth import reset_rate_limiter
from backend.app.config import PROJECT_ROOT, get_settings
from backend.app.main import create_app
from backend.app.pqc_signer import verify_signed_dossier_manifest
from backend.app.schemas import (
    AuditResultPayload,
    CollateralStatus,
    DiscrepancyCategory,
    DiscrepancyItem,
    DiscrepancySeverity,
    DisputeDelayRisk,
    PillarReadiness,
    ReadinessOverallStatus,
    ResolutionTrack,
    TitleLineageGraph,
    TitleReadinessAssessment,
)
from backend.app.schemas_integration import AssessmentReportResponse

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde"
)


def _seed_completed_pipeline_outputs(db_file: Path, case_id: str) -> Dict[str, Any]:
    """Populate realistic saved audit, readiness, and petition artifact rows for a test case."""
    lineage = TitleLineageGraph(
        case_id=case_id,
        patta_mutated=False,
        years_unmutated=14,
        consent_coverage_ratio=0.5,
        missing_links=["Patta transfer after 2012 demise"],
    )
    audit = AuditResultPayload(
        audit_id=f"AUD-{case_id[-6:]}",
        case_id=case_id,
        pipeline_mode="LIVE_5_AGENT",
        discrepancy_count=1,
        language_detected=["ta", "en"],
        lineage_graph=lineage,
        discrepancies=[
            DiscrepancyItem(
                discrepancy_id="DISC-01",
                category=DiscrepancyCategory.UNMUTATED_DECEASED_PATTADAR,
                severity=DiscrepancySeverity.CRITICAL,
                resolution_track=ResolutionTrack.REVENUE_AUTHORITY_DECISION,
                summary="Patta still stands in deceased father name; detected via openrouter:key#1.",
                conflicting_sources=["document_01.png"],
                remediation_action="Submit Tahsildar patta transfer application; Mode: UPLOAD.",
            )
        ],
        created_at=db.utc_now_iso(),
    )
    db.save_audit_result(
        db_file,
        case_id=case_id,
        pipeline_mode="LIVE_5_AGENT",
        discrepancy_count=1,
        audit_payload=audit.model_dump(mode="json"),
    )

    readiness = TitleReadinessAssessment(
        case_id=case_id,
        title_readiness_score=42,
        overall_status=ReadinessOverallStatus.BLOCKED_HOLD,
        collateral_status=CollateralStatus.COLLATERAL_HOLD,
        fair_sale_readiness=PillarReadiness(
            score=42,
            status="BLOCKED_HOLD",
            blocking_issues=["Unmutated deceased pattadar in revenue extract (gemini:key#2)"],
            unlock_steps=["Obtain Tahsildar mutation order"],
        ),
        inheritance_readiness=PillarReadiness(
            score=58,
            status="ACTION_NEEDED",
            blocking_issues=["Pending co-heir release deed"],
            unlock_steps=["Record co-heir consensus"],
        ),
        bank_pledge_readiness=PillarReadiness(
            score=35,
            status="BLOCKED_HOLD",
            blocking_issues=["Revenue mutation incomplete (groq:key#1)"],
            unlock_steps=["Complete Patta transfer before mortgage"],
        ),
        dispute_delay_risk=DisputeDelayRisk(
            risk_level="MEDIUM",
            resolution_path_type=ResolutionTrack.REVENUE_AUTHORITY_DECISION,
            indicative_timeline_note="4–8 weeks at Taluk office",
        ),
        cure_checklist=["File Tahsildar mutation petition"],
        resolution_path=["Step 1: Revenue mutation"],
        authority_dossier_required=False,
    )
    db.save_readiness_assessment(
        db_file,
        case_id=case_id,
        title_readiness_score=readiness.title_readiness_score,
        overall_status=readiness.overall_status.value,
        collateral_status=readiness.collateral_status.value,
        assessment=readiness.model_dump(mode="json"),
    )
    db.save_case_artifact(
        db_file,
        case_id=case_id,
        artifact_type="tahsildar_mutation_petition",
        title="Tahsildar Mutation Petition",
        content_markdown="# Respected Sir/Madam,\nRequest Patta transfer.",
        language="en",
    )
    with db.get_connection(db_file) as conn:
        conn.execute(
            "UPDATE cases SET status = 'HOLD', current_stage = 'DONE', "
            "run_mode = 'UPLOAD', language_detected_json = ? WHERE case_id = ?",
            ('["ta","en"]', case_id),
        )
    return {
        "audit": audit,
        "readiness": readiness,
        "provider_trace": {},
        "timings_ms": {"total_ms": 12},
    }


def _setup_isolated_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    external_keys: str = "client-bank:secret-bank-123,client-other:secret-other-456",
    post_limit: int = 10,
    read_limit: int = 30,
    max_mb: int = 15,
    pqc_enabled: bool = True,
) -> Path:
    db_file = tmp_path / "integration_v1.db"
    uploads_dir = tmp_path / "uploads"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOAD_DIR", str(uploads_dir))
    monkeypatch.setenv("UPLOADS_DIR", str(uploads_dir))
    monkeypatch.setenv("ENCRYPTION_ENABLED", "true")
    monkeypatch.setenv("LANDTITLE_MASTER_KEY", base64.b64encode(os.urandom(32)).decode("ascii"))
    monkeypatch.setenv("PQC_SIGNING_ENABLED", "true" if pqc_enabled else "false")
    monkeypatch.setenv(
        "PQC_MLDSA_SEED_B64",
        base64.b64encode(os.urandom(32)).decode("ascii") if pqc_enabled else "",
    )
    monkeypatch.setenv("SEED_CACHE_ON_STARTUP", "false")
    monkeypatch.setenv("EXTERNAL_API_KEYS", external_keys)
    monkeypatch.setenv("INTEGRATION_RATE_LIMIT_POST_PER_MIN", str(post_limit))
    monkeypatch.setenv("INTEGRATION_RATE_LIMIT_READ_PER_MIN", str(read_limit))
    monkeypatch.setenv("INTEGRATION_MAX_UPLOAD_MB", str(max_mb))
    reset_rate_limiter()
    get_settings.cache_clear()
    return db_file


def test_unconfigured_keys_and_auth_status_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_isolated_env(tmp_path, monkeypatch, external_keys="")
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/assessments").status_code == 503
        assert (
            client.post(
                "/api/v1/assessments",
                files=[("files", ("doc.png", TINY_PNG, "image/png"))],
            ).status_code
            == 503
        )

    _setup_isolated_env(tmp_path, monkeypatch)
    with TestClient(create_app()) as client:
        # Missing X-API-Key -> 401
        assert client.get("/api/v1/assessments").status_code == 401
        # Invalid X-API-Key -> 403
        assert (
            client.get(
                "/api/v1/assessments", headers={"X-API-Key": "wrong-key"}
            ).status_code
            == 403
        )

    get_settings.cache_clear()


def test_happy_path_sanitization_manifest_and_bola_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local_db = PROJECT_ROOT / "backend" / "landtitle_ai.db"
    local_db_sha_before = (
        hashlib.sha256(local_db.read_bytes()).hexdigest() if local_db.is_file() else None
    )

    db_file = _setup_isolated_env(tmp_path, monkeypatch)
    run_calls = [0]

    async def _fake_run_case(
        self: Any, case_id: str, *, use_cache: bool = True, force_reextract: bool = False
    ) -> Dict[str, Any]:
        del use_cache, force_reextract
        run_calls[0] += 1
        return _seed_completed_pipeline_outputs(self.settings.resolved_database_path, case_id)

    monkeypatch.setattr(
        "backend.app.agents.orchestrator.PipelineOrchestrator.run_case", _fake_run_case
    )

    bank_headers = {"X-API-Key": "secret-bank-123"}
    other_headers = {"X-API-Key": "secret-other-456"}

    app = create_app()
    with TestClient(app) as client:
        # 1. Submit assessment -> 202 Accepted
        submit_resp = client.post(
            "/api/v1/assessments",
            headers=bank_headers,
            data={"reference_id": "LOS-2026-991", "purpose": "bank_pledge", "use_cache": "true"},
            files=[("files", ("patta_scan.png", TINY_PNG, "image/png"))],
        )
        assert submit_resp.status_code == 202
        submitted = submit_resp.json()
        aid = submitted["assessment_id"]
        assert submitted["replayed"] is False
        assert submitted["purpose"] == "bank_pledge"
        assert submitted["status"] == "queued"
        assert run_calls[0] == 1

        # 2. Poll status -> completed
        st_resp = client.get(f"/api/v1/assessments/{aid}", headers=bank_headers)
        assert st_resp.status_code == 200
        assert st_resp.json()["status"] == "completed"
        assert st_resp.json()["progress_stage"] == "Completed"

        # 3. Typed report matches AssessmentReportResponse and strips internal/provider strings
        rep_resp = client.get(f"/api/v1/assessments/{aid}/report", headers=bank_headers)
        assert rep_resp.status_code == 200
        report = AssessmentReportResponse.model_validate(rep_resp.json())
        assert report.overall_score == 42
        assert report.focus_pillar.score == 35
        assert report.workflow_hint.value == "HOLD_FOR_CURES"
        assert report.security.all_files_encrypted is True
        assert report.security.storage_encryption == "AES-256-GCM"

        report_dump = rep_resp.text.lower()
        for forbidden in ("openrouter", "gemini", "groq", "key#", "mode:"):
            assert forbidden not in report_dump

        # 4. Detached ML-DSA-65 manifest verifies cleanly
        man_resp = client.get(f"/api/v1/assessments/{aid}/manifest", headers=bank_headers)
        assert man_resp.status_code == 200
        assert f"{aid}.pqc.json" in man_resp.headers["content-disposition"]
        manifest = json.loads(man_resp.text)
        assert verify_signed_dossier_manifest(manifest)["valid"] is True

        # 5. Anti-BOLA isolation: client-other gets 404 everywhere & empty list
        assert client.get(f"/api/v1/assessments/{aid}", headers=other_headers).status_code == 404
        assert (
            client.get(f"/api/v1/assessments/{aid}/report", headers=other_headers).status_code
            == 404
        )
        assert (
            client.get(f"/api/v1/assessments/{aid}/manifest", headers=other_headers).status_code
            == 404
        )
        assert client.get("/api/v1/assessments", headers=other_headers).json()["count"] == 0
        assert client.get("/api/v1/assessments", headers=bank_headers).json()["count"] == 1

        # 6. Pending assessment returns 409 Conflict on /report and /manifest
        case_pending = db.create_case(db_file, case_name="Pending Case", status="CREATED")
        db.create_integration_assessment(
            db_file,
            assessment_id="ASM-PENDING001",
            client_id="client-bank",
            reference_id=None,
            purpose="all",
            idempotency_key=None,
            case_id=case_pending["case_id"],
            status="processing",
            progress_stage="Extracting documents",
        )
        assert (
            client.get("/api/v1/assessments/ASM-PENDING001/report", headers=bank_headers).status_code
            == 409
        )
        assert (
            client.get(
                "/api/v1/assessments/ASM-PENDING001/manifest", headers=bank_headers
            ).status_code
            == 409
        )

        # Ensure raw API secret was never stored in SQLite
        raw_db_bytes = db_file.read_bytes()
        assert b"secret-bank-123" not in raw_db_bytes
        assert b"secret-other-456" not in raw_db_bytes

    get_settings.cache_clear()
    if local_db_sha_before is not None:
        assert hashlib.sha256(local_db.read_bytes()).hexdigest() == local_db_sha_before


def test_idempotency_replay_oversize_rate_limit_signing_key_and_openapi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_isolated_env(
        tmp_path, monkeypatch, post_limit=2, read_limit=3, max_mb=1, pqc_enabled=True
    )
    run_calls = [0]

    async def _fake_run_case(
        self: Any, case_id: str, *, use_cache: bool = True, force_reextract: bool = False
    ) -> Dict[str, Any]:
        del use_cache, force_reextract
        run_calls[0] += 1
        return _seed_completed_pipeline_outputs(self.settings.resolved_database_path, case_id)

    monkeypatch.setattr(
        "backend.app.agents.orchestrator.PipelineOrchestrator.run_case", _fake_run_case
    )

    bank_headers = {"X-API-Key": "secret-bank-123"}
    app = create_app()

    # OpenAPI schema includes all 6 routes and X-API-Key security scheme
    spec = app.openapi()
    expected_paths = {
        "/api/v1/assessments",
        "/api/v1/assessments/{assessment_id}",
        "/api/v1/assessments/{assessment_id}/report",
        "/api/v1/assessments/{assessment_id}/manifest",
        "/api/v1/signing-key",
    }
    assert expected_paths.issubset(set(spec["paths"].keys()))
    assert "post" in spec["paths"]["/api/v1/assessments"]
    assert "get" in spec["paths"]["/api/v1/assessments"]
    assert "APIKeyHeader" in spec["components"]["securitySchemes"]

    with TestClient(app) as client:
        # Public /api/v1/signing-key exposes public key metadata only (zero seed bytes)
        pk_resp = client.get("/api/v1/signing-key")
        assert pk_resp.status_code == 200
        pk_data = pk_resp.json()
        assert pk_data["enabled"] is True
        assert len(base64.b64decode(pk_data["public_key_b64"])) == 1952

        # Idempotency-Key replay returns identical assessment_id with replayed=True & single run
        headers_idem = {**bank_headers, "Idempotency-Key": "idem-loan-77"}
        r1 = client.post(
            "/api/v1/assessments",
            headers=headers_idem,
            files=[("files", ("doc1.png", TINY_PNG, "image/png"))],
        )
        assert r1.status_code == 202
        r2 = client.post(
            "/api/v1/assessments",
            headers=headers_idem,
            files=[("files", ("doc1.png", TINY_PNG, "image/png"))],
        )
        assert r2.status_code == 202
        assert r2.json()["assessment_id"] == r1.json()["assessment_id"]
        assert r2.json()["replayed"] is True
        assert run_calls[0] == 1

        # 3rd POST hits post rate limit (limit=2) -> 429 with Retry-After
        r3 = client.post(
            "/api/v1/assessments",
            headers=bank_headers,
            files=[("files", ("doc2.png", TINY_PNG, "image/png"))],
        )
        assert r3.status_code == 429
        assert int(r3.headers["retry-after"]) >= 1

        # Read rate limit (limit=3) -> 4th GET returns 429 with Retry-After
        assert client.get("/api/v1/assessments", headers=bank_headers).status_code == 200
        assert client.get("/api/v1/assessments", headers=bank_headers).status_code == 200
        assert client.get("/api/v1/assessments", headers=bank_headers).status_code == 200
        r_limited = client.get("/api/v1/assessments", headers=bank_headers)
        assert r_limited.status_code == 429
        assert int(r_limited.headers["retry-after"]) >= 1

        # Reset limiter & verify oversized payload (> 1 MB) fails cleanly with 413
        reset_rate_limiter()
        oversized_pdf = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 4096))
        too_big = client.post(
            "/api/v1/assessments",
            headers=bank_headers,
            files=[("files", ("huge.pdf", oversized_pdf, "application/pdf"))],
        )
        assert too_big.status_code == 413

    # Unsigned fixture: /manifest and /signing-key return 503 cleanly
    _setup_isolated_env(tmp_path, monkeypatch, pqc_enabled=False)
    monkeypatch.setattr(
        "backend.app.agents.orchestrator.PipelineOrchestrator.run_case", _fake_run_case
    )
    with TestClient(create_app()) as unsigned_client:
        assert unsigned_client.get("/api/v1/signing-key").status_code == 503
        sub = unsigned_client.post(
            "/api/v1/assessments",
            headers=bank_headers,
            files=[("files", ("doc.png", TINY_PNG, "image/png"))],
        )
        assert sub.status_code == 202
        aid_u = sub.json()["assessment_id"]
        assert (
            unsigned_client.get(
                f"/api/v1/assessments/{aid_u}/manifest", headers=bank_headers
            ).status_code
            == 503
        )

    get_settings.cache_clear()
