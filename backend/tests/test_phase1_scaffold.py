"""Phase 1.5 verification tests for Landtitle AI backend alignment & PS1 coverage."""

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

from backend.app import db
from backend.app.agents.interfaces import (
    Phase2NotImplementedError,
    StubDocumentExtractionAgent,
    StubReadinessScorerAgent,
)
from backend.app.config import PROJECT_ROOT, get_settings
from backend.app.main import create_app
from backend.app.privacy import build_neutral_doc_alias, neutral_display_label
from backend.app.schemas import (
    BundleDocType,
    CanonicalProperty,
    CaseType,
    CollateralStatus,
    DiscrepancyCategory,
    DiscrepancySeverity,
    DocumentType,
    FamilyDocumentSummary,
    GeminiLandDocumentExtraction,
    HeirStatus,
    Jurisdiction,
    PillarReadiness,
    ReadinessFlag,
    ReadinessOverallStatus,
    ResolutionTrack,
    SiloType,
    TitleReadinessAssessment,
    DisputeDelayRisk,
)


class _GTDocumentEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    filename: str
    doc_type: BundleDocType
    holder_silo: Optional[SiloType] = None
    issue_date: str
    key_claims: Dict[str, Any] = Field(default_factory=dict)


class _GTHeirEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str
    relationship: str
    status: HeirStatus
    consent_obtained: bool
    notes: Optional[str] = None


class _GTDiscrepancyEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    discrepancy_id: str
    category: DiscrepancyCategory
    severity: DiscrepancySeverity
    resolution_track: Optional[ResolutionTrack] = None
    summary: str
    conflicting_sources: List[str] = Field(default_factory=list)
    remediation_action: str


class _GTExpectedOutcome(BaseModel):
    model_config = ConfigDict(extra="ignore")
    discrepancy_count: int = Field(..., ge=0)
    collateral_status: CollateralStatus
    bankability_score: int = Field(..., ge=0, le=100)


class BundleGroundTruthValidation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    bundle_id: str
    case_name: str
    case_type: CaseType
    language_detected: List[str] = Field(default_factory=list)
    jurisdiction: Jurisdiction
    canonical_property: CanonicalProperty
    legal_heirs: List[_GTHeirEntry] = Field(default_factory=list)
    documents: List[_GTDocumentEntry] = Field(default_factory=list)
    discrepancies: List[_GTDiscrepancyEntry] = Field(default_factory=list)
    expected_outcome: _GTExpectedOutcome

REVEALING_TERMS = [
    "unregistered",
    "unmutated",
    "rival_claim",
    "conflict",
    "aligned",
    "faded",
    "tamil_only",
    "moneylender",
    "unpartitioned_estate",
    "boundary_drift",
    "clean_control",
    "heavily_entangled_estate",
]


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_landtitle.db"
    uploads_dir = tmp_path / "uploads"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOADS_DIR", str(uploads_dir))
    monkeypatch.setenv("GEMINI_API_KEYS", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEYS", "")
    monkeypatch.setenv("OPENROUTER_API_KEYS", "")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("NEW_API_KEY", "")
    monkeypatch.setenv("OPENROUTER_ENABLED", "false")
    monkeypatch.setenv("SEED_CACHE_ON_STARTUP", "false")
    get_settings.cache_clear()
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    get_settings.cache_clear()


def test_all_four_bundles_ground_truth_validate() -> None:
    bundles_dir = PROJECT_ROOT / "data" / "bundles"
    bundle_dirs = sorted(p for p in bundles_dir.iterdir() if p.is_dir())
    assert len(bundle_dirs) == 4

    for bdir in bundle_dirs:
        gt_path = bdir / "ground_truth.json"
        assert gt_path.is_file()
        raw = json.loads(gt_path.read_text(encoding="utf-8"))
        validated = BundleGroundTruthValidation.model_validate(raw)
        assert validated.bundle_id == bdir.name
        assert validated.expected_outcome.discrepancy_count == len(validated.discrepancies)

    assert len(CaseType) == 4
    assert len(DiscrepancyCategory) == 12
    assert {s.value for s in HeirStatus} == {
        "LIVING_RESIDENT",
        "LIVING_ABSENT_DOMESTIC",
        "LIVING_ABSENT_OVERSEAS",
        "DECEASED",
        "SOLE_OWNER",
    }


def test_google_genai_response_schema_compatible() -> None:
    from google.genai import types

    cfg_extract = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=GeminiLandDocumentExtraction,
    )
    cfg_summary = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=FamilyDocumentSummary,
    )
    assert cfg_extract.response_schema is GeminiLandDocumentExtraction
    assert cfg_summary.response_schema is FamilyDocumentSummary


