"""Unit and integration tests for LLMRouter, deterministic Agent 3 checks, and Agent 5 scorer."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.app import db
from backend.app.agents.discrepancy_auditor import run_deterministic_audit_checks
from backend.app.agents.readiness_scorer import (
    DeterministicReadinessScorer,
    is_authority_resolution_evidence,
)
from backend.app.config import get_settings
from backend.app.llm_client import LLMQuotaExhaustedError, LLMRouter
from backend.app.main import create_app
from backend.app.schemas import (
    AuditResultPayload,
    BoundariesNSEW,
    CoHeirDiscussionStatus,
    CollateralStatus,
    CureAction,
    CureEventRecord,
    CureStatus,
    DiscrepancyCategory,
    DiscrepancyItem,
    DiscrepancySeverity,
    DocumentType,
    EncumbranceEntry,
    ExtractedExtent,
    ExtractedFields,
    ExtractedParty,
    GeminiLandDocumentExtraction,
    HeirStatus,
    LegalHeirRecord,
    ReadinessOverallStatus,
    ResolutionTrack,
    TitleLineageGraph,
)


class _DummyOutput(BaseModel):
    answer: str


class _FakeGeminiClient:
    def __init__(self, key: str, behaviors: dict[str, Any], calls: List[str]) -> None:
        self.key = key
        self.behaviors = behaviors
        self.calls = calls
        self.models = self

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        del model, contents, config
        self.calls.append(self.key)
        behavior = self.behaviors[self.key]
        if isinstance(behavior, Exception):
            raise behavior
        return SimpleNamespace(text=behavior)


def test_llm_router_round_robin_and_429_cooldown(tmp_path: Path) -> None:
    calls: List[str] = []
    behaviors = {
        "k1": RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded"),
        "k2": '{"answer": "from_k2"}',
        "k3": '{"answer": "from_k3"}',
    }
    now = [100.0]
    router = LLMRouter(
        gemini_keys=["k1", "k2", "k3"],
        groq_keys=[],
        time_fn=lambda: now[0],
        gemini_client_factory=lambda key: _FakeGeminiClient(key, behaviors, calls),
    )

    # First call hits k1 (429 -> 60s cooldown), immediately rotates to k2
    res1 = router.generate_text_structured_sync(
        prompt="hello",
        model_cls=_DummyOutput,
        stage="s1",
    )
    assert res1.answer == "from_k2"
    assert router.last_provider_used == "gemini"
    assert router.last_key_slot == "gemini:key#2"

    # Second call rotates to k3, skipping cooled-down k1
    res2 = router.generate_text_structured_sync(
        prompt="hello",
        model_cls=_DummyOutput,
        stage="s2",
    )
    assert res2.answer == "from_k3"
    assert router.last_key_slot == "gemini:key#3"

    # Third call still skips k1 while t < 160.0 and lands on k2
    res3 = router.generate_text_structured_sync(
        prompt="hello",
        model_cls=_DummyOutput,
        stage="s3",
    )
    assert res3.answer == "from_k2"
    assert calls == ["k1", "k2", "k3", "k2"]

    # After cooldown expires (t >= 160.0) and k1 recovers, cursor continues round-robin (k3 -> k1)
    now[0] = 165.0
    behaviors["k1"] = '{"answer": "from_k1_recovered"}'
    res4 = router.generate_text_structured_sync(
        prompt="hello",
        model_cls=_DummyOutput,
        stage="s4",
    )
    assert res4.answer == "from_k3"
    res5 = router.generate_text_structured_sync(
        prompt="hello",
        model_cls=_DummyOutput,
        stage="s5",
    )
    assert res5.answer == "from_k1_recovered"
    assert router.last_key_slot == "gemini:key#1"


def test_llm_router_gemini_to_groq_failover_with_json_repair() -> None:
    gemini_calls: List[str] = []
    groq_attempts = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        groq_attempts[0] += 1
        if groq_attempts[0] == 1:
            # First attempt returns malformed JSON missing 'answer' field -> triggers repair retry
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"wrong_field": 123}'}}]},
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"answer": "repaired_groq"}'}}]},
        )

    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    router = LLMRouter(
        gemini_keys=["g1"],
        groq_keys=["q1"],
        gemini_client_factory=lambda key: _FakeGeminiClient(
            key, {"g1": RuntimeError("429 quota")}, gemini_calls
        ),
        http_client=mock_http,
    )

    out = router.generate_text_structured_sync(
        prompt="test failover",
        model_cls=_DummyOutput,
        stage="audit",
    )
    assert out.answer == "repaired_groq"
    assert groq_attempts[0] == 2
    assert router.last_provider_used == "groq"
    assert router.last_key_slot == "groq:key#1"
    assert router.stage_trace["audit"]["fallback_used"] is True


def test_llm_router_multimodal_is_gemini_only(tmp_path: Path) -> None:
    img_path = tmp_path / "sample.png"
    img_path.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    )
    # Even with Groq keys configured, multimodal must never route to Groq
    router = LLMRouter(
        gemini_keys=[],
        groq_keys=["groq-key-1"],
    )
    with pytest.raises(LLMQuotaExhaustedError):
        router.generate_multimodal_structured_sync(
            file_path=img_path,
            prompt="read image",
            model_cls=_DummyOutput,
        )


def test_agent3_deterministic_python_checks() -> None:
    extractions = [
        GeminiLandDocumentExtraction(
            source_file="document_01.pdf",
            document_type=DocumentType.SALE_DEED,
            language_detected=["en"],
            extracted_fields=ExtractedFields(
                old_survey_numbers=["88/2"],
                extent=ExtractedExtent(acres=1.40),
                boundaries_nsew=BoundariesNSEW(north="Old S.No. 88/1 (Muthusamy)"),
            ),
            anomalies_observed=[],
        ),
        GeminiLandDocumentExtraction(
            source_file="document_02.pdf",
            document_type=DocumentType.PATTA_CHITTA,
            language_detected=["ta", "en"],
            extracted_fields=ExtractedFields(
                resurvey_numbers=["119/4A"],
                extent=ExtractedExtent(acres=1.33),
                parties=[
                    ExtractedParty(
                        role="Pattadar",
                        name="K. Subramaniyan",
                        status_note="Deceased 2011; unmutated",
                    )
                ],
            ),
            anomalies_observed=["Unmutated patta in deceased name"],
        ),
        GeminiLandDocumentExtraction(
            source_file="document_03.png",
            document_type=DocumentType.VAO_ADANGAL,
            language_detected=["ta"],
            extracted_fields=ExtractedFields(
                handwritten_margin_notes=["Annual kist Rs. 140; unpaid kist arrears Rs. 420"],
            ),
            anomalies_observed=[],
        ),
        GeminiLandDocumentExtraction(
            source_file="document_04.pdf",
            document_type=DocumentType.ENCUMBRANCE_CERTIFICATE,
            language_detected=["en"],
            extracted_fields=ExtractedFields(
                encumbrance_entries=[
                    EncumbranceEntry(
                        doc_no_year="3915/2008",
                        nature="Simple Mortgage",
                        executant="K. Subramanian",
                        claimant="Tambaram PACCS",
                        amount_inr=350000.0,
                        discharge_recorded=False,
                    ),
                    EncumbranceEntry(
                        doc_no_year="2219/2014",
                        nature="General Power of Attorney (GPA)",
                        executant="V. Murugan",
                        claimant="S. Gunasekaran",
                        discharge_recorded=False,
                    ),
                ]
            ),
            anomalies_observed=[],
        ),
        GeminiLandDocumentExtraction(
            source_file="document_05.png",
            document_type=DocumentType.FMB_SKETCH,
            language_detected=["en"],
            extracted_fields=ExtractedFields(
                resurvey_numbers=["119/4A"],
                boundaries_nsew=BoundariesNSEW(north="S.No. 120/2 (Poramboke Canal)"),
            ),
            anomalies_observed=["Conflict on northern canal boundary"],
        ),
        GeminiLandDocumentExtraction(
            source_file="document_06.png",
            document_type=DocumentType.PRIVATE_SALE_MEMO,
            language_detected=["ta"],
            extracted_fields=ExtractedFields(
                handwritten_margin_notes=["Unregistered cash sale memo Rs. 9,00,000"],
            ),
            anomalies_observed=[],
        ),
    ]
    lineage = TitleLineageGraph(
        case_id="CASE-DET",
        patta_mutated=False,
        years_unmutated=15,
    )
    det = run_deterministic_audit_checks(extractions, lineage)
    cats = {d.category for d in det.discrepancies}
    assert DiscrepancyCategory.AREA_EXTENT_DRIFT in cats
    assert DiscrepancyCategory.SURVEY_RESURVEY_CORRELATION_GAP in cats
    assert DiscrepancyCategory.BOUNDARY_NEIGHBOR_CONFLICT in cats
    assert DiscrepancyCategory.UNRELEASED_MORTGAGE_ENCUMBRANCE in cats
    assert DiscrepancyCategory.UNAUTHORIZED_GPA_OR_PARTIAL_SALE in cats
    assert DiscrepancyCategory.UNMUTATED_DECEASED_PATTADAR in cats
    assert DiscrepancyCategory.UNREGISTERED_CHAIN_TRANSFER in cats
    assert len(det.kist_notes) == 1
    assert "3.0 yrs" in det.kist_notes[0]
    assert len(det.silo_completeness) == 4


def test_agent5_deterministic_3_pillar_scoring_and_court_guard() -> None:
    scorer = DeterministicReadinessScorer()

    # 1. Clean control
    clean_audit = AuditResultPayload(
        audit_id="AUD-CLEAN",
        case_id="CASE-CLEAN",
        discrepancy_count=0,
        discrepancies=[],
        cure_actions=[],
        created_at="2026-12-17T00:00:00Z",
    )
    clean_heirs = [
        LegalHeirRecord(
            heir_id="H1",
            name="S. Anitha",
            relationship="Sole Owner",
            status=HeirStatus.SOLE_OWNER,
            consent_obtained=True,
            discussion_status=CoHeirDiscussionStatus.CONSENTED,
        )
    ]
    clean_r = scorer.score_sync(
        case_id="CASE-CLEAN",
        financial_context=None,
        canonical_property=None,
        audit_payload=clean_audit,
        co_heirs=clean_heirs,
    )
    assert 90 <= clean_r.title_readiness_score <= 98
    assert clean_r.overall_status == ReadinessOverallStatus.READY
    assert clean_r.collateral_status == CollateralStatus.COLLATERAL_ELIGIBLE

    # 2. Boundary drift (sole owner -> inheritance pillar stays high!)
    drift_audit = AuditResultPayload(
        audit_id="AUD-DRIFT",
        case_id="CASE-DRIFT",
        discrepancy_count=2,
        discrepancies=[
            DiscrepancyItem(
                discrepancy_id="D1",
                category=DiscrepancyCategory.SURVEY_RESURVEY_CORRELATION_GAP,
                severity=DiscrepancySeverity.HIGH,
                resolution_track=ResolutionTrack.REVENUE_AUTHORITY_DECISION,
                summary="Missing correlation",
                remediation_action="Get A-Register extract",
            ),
            DiscrepancyItem(
                discrepancy_id="D2",
                category=DiscrepancyCategory.BOUNDARY_NEIGHBOR_CONFLICT,
                severity=DiscrepancySeverity.CRITICAL,
                resolution_track=ResolutionTrack.REVENUE_AUTHORITY_DECISION,
                summary="Northern canal mismatch",
                remediation_action="Surveyor verification",
            ),
        ],
        created_at="2026-12-17T00:00:00Z",
    )
    drift_r = scorer.score_sync(
        case_id="CASE-DRIFT",
        financial_context=None,
        canonical_property=None,
        audit_payload=drift_audit,
        co_heirs=clean_heirs,
    )
    assert 45 <= drift_r.title_readiness_score <= 60
    assert drift_r.inheritance_readiness.score >= 85
    assert drift_r.fair_sale_readiness.score < 60

    # 3. Curable unpartitioned estate -> score lifts strongly as cures & consent land
    unpart_audit = AuditResultPayload(
        audit_id="AUD-A",
        case_id="CASE-A",
        discrepancy_count=4,
        discrepancies=[
            DiscrepancyItem(
                discrepancy_id="DA1",
                category=DiscrepancyCategory.UNMUTATED_DECEASED_PATTADAR,
                severity=DiscrepancySeverity.CRITICAL,
                resolution_track=ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL,
                summary="Deceased pattadar",
                remediation_action="Mutate patta",
            ),
            DiscrepancyItem(
                discrepancy_id="DA2",
                category=DiscrepancyCategory.AREA_EXTENT_DRIFT,
                severity=DiscrepancySeverity.HIGH,
                resolution_track=ResolutionTrack.REVENUE_AUTHORITY_DECISION,
                summary="0.07 acre drift",
                remediation_action="Survey demarcation",
            ),
            DiscrepancyItem(
                discrepancy_id="DA3",
                category=DiscrepancyCategory.ABSENT_CO_HEIR_UNPARTITIONED,
                severity=DiscrepancySeverity.CRITICAL,
                resolution_track=ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL,
                summary="Absent co-heir",
                remediation_action="Register partition deed",
            ),
            DiscrepancyItem(
                discrepancy_id="DA4",
                category=DiscrepancyCategory.UNRELEASED_MORTGAGE_ENCUMBRANCE,
                severity=DiscrepancySeverity.CRITICAL,
                resolution_track=ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL,
                summary="Uncancelled mortgage",
                remediation_action="Register discharge",
            ),
        ],
        cure_actions=[
            CureAction(cure_id="C1", discrepancy_id="DA1", title="Mutate", action_description="Mutate patta"),
            CureAction(cure_id="C3", discrepancy_id="DA3", title="Partition", action_description="Partition deed"),
            CureAction(cure_id="C4", discrepancy_id="DA4", title="Discharge", action_description="Discharge receipt"),
        ],
        created_at="2026-12-17T00:00:00Z",
    )
    unpart_heirs = [
        LegalHeirRecord(
            heir_id="HA1",
            name="S. Raghavan",
            relationship="Son",
            status=HeirStatus.LIVING_RESIDENT,
            consent_obtained=True,
        ),
        LegalHeirRecord(
            heir_id="HA2",
            name="D. Meenakshi",
            relationship="Daughter",
            status=HeirStatus.LIVING_ABSENT_OVERSEAS,
            consent_obtained=False,
        ),
    ]
    before_r = scorer.score_sync(
        case_id="CASE-A",
        financial_context=None,
        canonical_property=None,
        audit_payload=unpart_audit,
        co_heirs=unpart_heirs,
    )
    assert 25 <= before_r.title_readiness_score <= 42

    unpart_heirs[1].consent_obtained = True
    cures = [
        CureEventRecord(
            event_id="E1",
            case_id="CASE-A",
            cure_id="C1",
            discrepancy_id="DA1",
            action="Patta mutated",
            status_after=CureStatus.COMPLETED,
            actor="Owner",
            created_at="2026-12-17T01:00:00Z",
        ),
        CureEventRecord(
            event_id="E2",
            case_id="CASE-A",
            cure_id="C3",
            discrepancy_id="DA3",
            action="Partition registered",
            status_after=CureStatus.COMPLETED,
            actor="Owner",
            created_at="2026-12-17T01:05:00Z",
        ),
        CureEventRecord(
            event_id="E3",
            case_id="CASE-A",
            cure_id="C4",
            discrepancy_id="DA4",
            action="Discharge registered",
            status_after=CureStatus.COMPLETED,
            actor="Owner",
            created_at="2026-12-17T01:10:00Z",
        ),
    ]
    after_r = scorer.score_sync(
        case_id="CASE-A",
        financial_context=None,
        canonical_property=None,
        audit_payload=unpart_audit,
        co_heirs=unpart_heirs,
        cure_events=cures,
    )
    assert after_r.title_readiness_score >= before_r.title_readiness_score + 40

    # 4. Civil Court matter cannot be checkbox auto-cleared without resolution evidence
    court_audit = AuditResultPayload(
        audit_id="AUD-D",
        case_id="CASE-D",
        discrepancy_count=1,
        discrepancies=[
            DiscrepancyItem(
                discrepancy_id="DD11",
                category=DiscrepancyCategory.RIVAL_OWNERSHIP_CLAIM_COURT,
                severity=DiscrepancySeverity.CRITICAL,
                resolution_track=ResolutionTrack.CIVIL_COURT_MATTER,
                summary="Active civil suit O.S. 184/2025",
                remediation_action="Await Sub-Court decree",
            )
        ],
        cure_actions=[
            CureAction(
                cure_id="CD11",
                discrepancy_id="DD11",
                title="Suit Resolution",
                action_description="Obtain decree",
                resolution_track=ResolutionTrack.CIVIL_COURT_MATTER,
            )
        ],
        created_at="2026-12-17T00:00:00Z",
    )
    bogus_cure = [
        CureEventRecord(
            event_id="EC1",
            case_id="CASE-D",
            cure_id="CD11",
            discrepancy_id="DD11",
            action="Clicked checkbox",
            status_after=CureStatus.COMPLETED,
            actor="User",
            evidence_note="checked",
            created_at="2026-12-17T01:00:00Z",
        )
    ]
    still_blocked = scorer.score_sync(
        case_id="CASE-D",
        financial_context=None,
        canonical_property=None,
        audit_payload=court_audit,
        co_heirs=clean_heirs,
        cure_events=bogus_cure,
    )
    assert still_blocked.overall_status == ReadinessOverallStatus.AUTHORITY_ESCALATION_REQUIRED
    assert is_authority_resolution_evidence("Final decree passed in O.S. 184/2025") is True
    assert is_authority_resolution_evidence("checked") is False


def test_api_court_cure_guard_and_petition_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "api_guard.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("GEMINI_API_KEYS", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEYS", "")
    monkeypatch.setenv("OPENROUTER_API_KEYS", "")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("NEW_API_KEY", "")
    monkeypatch.setenv("OPENROUTER_ENABLED", "false")
    get_settings.cache_clear()

    app = create_app()
    with TestClient(app) as client:
        case_resp = client.post("/api/cases/from-bundle/bundle_d_heavily_entangled_estate")
        assert case_resp.status_code == 201
        case_data = case_resp.json()
        case_id = case_data["case_id"]
        assert len(case_data["documents"]) == 8
        assert case_data["documents"][0]["neutral_alias"] == "document_01.pdf"

        # Seed audit + petition artifact directly in DB to verify API court guard & download
        audit = AuditResultPayload(
            audit_id="AUD-TEST",
            case_id=case_id,
            discrepancy_count=1,
            discrepancies=[
                DiscrepancyItem(
                    discrepancy_id="DISC-COURT",
                    category=DiscrepancyCategory.RIVAL_OWNERSHIP_CLAIM_COURT,
                    severity=DiscrepancySeverity.CRITICAL,
                    resolution_track=ResolutionTrack.CIVIL_COURT_MATTER,
                    summary="Active O.S. 184/2025",
                    remediation_action="Await court decree",
                )
            ],
            cure_actions=[
                CureAction(
                    cure_id="CURE-COURT",
                    discrepancy_id="DISC-COURT",
                    title="Court Resolution",
                    action_description="Await decree",
                    resolution_track=ResolutionTrack.CIVIL_COURT_MATTER,
                )
            ],
            created_at="2026-12-17T00:00:00Z",
        )
        db.save_audit_result(
            db_file,
            case_id=case_id,
            pipeline_mode="TEST",
            discrepancy_count=1,
            audit_payload=audit.model_dump(mode="json"),
        )
        db.save_case_artifact(
            db_file,
            case_id=case_id,
            artifact_type="advocate_court_dossier",
            title="Advocate Court Dossier",
            content_markdown="# Dossier\nPrepared for counsel.",
        )

        # Attempting to complete Civil Court cure without court decree evidence -> 422
        blocked = client.post(
            f"/api/cases/{case_id}/cures",
            json={
                "cure_id": "CURE-COURT",
                "discrepancy_id": "DISC-COURT",
                "action": "Checked off",
                "status_after": "COMPLETED",
                "evidence_note": "done",
            },
        )
        assert blocked.status_code == 422

        # With valid court order/decree reference -> 201 and readiness recomputed
        allowed = client.post(
            f"/api/cases/{case_id}/cures",
            json={
                "cure_id": "CURE-COURT",
                "discrepancy_id": "DISC-COURT",
                "action": "Filed Sub-Court decree",
                "status_after": "COMPLETED",
                "evidence_note": "Final Decree dated 2026-11-10 in O.S. 184/2025",
            },
        )
        assert allowed.status_code == 201
        assert client.get(f"/api/cases/{case_id}/readiness").json()["overall_status"] == "READY"

        # Download petition markdown
        dl = client.get(f"/api/cases/{case_id}/petitions/advocate_court_dossier?download=true")
        assert dl.status_code == 200
        assert "text/markdown" in dl.headers["content-type"]
        assert "# Dossier" in dl.text

    get_settings.cache_clear()


def test_manual_add_co_heir_and_upload_file_stream_security(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "coheir_stream.db"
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
    get_settings.cache_clear()

    tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    app = create_app()
    with TestClient(app) as client:
        up = client.post(
            "/api/cases/upload",
            data={"case_name": "Custom Upload Case"},
            files=[("files", ("scan.png", tiny_png, "image/png"))],
        )
        assert up.status_code == 201
        case_data = up.json()
        case_id = case_data["case_id"]
        doc = case_data["documents"][0]
        assert doc["static_url"] == f"/api/cases/{case_id}/documents/{doc['id']}/file"

        # Stream uploaded file safely
        stream_resp = client.get(doc["static_url"])
        assert stream_resp.status_code == 200
        assert stream_resp.headers["content-type"].startswith("image/png")
        assert stream_resp.content == tiny_png

        # Seed clean audit -> score 96 READY, then manually report omitted overseas co-heir
        audit = AuditResultPayload(
            audit_id="AUD-UP",
            case_id=case_id,
            discrepancy_count=0,
            discrepancies=[],
            cure_actions=[],
            created_at="2026-12-17T00:00:00Z",
        )
        db.save_audit_result(
            db_file,
            case_id=case_id,
            pipeline_mode="TEST",
            discrepancy_count=0,
            audit_payload=audit.model_dump(mode="json"),
        )
        add_heir = client.post(
            f"/api/cases/{case_id}/co-heirs",
            json={
                "name": "K. Malathi",
                "relationship": "Sister",
                "status": "LIVING_ABSENT_OVERSEAS",
                "estimated_share_label": "1/3 undivided share",
                "preferred_language": "ta",
                "notes": "Omitted from koorchit; residing in Singapore.",
            },
        )
        assert add_heir.status_code == 201
        body = add_heir.json()
        assert body["heir"]["discussion_status"] == "NOT_CONTACTED"
        assert body["heir"]["consent_obtained"] is False
        assert body["readiness"]["overall_status"] == "BLOCKED_HOLD"
        assert body["readiness"]["title_readiness_score"] < 96

        # Path traversal guard: tampering file_path outside uploads/<case_id> must return 403
        outside_file = tmp_path / "secret.png"
        outside_file.write_bytes(tiny_png)
        with db.get_connection(db_file) as conn:
            conn.execute(
                "UPDATE case_documents SET file_path = ? WHERE id = ?",
                (str(outside_file), doc["id"]),
            )
        blocked = client.get(doc["static_url"])
        assert blocked.status_code == 403

    get_settings.cache_clear()


def test_case_status_pipeline_cache_and_upload_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    from backend.app.agents.cure_planner import CurePlanningOutput, DraftedArtifactItem
    from backend.app.agents.discrepancy_auditor import AuditSynthesisOutput
    from backend.app.agents.lineage_graph import ExtractedHeirCandidate, LineageSynthesisOutput
    from backend.app.agents.orchestrator import PIPELINE_VERSION, PipelineOrchestrator
    from backend.app.agents.silo_extractor import DocumentExtractionBundle
    from backend.app.schemas import FamilyDocumentSummary, RegisterComparisonRow, SiloType

    db_file = tmp_path / "pipeline_cache_test.db"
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
    get_settings.cache_clear()

    tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    app = create_app()
    with TestClient(app) as client:
        # 1. Upload arbitrary PNG with zero ground_truth.json
        up1 = client.post(
            "/api/cases/upload",
            data={"case_name": "Arbitrary Upload A"},
            files=[("files", ("custom_scan.png", tiny_png, "image/png"))],
        )
        assert up1.status_code == 201
        cid1 = up1.json()["case_id"]

        # Initial /status must be IDLE with empty stage_progress
        st_init = client.get(f"/api/cases/{cid1}/status")
        assert st_init.status_code == 200
        assert st_init.json()["current_stage"] == "IDLE"

        # 2. Run orchestrator using stubbed router responses (no ground_truth involved)
        class _FakeRouter:
            last_key_slot = "gemini:key#1"
            stage_trace = {"agent1": {"provider": "gemini", "key_slot": "gemini:key#1"}}

            async def generate_multimodal_structured(self, *, file_path, prompt, model_cls, **kwargs):
                del file_path, prompt, model_cls, kwargs
                return DocumentExtractionBundle(
                    extraction=GeminiLandDocumentExtraction(
                        source_file="document_01.png",
                        document_type=DocumentType.PATTA_CHITTA,
                        language_detected=["ta", "en"],
                        extracted_fields=ExtractedFields(
                            patta_number="999",
                            survey_numbers=["12/1"],
                            extent=ExtractedExtent(acres=1.0),
                            parties=[ExtractedParty(role="Pattadar", name="A. Kumar")],
                        ),
                        anomalies_observed=[],
                    ),
                    family_summary=FamilyDocumentSummary(
                        document_purpose_en="Patta extract",
                        document_purpose_ta="பட்டா நகல்",
                        plain_summary_en="Recorded in A. Kumar's name.",
                        plain_summary_ta="ஏ. குமார் பெயரில் உள்ளது.",
                        key_terms_explained=[],
                    ),
                )

            async def generate_text_structured(self, *, model_cls, **kwargs):
                del kwargs
                if model_cls is LineageSynthesisOutput:
                    return LineageSynthesisOutput(
                        heirs=[
                            ExtractedHeirCandidate(
                                name="A. Kumar",
                                relationship="Self",
                                status=HeirStatus.SOLE_OWNER,
                                consent_obtained=True,
                            )
                        ],
                        patta_mutated=True,
                    )
                if model_cls is AuditSynthesisOutput:
                    return AuditSynthesisOutput(
                        register_rows=[
                            RegisterComparisonRow(
                                source_alias="document_01.png",
                                display_label="Document 01",
                                silo=SiloType.TALUK_OFFICE,
                                document_type="PATTA_CHITTA",
                                owner_name="A. Kumar",
                                survey_number="12/1",
                                extent_acres=1.0,
                                is_consistent=True,
                            )
                        ],
                        discrepancies=[],
                    )
                if model_cls is CurePlanningOutput:
                    return CurePlanningOutput(
                        cure_actions=[],
                        co_heir_brief_en="Aligned.",
                        co_heir_brief_ta="சரியாக உள்ளது.",
                        artifacts=[
                            DraftedArtifactItem(
                                artifact_type="tahsildar_mutation_petition",
                                title="Petition",
                                content_markdown="# Petition",
                            )
                        ],
                    )
                raise AssertionError(f"Unexpected model {model_cls}")

        orch = PipelineOrchestrator(settings=get_settings(), router=_FakeRouter())  # type: ignore[arg-type]
        asyncio.run(orch.run_case(cid1, use_cache=True))

        st_done = client.get(f"/api/cases/{cid1}/status").json()
        assert st_done["current_stage"] == "DONE"
        assert len(st_done["stage_progress"]) == 5
        assert st_done["stage_progress"][-1]["stage"] == "AGENT_5_SCORE"
        assert st_done["stage_progress"][-1]["elapsed_ms"] >= 1

        # 3. Upload identical bytes into a second case and verify /run?use_cache=true hits pipeline_cache even with empty API keys!
        up2 = client.post(
            "/api/cases/upload",
            data={"case_name": "Arbitrary Upload B"},
            files=[("files", ("another_name.png", tiny_png, "image/png"))],
        )
        assert up2.status_code == 201
        cid2 = up2.json()["case_id"]

        cached_run = client.post(f"/api/cases/{cid2}/run?use_cache=true")
        assert cached_run.status_code == 200
        body2 = cached_run.json()
        assert body2["current_stage"] == "DONE"
        assert body2["stage_progress"][0]["status"] == "CACHED"
        assert body2["stage_progress"][-1]["status"] == "DONE"
        assert body2["latest_readiness"]["title_readiness_score"] == 96

        # 4. Bypassing cache (?use_cache=false) when keys are empty must return 503
        bypass_run = client.post(f"/api/cases/{cid2}/run?use_cache=false")
        assert bypass_run.status_code == 503

    get_settings.cache_clear()


def test_deterministic_deceased_pattadar_absent_heir_and_kist_separation() -> None:
    extractions = [
        GeminiLandDocumentExtraction(
            source_file="document_02.pdf",
            document_type=DocumentType.PATTA_CHITTA,
            language_detected=["ta", "en"],
            extracted_fields=ExtractedFields(
                patta_number="814",
                parties=[ExtractedParty(role="Registered Pattadar", name="K. Subramaniyan")],
            ),
            anomalies_observed=[],
        ),
        GeminiLandDocumentExtraction(
            source_file="document_03.png",
            document_type=DocumentType.VAO_ADANGAL,
            language_detected=["ta"],
            extracted_fields=ExtractedFields(
                patta_number="814",
                handwritten_margin_notes=[
                    "பட்டாதாரர் K. Subramanian இறந்துவிட்டார் (12/03/2011).",
                    "பட்டா 814-ல் வாரிசு மாற்றம் செய்யப்படவில்லை! (No Legal Heir mutation done!)",
                    "4-வது வாரிசு D. Meenakshi (Singapore - ABSENT) சம்மதம் இல்லை.",
                    "நிலுவை கஸ்து Rs. 420/- (பசலி 1432-1434).",
                ],
            ),
            anomalies_observed=[],
        ),
        GeminiLandDocumentExtraction(
            source_file="document_04.pdf",
            document_type=DocumentType.ENCUMBRANCE_CERTIFICATE,
            language_detected=["en"],
            extracted_fields=ExtractedFields(
                encumbrance_entries=[
                    EncumbranceEntry(
                        doc_no_year="3915/2008",
                        nature="Simple Mortgage",
                        executant="K. Subramanian",
                        claimant="Tambaram PACCS",
                        discharge_recorded=False,
                    )
                ]
            ),
        ),
        GeminiLandDocumentExtraction(
            source_file="document_06.png",
            document_type=DocumentType.FAMILY_KOORCHIT,
            language_detected=["ta", "en"],
            extracted_fields=ExtractedFields(),
        ),
    ]
    # Simulate failover case where patta_mutated returned None
    lineage = TitleLineageGraph(case_id="CASE-SAFE", patta_mutated=None)
    det = run_deterministic_audit_checks(extractions, lineage)
    by_cat = {d.category: d for d in det.discrepancies}
    assert DiscrepancyCategory.UNMUTATED_DECEASED_PATTADAR in by_cat
    assert DiscrepancyCategory.ABSENT_CO_HEIR_UNPARTITIONED in by_cat
    assert DiscrepancyCategory.UNRELEASED_MORTGAGE_ENCUMBRANCE in by_cat
    assert len(det.kist_notes) == 1
    assert "kist" not in by_cat[DiscrepancyCategory.UNRELEASED_MORTGAGE_ENCUMBRANCE].summary.lower()


def test_sanitize_artifact_markdown_removes_stray_bold() -> None:
    from backend.app.agents.cure_planner import sanitize_artifact_markdown

    raw = (
        "**Respected Sir/Madam,\n\n"
        "Subject: **Request for Patta Mutation**\n\n"
        "Please **verify records and submit **Doc 01**."
    )
    cleaned = sanitize_artifact_markdown(raw)
    assert cleaned.startswith("Respected Sir/Madam,")
    assert "**Request for Patta Mutation**" in cleaned
    assert "**Doc 01**" in cleaned
    for para in cleaned.split("\n\n"):
        assert para.count("**") % 2 == 0


def test_decoupled_extraction_cache_vs_pipeline_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    from backend.app.agents.cure_planner import CurePlanningOutput, DraftedArtifactItem
    from backend.app.agents.discrepancy_auditor import AuditSynthesisOutput
    from backend.app.agents.lineage_graph import ExtractedHeirCandidate, LineageSynthesisOutput
    from backend.app.agents.orchestrator import PipelineOrchestrator
    from backend.app.agents.silo_extractor import DocumentExtractionBundle, EXTRACTOR_VERSION
    from backend.app.schemas import FamilyDocumentSummary, RegisterComparisonRow, SiloType

    db_file = tmp_path / "decoupled_cache.db"
    uploads_dir = tmp_path / "uploads"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOADS_DIR", str(uploads_dir))
    monkeypatch.setenv("OPENROUTER_ENABLED", "false")
    monkeypatch.setenv("GEMINI_FLASH_MODEL", "gemini-3.5-flash-lite")
    get_settings.cache_clear()

    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02\x08\x02\x00\x00\x00\xfd\xd4\x9as"
    app = create_app()
    with TestClient(app) as client:
        up1 = client.post(
            "/api/cases/upload",
            data={"case_name": "Upload Run 1"},
            files=[("files", ("doc_a.png", png_bytes, "image/png"))],
        )
        cid1 = up1.json()["case_id"]
        up2 = client.post(
            "/api/cases/upload",
            data={"case_name": "Upload Run 2"},
            files=[("files", ("doc_b.png", png_bytes, "image/png"))],
        )
        cid2 = up2.json()["case_id"]

        mm_calls = [0]
        text_calls = [0]

        class _CountingRouter:
            last_key_slot = "gemini:key#1"
            stage_trace = {"agent1": {"provider": "gemini", "key_slot": "gemini:key#1"}}

            def generate_multimodal_structured_sync(self, **kwargs):
                del kwargs
                mm_calls[0] += 1
                return DocumentExtractionBundle(
                    extraction=GeminiLandDocumentExtraction(
                        source_file="document_01.png",
                        document_type=DocumentType.PATTA_CHITTA,
                        language_detected=["ta", "en"],
                        extracted_fields=ExtractedFields(
                            patta_number="500",
                            survey_numbers=["44/1"],
                            extent=ExtractedExtent(acres=1.0),
                            parties=[ExtractedParty(role="Pattadar", name="S. Rani")],
                        ),
                    ),
                    family_summary=FamilyDocumentSummary(
                        document_purpose_en="Patta extract",
                        document_purpose_ta="பட்டா நகல்",
                        plain_summary_en="Sole owner S. Rani.",
                        plain_summary_ta="எஸ். ராணி பெயரில் உள்ளது.",
                    ),
                )

            async def generate_text_structured(self, *, model_cls, **kwargs):
                del kwargs
                text_calls[0] += 1
                if model_cls is LineageSynthesisOutput:
                    return LineageSynthesisOutput(
                        heirs=[
                            ExtractedHeirCandidate(
                                name="S. Rani",
                                relationship="Self",
                                status=HeirStatus.SOLE_OWNER,
                                consent_obtained=True,
                            )
                        ],
                        patta_mutated=True,
                    )
                if model_cls is AuditSynthesisOutput:
                    return AuditSynthesisOutput(
                        register_rows=[
                            RegisterComparisonRow(
                                source_alias="document_01.png",
                                display_label="Document 01",
                                silo=SiloType.TALUK_OFFICE,
                                document_type="PATTA_CHITTA",
                                owner_name="S. Rani",
                                survey_number="44/1",
                                extent_acres=1.0,
                                is_consistent=True,
                            )
                        ],
                        discrepancies=[],
                    )
                if model_cls is CurePlanningOutput:
                    return CurePlanningOutput(
                        cure_actions=[],
                        co_heir_brief_en="Clean.",
                        co_heir_brief_ta="சுத்தமான பட்டா.",
                        artifacts=[
                            DraftedArtifactItem(
                                artifact_type="tahsildar_mutation_petition",
                                title="Petition",
                                content_markdown="# Clean",
                            )
                        ],
                    )
                raise AssertionError(model_cls)

        orch = PipelineOrchestrator(settings=get_settings(), router=_CountingRouter())  # type: ignore[arg-type]
        # Run 1 (cold): 1 multimodal + 3 text calls
        asyncio.run(orch.run_case(cid1, use_cache=False, force_reextract=False))
        assert mm_calls[0] == 1
        assert text_calls[0] == 3

        # Run 2 (use_cache=False, force_reextract=False): reuses Agent 1 extraction_cache (same model/version/sha) while running Agents 2-4 live!
        asyncio.run(orch.run_case(cid2, use_cache=False, force_reextract=False))
        assert mm_calls[0] == 1
        assert text_calls[0] == 6

        # If model changes, extraction_cache for old model does NOT match -> re-runs Agent 1!
        monkeypatch.setenv("GEMINI_FLASH_MODEL", "gemini-3-flash-preview")
        get_settings.cache_clear()
        orch_other_model = PipelineOrchestrator(settings=get_settings(), router=_CountingRouter())  # type: ignore[arg-type]
        asyncio.run(orch_other_model.run_case(cid2, use_cache=False, force_reextract=False))
        assert mm_calls[0] == 2

        # force_reextract=True bypasses extraction_cache even on matching model
        monkeypatch.setenv("GEMINI_FLASH_MODEL", "gemini-3.5-flash-lite")
        get_settings.cache_clear()
        row = db.get_cached_extraction_by_sha256(
            db_file,
            db.list_case_documents(db_file, cid2)[0]["sha256"],
            extractor_version=EXTRACTOR_VERSION,
            model_name="gemini-3-flash-preview",
        )
        assert row is not None
        orch2 = PipelineOrchestrator(settings=get_settings(), router=_CountingRouter())  # type: ignore[arg-type]
        asyncio.run(orch2.run_case(cid2, use_cache=False, force_reextract=True))
        assert mm_calls[0] == 3

    get_settings.cache_clear()


def test_openrouter_config_new_api_key_fallback_and_toggle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app.config import Settings

    monkeypatch.setenv("OPENROUTER_API_KEYS", "")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("NEW_API_KEY", "   or-test-key-from-env   ")
    monkeypatch.setenv("OPENROUTER_ENABLED", "true")
    cfg = Settings(_env_file=None)
    assert cfg.openrouter_keys_list == ["or-test-key-from-env"]
    assert cfg.openrouter_configured is True
    assert cfg.OPENROUTER_MODEL == "google/gemini-3-flash-preview"

    monkeypatch.setenv("OPENROUTER_ENABLED", "false")
    cfg_off = Settings(_env_file=None)
    assert cfg_off.openrouter_keys_list == ["or-test-key-from-env"]
    assert cfg_off.openrouter_configured is False


def test_openrouter_multimodal_base64_payload_and_headers(tmp_path: Path) -> None:
    tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    img_path = tmp_path / "scan.png"
    img_path.write_bytes(tiny_png)

    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = {k.lower(): v for k, v in request.headers.items()}
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"answer": "vision_ok"}'}}]},
        )

    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    router = LLMRouter(
        openrouter_keys=["or-key-1"],
        openrouter_enabled=True,
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_model="google/gemini-3-flash-preview",
        gemini_keys=[],
        groq_keys=["q1"],
        http_client=mock_http,
    )
    out = router.generate_multimodal_structured_sync(
        file_path=img_path,
        prompt="Read scan",
        model_cls=_DummyOutput,
        stage="agent1:scan",
    )
    assert out.answer == "vision_ok"
    assert router.last_provider_used == "openrouter"
    assert router.last_key_slot == "openrouter:key#1"
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer or-key-1"
    assert captured["headers"]["http-referer"] == "https://landtitle.ai"
    assert captured["headers"]["x-title"] == "Landtitle AI"
    assert captured["body"]["model"] == "google/gemini-3-flash-preview"
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert captured["body"]["max_tokens"] == 8192
    assert "thinking_config" not in captured["body"]
    assert "temperature" not in captured["body"]
    assert "top_p" not in captured["body"]
    user_content = captured["body"]["messages"][1]["content"]
    assert isinstance(user_content, list)
    assert user_content[0]["type"] == "text"
    assert user_content[1]["type"] == "image_url"
    assert user_content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_openrouter_to_gemini_to_groq_failover_and_repair(tmp_path: Path) -> None:
    tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    img_path = tmp_path / "scan2.png"
    img_path.write_bytes(tiny_png)

    or_attempts = [0]
    groq_attempts = [0]
    gemini_calls: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "openrouter.ai" in url:
            or_attempts[0] += 1
            if or_attempts[0] == 1:
                # 402 triggers 60s cooldown + immediate fallback on text call
                return httpx.Response(402, json={"error": {"message": "credits exhausted"}})
            if or_attempts[0] == 2:
                # Code fence stripping + JSON repair retry on schema mismatch
                return httpx.Response(
                    200,
                    json={"choices": [{"message": {"content": "```json\n{\"bad\": 1}\n```"}}]},
                )
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "```json\n{\"answer\": \"repaired_or\"}\n```"}}]},
            )
        # Groq call
        groq_attempts[0] += 1
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"answer": "from_groq_fallback"}'}}]},
        )

    now = [100.0]
    mock_http = httpx.Client(transport=httpx.MockTransport(handler))

    # 1. Text failover: OpenRouter (402) -> Gemini (succeeds)
    router1 = LLMRouter(
        openrouter_keys=["or-1"],
        openrouter_enabled=True,
        gemini_keys=["g-1"],
        groq_keys=["q-1"],
        time_fn=lambda: now[0],
        gemini_client_factory=lambda key: _FakeGeminiClient(
            key, {"g-1": '{"answer": "from_gemini_fallback"}'}, gemini_calls
        ),
        http_client=mock_http,
    )
    t1 = router1.generate_text_structured_sync(prompt="hello", model_cls=_DummyOutput, stage="s1")
    assert t1.answer == "from_gemini_fallback"
    assert router1.last_provider_used == "gemini"
    assert groq_attempts[0] == 0

    # 2. Still on 60s cooldown (t=110): OpenRouter skipped, Gemini 429 -> Groq succeeds
    now[0] = 110.0
    router1._gemini_slots[0].cooldown_until = 0.0
    router_t2 = LLMRouter(
        openrouter_keys=["or-1"],
        openrouter_enabled=True,
        gemini_keys=["g-1"],
        groq_keys=["q-1"],
        time_fn=lambda: now[0],
        gemini_client_factory=lambda key: _FakeGeminiClient(
            key, {"g-1": RuntimeError("429 quota")}, gemini_calls
        ),
        http_client=mock_http,
    )
    router_t2._openrouter_slots[0].cooldown_until = 160.0
    t2 = router_t2.generate_text_structured_sync(prompt="hello2", model_cls=_DummyOutput, stage="s2")
    assert t2.answer == "from_groq_fallback"
    assert router_t2.last_provider_used == "groq"

    # 3. OpenRouter JSON fence + repair retry succeeds on fresh router after cooldown
    now[0] = 200.0
    router3 = LLMRouter(
        openrouter_keys=["or-1"],
        openrouter_enabled=True,
        gemini_keys=[],
        groq_keys=[],
        time_fn=lambda: now[0],
        http_client=mock_http,
    )
    t3 = router3.generate_text_structured_sync(prompt="repair", model_cls=_DummyOutput, stage="s3")
    assert t3.answer == "repaired_or"
    assert router3.last_provider_used == "openrouter"

    # 4. Multimodal never falls back to Groq even when OpenRouter and Gemini fail
    def fail_or(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "rate limit"}})

    router_mm = LLMRouter(
        openrouter_keys=["or-1"],
        openrouter_enabled=True,
        gemini_keys=["g-1"],
        groq_keys=["q-1"],
        gemini_client_factory=lambda key: _FakeGeminiClient(
            key, {"g-1": RuntimeError("429 quota")}, gemini_calls
        ),
        http_client=httpx.Client(transport=httpx.MockTransport(fail_or)),
    )
    with pytest.raises(LLMQuotaExhaustedError):
        router_mm.generate_multimodal_structured_sync(
            file_path=img_path, prompt="read", model_cls=_DummyOutput
        )


def test_from_bundle_reuse_existing_avoids_duplicate_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "reuse_bundle.db"
    uploads_dir = tmp_path / "uploads"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOADS_DIR", str(uploads_dir))
    get_settings.cache_clear()

    app = create_app()
    with TestClient(app) as client:
        # 1. Create initial bundle case (not yet completed -> reuse_existing=true creates a fresh one once)
        r1 = client.post("/api/cases/from-bundle/bundle_c_clean_control?reuse_existing=true")
        assert r1.status_code == 201
        cid1 = r1.json()["case_id"]
        assert len(client.get("/api/cases").json()) == 1

        # 2. Mark case as completed with persisted audit & readiness
        db.save_audit_result(
            db_file,
            case_id=cid1,
            pipeline_mode="CACHED_DOCSET",
            discrepancy_count=0,
            audit_payload={
                "audit_id": "AUD-REUSE-1",
                "case_id": cid1,
                "pipeline_mode": "CACHED_DOCSET",
                "discrepancy_count": 0,
                "language_detected": ["ta", "en"],
                "discrepancies": [],
                "cure_actions": [],
                "created_at": db.utc_now_iso(),
            },
        )
        db.save_readiness_assessment(
            db_file,
            case_id=cid1,
            title_readiness_score=96,
            overall_status=ReadinessOverallStatus.READY.value,
            collateral_status=CollateralStatus.COLLATERAL_ELIGIBLE.value,
            assessment={
                "case_id": cid1,
                "title_readiness_score": 96,
                "overall_status": "READY",
                "collateral_status": "COLLATERAL_ELIGIBLE",
                "fair_sale_readiness": {"score": 96, "status": "READY", "blocking_issues": [], "unlock_steps": []},
                "inheritance_readiness": {"score": 96, "status": "READY", "blocking_issues": [], "unlock_steps": []},
                "bank_pledge_readiness": {"score": 96, "status": "READY", "blocking_issues": [], "unlock_steps": []},
                "dispute_delay_risk": {
                    "risk_level": "LOW",
                    "resolution_path_type": "ADMINISTRATIVE_OR_CONSENSUAL",
                },
                "resolution_path": ["ADMINISTRATIVE_OR_CONSENSUAL"],
                "authority_dossier_required": False,
                "legal_disclaimer": "Disclaimer",
            },
        )
        db.update_case_stage(
            db_file,
            cid1,
            current_stage="DONE",
            stage_progress=[],
            run_mode="LIVE",
        )

        # 3. Reopening with reuse_existing=true must return cid1 (HTTP 200) and NOT increase cases count!
        r2 = client.post("/api/cases/from-bundle/bundle_c_clean_control?reuse_existing=true")
        assert r2.status_code == 200
        assert r2.json()["case_id"] == cid1
        assert len(client.get("/api/cases").json()) == 1

    get_settings.cache_clear()


def test_upload_order_filename_independent_content_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    from backend.app.agents.cure_planner import CurePlanningOutput, DraftedArtifactItem
    from backend.app.agents.discrepancy_auditor import AuditSynthesisOutput
    from backend.app.agents.lineage_graph import ExtractedHeirCandidate, LineageSynthesisOutput
    from backend.app.agents.orchestrator import PipelineOrchestrator
    from backend.app.agents.silo_extractor import DocumentExtractionBundle
    from backend.app.schemas import FamilyDocumentSummary, RegisterComparisonRow, SiloType

    db_file = tmp_path / "order_independent_cache.db"
    uploads_dir = tmp_path / "uploads"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOADS_DIR", str(uploads_dir))
    monkeypatch.setenv("OPENROUTER_ENABLED", "false")
    monkeypatch.setenv("GEMINI_FLASH_MODEL", "gemini-3.5-flash-lite")
    get_settings.cache_clear()

    bytes_a = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    bytes_b = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02\x08\x02\x00\x00\x00\xfd\xd4\x9as"
    bytes_b_modified = bytes_b[:-1] + b"\x00"

    mm_calls = [0]

    class _StubRouter:
        last_key_slot = "gemini:key#1"
        last_model_used = "gemini-3.5-flash-lite"
        stage_trace = {"agent1": {"provider": "gemini", "key_slot": "gemini:key#1", "model": "gemini-3.5-flash-lite"}}

        def generate_multimodal_structured_sync(self, **kwargs):
            mm_calls[0] += 1
            prompt = kwargs.get("prompt", "")
            src = "document_02.png" if "document_02.png" in prompt else "document_01.png"
            return DocumentExtractionBundle(
                extraction=GeminiLandDocumentExtraction(
                    source_file=src,
                    document_type=DocumentType.PATTA_CHITTA,
                    language_detected=["ta", "en"],
                    extracted_fields=ExtractedFields(
                        patta_number="123",
                        survey_numbers=["50/1"],
                        extent=ExtractedExtent(acres=1.0),
                        parties=[ExtractedParty(role="Pattadar", name="S. Anitha")],
                    ),
                ),
                family_summary=FamilyDocumentSummary(
                    document_purpose_en="Patta extract",
                    document_purpose_ta="பட்டா நகல்",
                    plain_summary_en="Recorded in S. Anitha's name.",
                    plain_summary_ta="எஸ். அனிதா பெயரில் உள்ளது.",
                ),
            )

        async def generate_text_structured(self, *, model_cls, **kwargs):
            del kwargs
            if model_cls is LineageSynthesisOutput:
                return LineageSynthesisOutput(
                    heirs=[
                        ExtractedHeirCandidate(
                            name="S. Anitha",
                            relationship="Self",
                            status=HeirStatus.SOLE_OWNER,
                            consent_obtained=True,
                        )
                    ],
                    patta_mutated=True,
                )
            if model_cls is AuditSynthesisOutput:
                return AuditSynthesisOutput(
                    register_rows=[
                        RegisterComparisonRow(
                            source_alias="document_01.png",
                            display_label="Document 01",
                            silo=SiloType.TALUK_OFFICE,
                            document_type="PATTA_CHITTA",
                            owner_name="S. Anitha",
                            survey_number="50/1",
                            extent_acres=1.0,
                            is_consistent=True,
                        ),
                        RegisterComparisonRow(
                            source_alias="document_02.png",
                            display_label="Document 02",
                            silo=SiloType.TALUK_OFFICE,
                            document_type="PATTA_CHITTA",
                            owner_name="S. Anitha",
                            survey_number="50/1",
                            extent_acres=1.0,
                            is_consistent=True,
                        ),
                    ],
                    discrepancies=[],
                )
            if model_cls is CurePlanningOutput:
                return CurePlanningOutput(
                    cure_actions=[],
                    co_heir_brief_en="Clean.",
                    co_heir_brief_ta="சுத்தமான பட்டா.",
                    artifacts=[
                        DraftedArtifactItem(
                            artifact_type="tahsildar_mutation_petition",
                            title="Petition",
                            content_markdown="# Clean",
                        )
                    ],
                )
            raise AssertionError(model_cls)

    app = create_app()
    with TestClient(app) as client:
        # Non-doc-only upload is rejected 400 cleanly without orphan DB rows
        bad_up = client.post(
            "/api/cases/upload",
            files=[("files", ("notes.json", b"{}", "application/json"))],
        )
        assert bad_up.status_code == 400
        assert len(client.get("/api/cases").json()) == 0

        # Upload 1: Folder A prefix, order [A, B]
        up1 = client.post(
            "/api/cases/upload",
            files=[
                ("files", ("folder_alpha/sub/01_first.png", bytes_a, "image/png")),
                ("files", ("folder_alpha/sub/02_second.png", bytes_b, "image/png")),
            ],
        )
        assert up1.status_code == 201
        cid1 = up1.json()["case_id"]
        assert [d["filename"] for d in up1.json()["documents"]] == ["01_first.png", "02_second.png"]

        orch = PipelineOrchestrator(settings=get_settings(), router=_StubRouter())  # type: ignore[arg-type]
        asyncio.run(orch.run_case(cid1, use_cache=True, force_reextract=False))
        assert mm_calls[0] == 2

        # Upload 2: Different folder prefix, reversed order [B, A], renamed files + extra .json skipped
        up2 = client.post(
            "/api/cases/upload",
            files=[
                ("files", ("folder_beta/ground_truth.json", b"{}", "application/json")),
                ("files", ("folder_beta/renamed_x.png", bytes_b, "image/png")),
                ("files", ("folder_beta\\nested\\renamed_y.png", bytes_a, "image/png")),
            ],
        )
        assert up2.status_code == 201
        cid2 = up2.json()["case_id"]
        assert len(up2.json()["documents"]) == 2
        assert [d["filename"] for d in up2.json()["documents"]] == ["renamed_x.png", "renamed_y.png"]

        hash1 = db.compute_doc_set_sha256([d["sha256"] for d in db.list_case_documents(db_file, cid1)])
        hash2 = db.compute_doc_set_sha256([d["sha256"] for d in db.list_case_documents(db_file, cid2)])
        assert hash1 == hash2

        res2 = asyncio.run(orch.run_case(cid2, use_cache=True, force_reextract=False))
        # Pipeline cache hit -> 0 additional multimodal calls!
        assert mm_calls[0] == 2
        assert res2["audit"].pipeline_mode == "CACHED_DOCSET"
        assert res2["readiness"].title_readiness_score == 96

        # Upload 3: Modify 1 byte in file B -> doc_set_sha256 misses cache -> live Agent 1 extraction
        up3 = client.post(
            "/api/cases/upload",
            files=[
                ("files", ("folder_gamma/01.png", bytes_a, "image/png")),
                ("files", ("folder_gamma/02.png", bytes_b_modified, "image/png")),
            ],
        )
        assert up3.status_code == 201
        cid3 = up3.json()["case_id"]
        hash3 = db.compute_doc_set_sha256([d["sha256"] for d in db.list_case_documents(db_file, cid3)])
        assert hash3 != hash1

        asyncio.run(orch.run_case(cid3, use_cache=True, force_reextract=False))
        # bytes_a hits extraction_cache; bytes_b_modified triggers 1 fresh multimodal call -> total 3!
        assert mm_calls[0] == 3

    get_settings.cache_clear()
