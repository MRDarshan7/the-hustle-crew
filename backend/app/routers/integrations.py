"""Versioned /api/v1 partner REST routes for Landtitle AI."""

from __future__ import annotations

import asyncio
import gc
import hashlib
import json
import re
import shutil
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)

from .. import db
from ..agents.orchestrator import PipelineOrchestrator
from ..api_auth import (
    AuthenticatedClient,
    require_post_rate_limit,
    require_read_rate_limit,
)
from ..config import Settings, get_settings
from ..crypto import (
    ENCRYPTION_ALGORITHM,
    DocumentValidationError,
    EnvelopeCryptoError,
    encrypt_document,
    get_cached_kek_cipher,
    validate_document_magic_bytes,
)
from ..pqc_signer import (
    PQCSignerError,
    build_signed_dossier_manifest,
    get_signing_public_key_info,
)
from ..privacy import build_neutral_doc_alias, neutral_display_label
from ..schemas import CaseStatus, PillarReadiness, TitleReadinessAssessment
from ..schemas_integration import (
    AssessmentListItem,
    AssessmentListResponse,
    AssessmentPurpose,
    AssessmentReportResponse,
    AssessmentStatus,
    AssessmentStatusResponse,
    AssessmentSubmitResponse,
    DisputeDelaySummary,
    ErrorResponse,
    FindingSummary,
    LineageSummary,
    PillarSummary,
    SecuritySummary,
    SigningKeyResponse,
    WorkflowHint,
)
from .cases import SUPPORTED_ARTIFACT_SUFFIXES, _infer_document_type, _infer_silo

router = APIRouter(prefix="/api/v1", tags=["Integrations v1"])

# Serialize heavy LLM/PDF background execution so Render Free (512 MB RAM) never runs concurrent pools.
_PIPELINE_EXEC_LOCK = threading.Lock()

_STAGE_TO_USER_LABEL: Dict[str, str] = {
    "IDLE": "Queued",
    "AGENT_1_EXTRACT": "Extracting documents",
    "AGENT_2_LINEAGE": "Mapping lineage",
    "AGENT_3_AUDIT": "Auditing discrepancies",
    "AGENT_4_CURE": "Drafting cure plan",
    "AGENT_5_SCORE": "Scoring readiness",
    "DONE": "Completed",
    "FAILED": "Failed",
}

_PROTECTED_RESPONSES: Dict[int | str, Dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Missing X-API-Key header"},
    403: {"model": ErrorResponse, "description": "Invalid X-API-Key credentials"},
    429: {"model": ErrorResponse, "description": "Per-client rate limit exceeded"},
    503: {"model": ErrorResponse, "description": "Integration API or crypto service unavailable"},
}