def test_neutral_alias_masking_strips_revealing_terms() -> None:
    alias = build_neutral_doc_alias(6, ".png")
    assert alias == "document_06.png"

    for bundle_id in (
        "bundle_a_unpartitioned_estate",
        "bundle_b_boundary_drift",
        "bundle_c_clean_control",
        "bundle_d_heavily_entangled_estate",
    ):
        for idx, dtype in enumerate(
            ["UNREGISTERED_KOORCHIT", "VAO_ADANGAL", "LAWYER_NOTICE_AND_CIVIL_SUIT"],
            start=1,
        ):
            label = neutral_display_label(bundle_id, idx, dtype)
            lowered = label.lower()
            for forbidden in REVEALING_TERMS:
                assert forbidden not in lowered, f"Leaked '{forbidden}' in '{label}'"


def test_health_and_cors_endpoints(client: TestClient) -> None:
    for path in ("/api/health", "/health"):
        resp = client.get(path, headers={"Origin": "http://localhost:5173"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["app"] == "Landtitle AI"
        assert body["db_status"] == "ok"
        assert body["bundle_count"] == 4
        assert body["gemini_configured"] is False
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_bundles_neutral_labels_and_no_leaked_answers(client: TestClient) -> None:
    resp = client.get("/api/bundles")
    assert resp.status_code == 200
    bundles = resp.json()
    assert len(bundles) == 4

    for b in bundles:
        assert "ground_truth_summary" not in b
        assert "discrepancies" not in b
        assert "expected_outcome" not in b
        assert "bankability_score" not in b
        lowered_name = b["display_name"].lower()
        for forbidden in REVEALING_TERMS:
            assert forbidden not in lowered_name

        detail_resp = client.get(f"/api/bundles/{b['bundle_id']}")
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["document_count"] == len(detail["documents"])
        for doc in detail["documents"]:
            assert doc["neutral_alias"].startswith("document_")
            for forbidden in REVEALING_TERMS:
                assert forbidden not in doc["display_label"].lower()
            assert doc["static_url"].startswith(f"/static/bundles/{b['bundle_id']}/")

    static_resp = client.get(
        "/static/bundles/bundle_d_heavily_entangled_estate/03_vao_adangal_tamil_only_2025.png"
    )
    assert static_resp.status_code == 200
    assert len(static_resp.content) > 0


def test_upload_endpoint_saves_to_temp_uploads_and_masks_alias(client: TestClient) -> None:
    tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    resp = client.post(
        "/api/cases/upload",
        data={"case_name": "Family Upload Test"},
        files=[("files", ("unregistered_rival_claim_scan.png", tiny_png, "image/png"))],
    )
    assert resp.status_code == 201
    case_data = resp.json()
    assert case_data["case_name"] == "Family Upload Test"
    assert len(case_data["documents"]) == 1
    doc = case_data["documents"][0]
    assert doc["neutral_alias"] == "document_01.png"
    assert len(doc["sha256"]) == 64
    assert "rival_claim" not in doc["display_label"].lower()
    assert Path(doc["file_path"]).is_file()


def test_case_co_heir_patch_readiness_cures_run_and_removed_legacy_route(
    client: TestClient,
) -> None:
    create_resp = client.post(
        "/api/cases",
        json={"bundle_id": "bundle_d_heavily_entangled_estate"},
    )
    assert create_resp.status_code == 201
    case_data = create_resp.json()
    case_id = case_data["case_id"]
    assert len(case_data["documents"]) == 8
    assert case_data["co_heirs"] == []

    # Run endpoint returns 503 when no API keys are configured; removed legacy bridge route returns 404
    assert client.post(f"/api/cases/{case_id}/run").status_code == 503
    removed_bridge_path = f"/api/cases/{case_id}/" + "tem" + "enos-bridge"
    assert client.get(removed_bridge_path).status_code == 404
    assert client.get(f"/api/cases/{case_id}/readiness").status_code == 404

    # Create a co-heir via POST and PATCH discussion status
    created_heir = client.post(
        f"/api/cases/{case_id}/co-heirs",
        json={
            "name": "V. Senthil",
            "relationship": "Son",
            "status": "LIVING_ABSENT_OVERSEAS",
            "estimated_share_label": "1/5 undivided share",
            "preferred_language": "ta",
        },
    )
    assert created_heir.status_code == 201
    target_heir = created_heir.json()["heir"]
    patch_resp = client.patch(
        f"/api/cases/{case_id}/co-heirs/{target_heir['heir_id']}",
        json={
            "discussion_status": "BRIEF_SHARED",
            "estimated_share_label": "1/5 undivided share",
            "preferred_language": "ta",
            "discussion_summary_en": "Shared plain-language Tamil summary over call.",
            "notes": "Requested copy of 1983 Sale Deed.",
        },
    )
    assert patch_resp.status_code == 200
    updated_heir = patch_resp.json()
    assert updated_heir["discussion_status"] == "BRIEF_SHARED"
    assert updated_heir["estimated_share_label"] == "1/5 undivided share"

    co_heirs_resp = client.get(f"/api/cases/{case_id}/co-heirs")
    assert co_heirs_resp.status_code == 200
    fetched = next(h for h in co_heirs_resp.json() if h["heir_id"] == target_heir["heir_id"])
    assert fetched["discussion_status"] == "BRIEF_SHARED"

    # Persist a TitleReadinessAssessment and verify /readiness returns it
    sample_readiness = TitleReadinessAssessment(
        case_id=case_id,
        title_readiness_score=16,
        overall_status=ReadinessOverallStatus.AUTHORITY_ESCALATION_REQUIRED,
        collateral_status=CollateralStatus.COLLATERAL_REJECT,
        fair_sale_readiness=PillarReadiness(
            score=15,
            status="BLOCKED",
            blocking_issues=["Active suit O.S. 184/2025"],
            unlock_steps=["Resolve O.S. 184/2025"],
        ),
        inheritance_readiness=PillarReadiness(
            score=18,
            status="BLOCKED",
            blocking_issues=["3 omitted heirs/branches"],
            unlock_steps=["Obtain Legal Heirship Certificate"],
        ),
        bank_pledge_readiness=PillarReadiness(
            score=12,
            status="REJECTED",
            blocking_issues=["Uncancelled 1998 cooperative mortgage"],
            unlock_steps=["Register Discharge Receipt"],
        ),
        dispute_delay_risk=DisputeDelayRisk(
            risk_level="CRITICAL_HIGH",
            informal_credit_exposure_note="Private lender 36% p.a. demand",
            resolution_path_type=ResolutionTrack.CIVIL_COURT_MATTER,
        ),
        detected_flags=[
            ReadinessFlag(
                code="RIVAL_OWNERSHIP_CLAIM_COURT",
                severity=DiscrepancySeverity.CRITICAL,
                resolution_track=ResolutionTrack.CIVIL_COURT_MATTER,
                detail="Active civil suit O.S. 184/2025.",
            )
        ],
        cure_checklist=["Resolve O.S. 184/2025"],
        resolution_path=["Sub-Court Poonamallee adjudication"],
        authority_dossier_required=True,
    )
    db.save_readiness_assessment(
        get_settings().resolved_database_path,
        case_id=case_id,
        title_readiness_score=sample_readiness.title_readiness_score,
        overall_status=sample_readiness.overall_status.value,
        collateral_status=sample_readiness.collateral_status.value,
        assessment=sample_readiness.model_dump(mode="json"),
    )

    readiness_resp = client.get(f"/api/cases/{case_id}/readiness")
    assert readiness_resp.status_code == 200
    assert readiness_resp.json()["overall_status"] == "AUTHORITY_ESCALATION_REQUIRED"
    assert readiness_resp.json()["authority_dossier_required"] is True

    # Record a cure event
    cure_resp = client.post(
        f"/api/cases/{case_id}/cures",
        json={
            "cure_id": "CURE-D-01",
            "discrepancy_id": "DISC-D-07",
            "action": "Requested PACCS loan payoff statement",
            "status_after": "IN_PROGRESS",
            "actor": "V. Murugan",
        },
    )
    assert cure_resp.status_code == 201
    assert client.get(f"/api/cases/{case_id}").json()["status"] == "CURE_IN_PROGRESS"


def test_stub_agents_raise_phase2_error() -> None:
    agent1 = StubDocumentExtractionAgent()
    agent5 = StubReadinessScorerAgent()
    with pytest.raises(Phase2NotImplementedError):
        asyncio.run(agent1.extract_and_summarize(Path("dummy.pdf"), "document_01.pdf"))
    with pytest.raises(Phase2NotImplementedError):
        asyncio.run(
            agent5.score_readiness(
                "CASE-1", None, None, None, []  # type: ignore[arg-type]
            )
        )
