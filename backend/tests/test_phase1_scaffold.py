"""Phase 1 verification tests for Landtitle AI backend scaffold."""

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.agents.interfaces import (
    Phase2NotImplementedError,
    StubDocumentExtractionAgent,
)
from backend.app.config import PROJECT_ROOT, get_settings
from backend.app.main import create_app
from backend.app.schemas import (
    DiscrepancyCategory,
    DocumentType,
    GeminiLandDocumentExtraction,
    LegalHeirStatus,
    TemenosCollateralBridgePayload,
)


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_landtitle.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    get_settings.cache_clear()
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    get_settings.cache_clear()


def test_health_and_cors_no_api_key(client: TestClient) -> None:
    resp = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["gemini_key_configured"] is False
    assert body["bundles_dir_present"] is True
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_list_bundles_and_static_mount(client: TestClient) -> None:
    resp = client.get("/api/bundles")
    assert resp.status_code == 200
    bundles = {b["bundle_id"]: b for b in resp.json()}
    assert set(bundles.keys()) == {
        "bundle_a_unpartitioned_estate",
        "bundle_b_boundary_drift",
        "bundle_c_clean_control",
    }
    assert len(bundles["bundle_a_unpartitioned_estate"]["document_files"]) == 5

    static_resp = client.get(
        "/static/bundles/bundle_a_unpartitioned_estate/03_vao_adangal_handwritten_note.png"
    )
    assert static_resp.status_code == 200
    assert len(static_resp.content) > 0


def test_case_crud_sha256_cache_and_cures(client: TestClient) -> None:
    create_resp = client.post(
        "/api/cases",
        json={"bundle_id": "bundle_a_unpartitioned_estate"},
    )
    assert create_resp.status_code == 201
    case_data = create_resp.json()
    case_id = case_data["case_id"]
    assert case_data["status"] == "CREATED"
    assert len(case_data["documents"]) == 5
    assert all(len(d["file_sha256"]) == 64 for d in case_data["documents"])
    assert all(d["cache_hit"] is False for d in case_data["documents"])
    assert case_data["documents"][0]["static_url"].startswith(
        "/static/bundles/bundle_a_unpartitioned_estate/"
    )

    # Phase 1 run endpoint should return 501 (not fake LLM output)
    run_resp = client.post(f"/api/cases/{case_id}/run")
    assert run_resp.status_code == 501

    # Populate SHA-256 extraction cache for the first document and verify cache hit on new case
    first_doc = case_data["documents"][0]
    sample_extraction = GeminiLandDocumentExtraction(
        source_file=first_doc["filename"],
        document_type=DocumentType.SALE_DEED,
        language_detected=["ta", "en"],
        extracted_fields={"document_number": "1482/1994"},
        anomalies_observed=[],
        extraction_confidence=0.95,
    ).model_dump()

    db_path = get_settings().resolved_database_path
    db.upsert_cached_extraction(
        db_path,
        file_sha256=first_doc["file_sha256"],
        document_type=DocumentType.SALE_DEED.value,
        extraction=sample_extraction,
        model_name="cache-test",
    )

    second_case_resp = client.post(
        "/api/cases",
        json={"bundle_id": "bundle_a_unpartitioned_estate", "case_name": "Cached Case"},
    )
    assert second_case_resp.status_code == 201
    second_docs = {d["filename"]: d for d in second_case_resp.json()["documents"]}
    assert second_docs[first_doc["filename"]]["cache_hit"] is True
    assert second_docs[first_doc["filename"]]["extraction"]["extracted_fields"]["document_number"] == "1482/1994"

    # Record a cure event
    cure_resp = client.post(
        f"/api/cases/{case_id}/cures",
        json={
            "cure_id": "CURE-01",
            "discrepancy_id": "DISC-A-01",
            "action": "Submitted Legal Heirship Certificate application",
            "status_after": "IN_PROGRESS",
            "actor": "Credit Officer",
        },
    )
    assert cure_resp.status_code == 201
    assert cure_resp.json()["cure_id"] == "CURE-01"

    detail_resp = client.get(f"/api/cases/{case_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["status"] == "CURE_IN_PROGRESS"
    assert len(detail_resp.json()["cure_events"]) == 1


def test_temenos_bridge_example_and_enums() -> None:
    example_path = PROJECT_ROOT / "data" / "schemas" / "temenos_collateral_bridge.example.json"
    raw = json.loads(example_path.read_text(encoding="utf-8"))
    bridge = TemenosCollateralBridgePayload.model_validate(raw)
    dumped = bridge.model_dump(mode="json")
    assert dumped["caseReference"] == "BUNDLE_A_UNPARTITIONED_ESTATE"
    assert dumped["collateralAssessment"]["bankabilityScore"] == 34
    assert len(DiscrepancyCategory) == 7
    assert {s.value for s in LegalHeirStatus} == {
        "LIVING_RESIDENT",
        "LIVING_ABSENT_OVERSEAS",
        "DECEASED",
        "SOLE_OWNER",
    }


def test_stub_agent_raises_phase2_error() -> None:
    agent = StubDocumentExtractionAgent()
    with pytest.raises(Phase2NotImplementedError):
        asyncio.run(agent.extract(Path("dummy.pdf"), "dummy.pdf"))


def test_google_genai_response_schema_compatible() -> None:
    from google.genai import types

    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=GeminiLandDocumentExtraction,
    )
    assert cfg.response_schema is GeminiLandDocumentExtraction