def sanitize_partner_text(raw: Optional[str]) -> Optional[str]:
    """Strip internal provider names, key slots, Mode flags, or secrets from partner responses."""
    if raw is None:
        return None
    cleaned = str(raw)
    cleaned = re.sub(r"\b[a-z0-9_-]+:key#\d+\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bkey#\d+\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bmode\s*:\s*[a-z0-9_-]+\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(openrouter|gemini|groq)\b", "upstream_engine", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"sk-or-v1-[A-Za-z0-9_-]+", "[redacted]", cleaned)
    cleaned = re.sub(r"AIza[A-Za-z0-9_-]{10,}", "[redacted]", cleaned)
    cleaned = re.sub(r"gsk_[A-Za-z0-9_-]{10,}", "[redacted]", cleaned)
    cleaned = re.sub(r"\s*·\s*(?=·|$)", "", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned or None


def _sanitize_str_list(items: List[str]) -> List[str]:
    out: List[str] = []
    for item in items:
        s = sanitize_partner_text(item)
        if s:
            out.append(s)
    return out


def _select_focus_pillar(
    readiness: TitleReadinessAssessment, purpose: AssessmentPurpose
) -> PillarReadiness:
    if purpose == AssessmentPurpose.BANK_PLEDGE:
        return readiness.bank_pledge_readiness
    if purpose == AssessmentPurpose.FAIR_SALE:
        return readiness.fair_sale_readiness
    if purpose == AssessmentPurpose.PROPER_INHERITANCE:
        return readiness.inheritance_readiness
    pillars = (
        readiness.fair_sale_readiness,
        readiness.inheritance_readiness,
        readiness.bank_pledge_readiness,
    )
    return min(pillars, key=lambda p: p.score)


def _derive_workflow_hint(
    readiness: TitleReadinessAssessment, focus: PillarReadiness
) -> WorkflowHint:
    focus_status = (focus.status or "").upper()
    overall = readiness.overall_status.value
    if focus_status == "READY" and focus.score >= 80:
        return WorkflowHint.PROCEED_TO_LEGAL_OPINION
    if (
        overall == "AUTHORITY_ESCALATION_REQUIRED"
        or focus_status in {"AUTHORITY_ESCALATION_REQUIRED", "ESCALATED"}
        or (readiness.authority_dossier_required and focus.score < 30)
    ):
        return WorkflowHint.REFER_TO_COUNSEL
    return WorkflowHint.HOLD_FOR_CURES


def _pillar_to_summary(pillar: PillarReadiness) -> PillarSummary:
    return PillarSummary(
        score=pillar.score,
        status=pillar.status,
        blocking_issues=_sanitize_str_list(pillar.blocking_issues),
        unlock_steps=_sanitize_str_list(pillar.unlock_steps),
    )


def _build_submit_response(row: Dict[str, Any], *, replayed: bool) -> AssessmentSubmitResponse:
    aid = row["assessment_id"]
    return AssessmentSubmitResponse(
        assessment_id=aid,
        case_id=row["case_id"],
        reference_id=row.get("reference_id"),
        purpose=AssessmentPurpose(row["purpose"]),
        status=AssessmentStatus(row["status"]),
        replayed=replayed,
        status_url=f"/api/v1/assessments/{aid}",
        report_url=f"/api/v1/assessments/{aid}/report",
        manifest_url=f"/api/v1/assessments/{aid}/manifest",
        created_at=row["created_at"],
    )


def _execute_assessment_background(
    *,
    assessment_id: str,
    case_id: str,
    use_cache: bool,
    settings: Settings,
) -> None:
    """Serialized background worker guarded by _PIPELINE_EXEC_LOCK for 512 MB RAM safety."""
    db_path = settings.resolved_database_path
    with _PIPELINE_EXEC_LOCK:
        try:
            db.update_integration_assessment_status(
                db_path,
                assessment_id,
                status=AssessmentStatus.PROCESSING.value,
                progress_stage="Extracting documents",
                error_message=None,
            )
            orchestrator = PipelineOrchestrator(settings=settings)
            result = asyncio.run(
                orchestrator.run_case(
                    case_id, use_cache=use_cache, force_reextract=False
                )
            )
            case_after = db.get_case(db_path, case_id) or {}
            was_cached = case_after.get("run_mode") == "CACHED" or bool(
                result.get("cache_hit")
            )
            db.update_integration_assessment_status(
                db_path,
                assessment_id,
                status=AssessmentStatus.COMPLETED.value,
                progress_stage="Completed",
                error_message=None,
                cache_hit=was_cached,
            )
        except Exception as exc:
            safe_err = (
                sanitize_partner_text(f"{type(exc).__name__}: {exc}")
                or "Assessment processing failed."
            )
            db.update_integration_assessment_status(
                db_path,
                assessment_id,
                status=AssessmentStatus.FAILED.value,
                progress_stage="Failed",
                error_message=safe_err[:500],
            )
        finally:
            gc.collect()


@router.post(
    "/assessments",
    response_model=AssessmentSubmitResponse,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="createAssessment",
    responses={
        **_PROTECTED_RESPONSES,
        413: {"model": ErrorResponse, "description": "Upload payload exceeds size limit"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
async def create_assessment(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    reference_id: Optional[str] = Form(default=None),
    purpose: AssessmentPurpose = Form(default=AssessmentPurpose.ALL),
    use_cache: bool = Form(default=True),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    client: AuthenticatedClient = Depends(require_post_rate_limit),
    settings: Settings = Depends(get_settings),
) -> AssessmentSubmitResponse:
    """Submit a land record bundle for asynchronous 5-agent verification and readiness scoring."""
    cleaned_idem: Optional[str] = None
    if idempotency_key is not None:
        cleaned_idem = idempotency_key.strip()
        if not cleaned_idem:
            cleaned_idem = None
        elif len(cleaned_idem) > 128:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Idempotency-Key must not exceed 128 characters.",
            )

    db_path = settings.resolved_database_path
    if cleaned_idem is not None:
        existing = db.get_integration_assessment_by_idempotency(
            db_path, client.client_id, cleaned_idem
        )
        if existing is not None:
            return _build_submit_response(existing, replayed=True)

    if not files:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one PDF or image file must be provided.",
        )

    kek: Optional[bytes] = None
    kek_cipher = None
    if settings.ENCRYPTION_ENABLED:
        try:
            kek, kek_cipher = get_cached_kek_cipher(settings.LANDTITLE_MASTER_KEY)
        except EnvelopeCryptoError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

    max_bytes = max(1, settings.INTEGRATION_MAX_UPLOAD_MB) * 1024 * 1024
    case_id = f"CASE-{uuid4().hex[:10].upper()}"
    assessment_id = f"ASM-{uuid4().hex[:10].upper()}"
    upload_dir = settings.resolved_uploads_dir / case_id
    cleaned_ref = reference_id.strip()[:128] if reference_id and reference_id.strip() else None
    case_label = (
        f"Partner Assessment ({cleaned_ref})"
        if cleaned_ref
        else f"Partner Assessment ({assessment_id})"
    )

    def _ingest_files_memory_safe_sync() -> Dict[str, Any]:
        upload_dir.mkdir(parents=True, exist_ok=True)
        total_bytes_seen = 0
        supported_count = 0
        now = db.utc_now_iso()

        try:
            with db.get_connection(db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO cases (
                        case_id, bundle_id, case_name, case_type, status,
                        jurisdiction_json, financial_context_json, canonical_property_json,
                        language_detected_json, created_at, updated_at
                    )
                    VALUES (?, NULL, ?, NULL, ?, NULL, NULL, NULL, ?, ?, ?)
                    """,
                    (case_id, case_label, CaseStatus.CREATED.value, "[]", now, now),
                )

                seen_filenames: set[str] = set()
                for idx, upload in enumerate(files, start=1):
                    raw_name = (upload.filename or f"upload_{idx}.bin").replace("\\", "/")
                    orig_name = Path(raw_name).name or f"upload_{idx}.bin"
                    suffix = Path(orig_name).suffix.lower()
                    if suffix not in SUPPORTED_ARTIFACT_SUFFIXES:
                        continue

                    chunks: List[bytes] = []
                    upload.file.seek(0)
                    while True:
                        chunk = upload.file.read(65536)
                        if not chunk:
                            break
                        total_bytes_seen += len(chunk)
                        if total_bytes_seen > max_bytes:
                            raise HTTPException(
                                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                                detail=(
                                    f"Upload exceeds maximum allowed size of "
                                    f"{settings.INTEGRATION_MAX_UPLOAD_MB} MB."
                                ),
                            )
                        chunks.append(chunk)

                    content = b"".join(chunks)
                    chunks.clear()

                    try:
                        canonical_ext, _ = validate_document_magic_bytes(content, suffix)
                    except DocumentValidationError as exc:
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=f"Invalid document '{orig_name}': {exc}",
                        ) from exc

                    supported_count += 1
                    neutral_alias = build_neutral_doc_alias(supported_count, canonical_ext)
                    sha256 = hashlib.sha256(content).hexdigest()
                    doc_type = _infer_document_type(orig_name)
                    silo = _infer_silo(doc_type)
                    label = neutral_display_label(None, supported_count, doc_type)

                    unique_filename = orig_name
                    if unique_filename in seen_filenames:
                        unique_filename = f"{Path(orig_name).stem}_{supported_count}{canonical_ext}"
                    seen_filenames.add(unique_filename)

                    cur = conn.execute(
                        """
                        INSERT INTO case_documents (
                            case_id, filename, neutral_alias, display_label, silo,
                            file_path, sha256, document_type, extraction_json,
                            family_summary_json, cache_hit, is_encrypted, created_at
                        )
                        VALUES (?, ?, ?, ?, ?, NULL, ?, ?, NULL, NULL, 0, 0, ?)
                        """,
                        (
                            case_id,
                            unique_filename,
                            neutral_alias,
                            label,
                            silo,
                            sha256,
                            doc_type,
                            now,
                        ),
                    )
                    doc_id_int = int(cur.lastrowid)

                    if settings.ENCRYPTION_ENABLED and kek is not None:
                        blob = encrypt_document(
                            content,
                            kek,
                            case_id=case_id,
                            doc_id=str(doc_id_int),
                            key_version=settings.ENCRYPTION_KEY_VERSION,
                            kek_cipher=kek_cipher,
                        )
                        target_path = upload_dir / f"{neutral_alias}.enc"
                        target_path.write_bytes(blob.ciphertext)
                        cipher_size = len(blob.ciphertext)
                        conn.execute(
                            """
                            UPDATE case_documents
                            SET file_path = ?, is_encrypted = 1, enc_nonce_b64 = ?,
                                wrapped_dek_b64 = ?, wrap_nonce_b64 = ?, enc_key_version = ?,
                                enc_aad = ?, cipher_size_bytes = ?
                            WHERE id = ?
                            """,
                            (
                                str(target_path),
                                blob.nonce_b64,
                                blob.wrapped_dek_b64,
                                blob.wrap_nonce_b64,
                                blob.key_version,
                                blob.aad,
                                cipher_size,
                                doc_id_int,
                            ),
                        )
                        del blob
                    else:
                        target_path = upload_dir / neutral_alias
                        target_path.write_bytes(content)
                        conn.execute(
                            """
                            UPDATE case_documents
                            SET file_path = ?, is_encrypted = 0, cipher_size_bytes = ?
                            WHERE id = ?
                            """,
                            (str(target_path), len(content), doc_id_int),
                        )

                    del content

                if supported_count == 0:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="No supported document files found (PDF, PNG, JPG, WEBP, TIF).",
                    )

                conn.execute(
                    """
                    INSERT INTO integration_assessments (
                        assessment_id, client_id, reference_id, purpose,
                        idempotency_key, case_id, status, progress_stage,
                        error_message, cache_hit, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 'queued', 'Queued', NULL, 0, ?, ?)
                    """,
                    (
                        assessment_id,
                        client.client_id,
                        cleaned_ref,
                        purpose.value,
                        cleaned_idem,
                        case_id,
                        now,
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM integration_assessments WHERE assessment_id = ?",
                    (assessment_id,),
                ).fetchone()
                assert row is not None
                return db._row_to_integration_dict(row)
        except Exception:
            shutil.rmtree(upload_dir, ignore_errors=True)
            raise
        finally:
            gc.collect()

    created_row = await asyncio.to_thread(_ingest_files_memory_safe_sync)
    background_tasks.add_task(
        _execute_assessment_background,
        assessment_id=assessment_id,
        case_id=case_id,
        use_cache=use_cache,
        settings=settings,
    )
    return _build_submit_response(created_row, replayed=False)


@router.get(
    "/assessments",
    response_model=AssessmentListResponse,
    operation_id="listAssessments",
    responses=_PROTECTED_RESPONSES,
)
def list_assessments(
    limit: int = Query(default=20, ge=1, le=100),
    client: AuthenticatedClient = Depends(require_read_rate_limit),
    settings: Settings = Depends(get_settings),
) -> AssessmentListResponse:
    """List assessments owned by the authenticated caller, newest first."""
    rows = db.list_integration_assessments(
        settings.resolved_database_path, client.client_id, limit=limit
    )
    items = [
        AssessmentListItem(
            assessment_id=r["assessment_id"],
            case_id=r["case_id"],
            reference_id=r.get("reference_id"),
            purpose=AssessmentPurpose(r["purpose"]),
            status=AssessmentStatus(r["status"]),
            progress_stage=sanitize_partner_text(r.get("progress_stage")),
            cache_hit=bool(r.get("cache_hit")),
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )
        for r in rows
    ]
    return AssessmentListResponse(items=items, count=len(items))


def _require_owned_assessment(
    settings: Settings, assessment_id: str, client: AuthenticatedClient
) -> Dict[str, Any]:
    row = db.get_integration_assessment(
        settings.resolved_database_path, assessment_id, client.client_id
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Assessment '{assessment_id}' not found.",
        )
    return row


@router.get(
    "/assessments/{assessment_id}",
    response_model=AssessmentStatusResponse,
    operation_id="getAssessmentStatus",
    responses={
        **_PROTECTED_RESPONSES,
        404: {"model": ErrorResponse, "description": "Assessment not found"},
    },
)
def get_assessment_status(
    assessment_id: str,
    client: AuthenticatedClient = Depends(require_read_rate_limit),
    settings: Settings = Depends(get_settings),
) -> AssessmentStatusResponse:
    """Return current processing status and sanitized progress stage for an owned assessment."""
    row = _require_owned_assessment(settings, assessment_id, client)
    stage_label = row.get("progress_stage")
    if row["status"] in {AssessmentStatus.QUEUED.value, AssessmentStatus.PROCESSING.value}:
        snap = db.get_case_status_snapshot(settings.resolved_database_path, row["case_id"])
        if snap and snap.get("current_stage") in _STAGE_TO_USER_LABEL:
            mapped = _STAGE_TO_USER_LABEL[snap["current_stage"]]
            if row["status"] == AssessmentStatus.PROCESSING.value and mapped == "Queued":
                mapped = "Extracting documents"
            stage_label = mapped

    return AssessmentStatusResponse(
        assessment_id=row["assessment_id"],
        case_id=row["case_id"],
        reference_id=row.get("reference_id"),
        purpose=AssessmentPurpose(row["purpose"]),
        status=AssessmentStatus(row["status"]),
        progress_stage=sanitize_partner_text(stage_label),
        cache_hit=bool(row.get("cache_hit")),
        error_message=sanitize_partner_text(row.get("error_message")),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.get(
    "/assessments/{assessment_id}/report",
    response_model=AssessmentReportResponse,
    operation_id="getAssessmentReport",
    responses={
        **_PROTECTED_RESPONSES,
        404: {"model": ErrorResponse, "description": "Assessment not found"},
        409: {"model": ErrorResponse, "description": "Assessment not yet completed"},
    },
)
def get_assessment_report(
    assessment_id: str,
    client: AuthenticatedClient = Depends(require_read_rate_limit),
    settings: Settings = Depends(get_settings),
) -> AssessmentReportResponse:
    """Retrieve the typed 3-pillar readiness and discrepancy report for a completed assessment."""
    row = _require_owned_assessment(settings, assessment_id, client)
    if row["status"] != AssessmentStatus.COMPLETED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Assessment '{assessment_id}' is '{row['status']}' and not yet completed.",
        )

    db_path = settings.resolved_database_path
    case_id = row["case_id"]
    case_row = db.get_case(db_path, case_id)
    readiness_row = db.get_latest_readiness_assessment(db_path, case_id)
    audit_row = db.get_latest_audit_result(db_path, case_id)
    if case_row is None or readiness_row is None or audit_row is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Assessment '{assessment_id}' report artifacts are incomplete.",
        )

    readiness = TitleReadinessAssessment.model_validate(readiness_row["assessment"])
    audit_payload = audit_row["audit_payload"] or {}
    docs = db.list_case_documents(db_path, case_id)
    co_heirs = db.list_co_heirs(db_path, case_id)

    purpose = AssessmentPurpose(row["purpose"])
    focus = _select_focus_pillar(readiness, purpose)
    workflow_hint = _derive_workflow_hint(readiness, focus)

    findings = [
        FindingSummary(
            discrepancy_id=str(d.get("discrepancy_id") or ""),
            category=str(d.get("category") or ""),
            severity=str(d.get("severity") or ""),
            resolution_track=str(d.get("resolution_track") or ""),
            summary=sanitize_partner_text(d.get("summary")) or "",
            conflicting_sources=_sanitize_str_list(d.get("conflicting_sources") or []),
            remediation_action=sanitize_partner_text(d.get("remediation_action")) or "",
        )
        for d in (audit_payload.get("discrepancies") or [])
    ]

    lg = audit_payload.get("lineage_graph") or {}
    lineage = LineageSummary(
        node_count=len(lg.get("nodes") or []),
        edge_count=len(lg.get("edges") or []),
        co_heir_count=len(co_heirs) if co_heirs else len(lg.get("legal_heirs") or []),
        patta_mutated=lg.get("patta_mutated"),
        years_unmutated=lg.get("years_unmutated"),
        consent_coverage_ratio=float(lg.get("consent_coverage_ratio") or 0.0),
        missing_links=_sanitize_str_list(lg.get("missing_links") or []),
    )

    all_encrypted = bool(docs) and all(bool(d.get("is_encrypted")) for d in docs)
    security = SecuritySummary(
        storage_encryption=ENCRYPTION_ALGORITHM if all_encrypted else "MIXED_OR_NONE",
        all_files_encrypted=all_encrypted,
        pqc_signing_ready=settings.pqc_signing_ready,
        document_sha256s=[str(d["sha256"]) for d in docs],
    )

    return AssessmentReportResponse(
        assessment_id=row["assessment_id"],
        case_id=case_id,
        reference_id=row.get("reference_id"),
        purpose=purpose,
        overall_score=readiness.title_readiness_score,
        overall_status=readiness.overall_status.value,
        collateral_status=readiness.collateral_status.value,
        workflow_hint=workflow_hint,
        focus_pillar=_pillar_to_summary(focus),
        fair_sale=_pillar_to_summary(readiness.fair_sale_readiness),
        inheritance=_pillar_to_summary(readiness.inheritance_readiness),
        bank_pledge=_pillar_to_summary(readiness.bank_pledge_readiness),
        dispute_delay_risk=DisputeDelaySummary(
            risk_level=readiness.dispute_delay_risk.risk_level,
            resolution_path_type=readiness.dispute_delay_risk.resolution_path_type.value,
            indicative_timeline_note=sanitize_partner_text(
                readiness.dispute_delay_risk.indicative_timeline_note
            ),
            informal_credit_exposure_note=sanitize_partner_text(
                readiness.dispute_delay_risk.informal_credit_exposure_note
            ),
        ),
        findings=findings,
        lineage=lineage,
        cure_checklist=_sanitize_str_list(readiness.cure_checklist),
        resolution_path=_sanitize_str_list(readiness.resolution_path),
        authority_dossier_required=readiness.authority_dossier_required,
        language_detected=list(case_row.get("language_detected") or []),
        document_count=len(docs),
        security=security,
        cache_hit=bool(row.get("cache_hit")),
        generated_at=row["updated_at"],
    )


@router.get(
    "/assessments/{assessment_id}/manifest",
    operation_id="getAssessmentManifest",
    responses={
        **_PROTECTED_RESPONSES,
        404: {"model": ErrorResponse, "description": "Assessment not found"},
        409: {"model": ErrorResponse, "description": "Assessment not yet completed"},
    },
)
def get_assessment_manifest(
    assessment_id: str,
    client: AuthenticatedClient = Depends(require_read_rate_limit),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Return the detached FIPS 204 ML-DSA-65 manifest JSON for a completed assessment."""
    row = _require_owned_assessment(settings, assessment_id, client)
    if row["status"] != AssessmentStatus.COMPLETED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Assessment '{assessment_id}' is '{row['status']}' and not yet completed.",
        )

    if not settings.pqc_signing_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ML-DSA-65 detached signing is disabled or unavailable in this environment.",
        )

    db_path = settings.resolved_database_path
    case_id = row["case_id"]
    artifacts = db.list_latest_case_artifacts(db_path, case_id)
    artifacts_dict: Dict[str, str] = {
        f"{art['artifact_type']}.md": art["content_markdown"]
        for art in artifacts
        if art.get("artifact_type") and art.get("content_markdown") is not None
    }

    readiness_row = db.get_latest_readiness_assessment(db_path, case_id)
    scores_summary: Dict[str, Any] = {}
    if readiness_row is not None and isinstance(readiness_row.get("assessment"), dict):
        assess = readiness_row["assessment"]
        scores_summary = {
            "title_readiness_score": assess.get("title_readiness_score"),
            "overall_status": assess.get("overall_status"),
            "collateral_status": assess.get("collateral_status"),
            "fair_sale": (
                assess.get("fair_sale_readiness") or assess.get("fair_sale") or {}
            ).get("score"),
            "proper_inheritance": (
                assess.get("inheritance_readiness")
                or assess.get("proper_inheritance")
                or {}
            ).get("score"),
            "bank_pledge": (
                assess.get("bank_pledge_readiness") or assess.get("bank_pledge") or {}
            ).get("score"),
        }

    try:
        manifest = build_signed_dossier_manifest(
            case_id=case_id,
            artifacts_dict=artifacts_dict,
            scores_summary=scores_summary,
            seed_b64=settings.PQC_MLDSA_SEED_B64 or "",
        )
    except PQCSignerError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return Response(
        content=json.dumps(manifest, indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{assessment_id}.pqc.json"'
        },
    )


@router.get(
    "/signing-key",
    response_model=SigningKeyResponse,
    operation_id="getSigningKey",
    responses={
        503: {"model": ErrorResponse, "description": "PQC signing unconfigured"},
    },
)
def get_signing_key(settings: Settings = Depends(get_settings)) -> SigningKeyResponse:
    """Expose public FIPS 204 ML-DSA-65 verification key metadata (no auth required)."""
    if not settings.pqc_signing_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ML-DSA-65 detached signing is disabled or unavailable in this environment.",
        )

    try:
        info = get_signing_public_key_info(settings.PQC_MLDSA_SEED_B64)
    except PQCSignerError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return SigningKeyResponse(
        algorithm=info["algorithm"],
        context=info["context"],
        key_id=info["key_id"],
        public_key_b64=info["public_key_b64"],
        enabled=True,
    )
