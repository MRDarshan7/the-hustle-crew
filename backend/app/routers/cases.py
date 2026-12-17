"""REST routes for Landtitle AI bundles, cases, uploads, 5-agent pipeline, co-heirs, cures, and readiness."""

import json
import mimetypes
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse

from .. import db
from ..agents.orchestrator import PipelineOrchestrator
from ..agents.readiness_scorer import is_authority_resolution_evidence
from ..config import PROJECT_ROOT, Settings, get_settings
from ..llm_client import LLMQuotaExhaustedError
from ..privacy import build_neutral_doc_alias, neutral_bundle_label, neutral_display_label
from ..schemas import (
    AuditResultPayload,
    BundleDocumentSummary,
    BundleSummary,
    CaseArtifactRecord,
    CaseCreateRequest,
    CaseDetail,
    CaseDocumentRecord,
    CaseStatus,
    CaseSummary,
    CoHeirCreateRequest,
    CoHeirCreateResponse,
    CoHeirDiscussionUpdate,
    CureEventCreate,
    CureEventRecord,
    CureStatus,
    DocumentType,
    LegalHeirRecord,
    RegisterComparisonMatrix,
    ResolutionTrack,
    SiloType,
    TitleReadinessAssessment,
)

router = APIRouter(prefix="/api", tags=["cases"])

SUPPORTED_ARTIFACT_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def _infer_document_type(filename: str, gt_docs: Dict[str, Dict[str, Any]]) -> Optional[str]:
    if filename in gt_docs and gt_docs[filename].get("doc_type"):
        return gt_docs[filename]["doc_type"]
    lower = filename.lower()
    if "sale_deed" in lower:
        return DocumentType.SALE_DEED.value
    if "patta" in lower:
        return DocumentType.PATTA_CHITTA.value
    if "adangal" in lower or "vao" in lower:
        return DocumentType.VAO_ADANGAL.value
    if "ec_" in lower or "subregistrar" in lower:
        return DocumentType.ENCUMBRANCE_CERTIFICATE.value
    if "fmb" in lower:
        return DocumentType.FMB_SKETCH.value
    if "heir" in lower:
        return DocumentType.LEGAL_HEIR_CERT.value
    return None


def _infer_silo(doc_type: Optional[str], gt_entry: Optional[Dict[str, Any]] = None) -> Optional[str]:
    if gt_entry and gt_entry.get("holder_silo"):
        return gt_entry["holder_silo"]
    mapping = {
        "SALE_DEED": SiloType.DOCUMENT_WRITER_SUBREGISTRAR.value,
        "ENCUMBRANCE_CERTIFICATE": SiloType.DOCUMENT_WRITER_SUBREGISTRAR.value,
        "PATTA_CHITTA": SiloType.TALUK_OFFICE.value,
        "FMB_SKETCH": SiloType.TALUK_OFFICE.value,
        "VAO_ADANGAL": SiloType.VILLAGE_ACCOUNTANT.value,
        "LEGAL_HEIR_CERT": SiloType.TALUK_OFFICE.value,
        "UNREGISTERED_KOORCHIT": SiloType.FAMILY_LAWYER.value,
        "FAMILY_KOORCHIT": SiloType.FAMILY_LAWYER.value,
        "LAWYER_SCRUTINY_SLIP": SiloType.FAMILY_LAWYER.value,
        "LAWYER_SCRUTINY_NOTE": SiloType.FAMILY_LAWYER.value,
        "UNREGISTERED_CHAIN_MEMO": SiloType.FAMILY_LAWYER.value,
        "PRIVATE_SALE_MEMO": SiloType.FAMILY_LAWYER.value,
        "DEATH_CERTIFICATE": SiloType.FAMILY_LAWYER.value,
        "DEATH_AND_MONEYLENDER_NOTICE": SiloType.FAMILY_LAWYER.value,
        "DEATH_CERT_AND_PRIVATE_NOTICE": SiloType.FAMILY_LAWYER.value,
        "MONEYLENDER_NOTICE": SiloType.FAMILY_LAWYER.value,
        "LAWYER_NOTICE": SiloType.FAMILY_LAWYER.value,
        "CIVIL_SUIT_SUMMONS": SiloType.FAMILY_LAWYER.value,
        "LAWYER_NOTICE_AND_CIVIL_SUIT": SiloType.FAMILY_LAWYER.value,
    }
    return mapping.get(doc_type or "")


def _build_doc_preview_url(
    case_id: str, bundle_id: Optional[str], doc: Dict[str, Any]
) -> Optional[str]:
    if bundle_id:
        return f"/static/bundles/{bundle_id}/{doc['filename']}"
    if doc.get("id") is not None:
        return f"/api/cases/{case_id}/documents/{doc['id']}/file"
    return None


def _load_bundle_ground_truth(bundle_dir: Path) -> Optional[Dict[str, Any]]:
    gt_path = bundle_dir / "ground_truth.json"
    if not gt_path.is_file():
        return None
    return json.loads(gt_path.read_text(encoding="utf-8"))


def _extract_financial_context(gt: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not gt:
        return None
    raw_ctx = gt.get("loan_application_context")
    if not isinstance(raw_ctx, dict):
        return None
    product_code = raw_ctx.get("product_code") or next(
        (v for k, v in raw_ctx.items() if k.endswith("_product_code")),
        None,
    )
    return {
        "applicant_name": raw_ctx.get("applicant_name", ""),
        "requested_loan_inr": raw_ctx.get("requested_loan_inr"),
        "loan_purpose": raw_ctx.get("loan_purpose"),
        "product_code": product_code,
    }


def _build_bundle_summary(bundle_dir: Path) -> BundleSummary:
    bundle_id = bundle_dir.name
    gt = _load_bundle_ground_truth(bundle_dir)
    gt_docs = {
        d["filename"]: d
        for d in (gt.get("documents", []) if gt else [])
        if "filename" in d
    }
    artifact_files = sorted(
        p
        for p in bundle_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_ARTIFACT_SUFFIXES
    )

    doc_summaries: List[BundleDocumentSummary] = []
    for idx, artifact in enumerate(artifact_files, start=1):
        gt_entry = gt_docs.get(artifact.name)
        doc_type = _infer_document_type(artifact.name, gt_docs)
        silo = _infer_silo(doc_type, gt_entry)
        doc_summaries.append(
            BundleDocumentSummary(
                neutral_alias=build_neutral_doc_alias(idx, artifact.suffix),
                display_label=neutral_display_label(bundle_id, idx, doc_type),
                silo=silo,
                doc_type=doc_type,
                static_url=f"/static/bundles/{bundle_id}/{artifact.name}",
            )
        )

    return BundleSummary(
        bundle_id=bundle_id,
        display_name=neutral_bundle_label(bundle_id),
        jurisdiction=gt.get("jurisdiction") if gt else None,
        document_count=len(doc_summaries),
        documents=doc_summaries,
    )


def _hydrate_case_detail(settings: Settings, case_row: Dict[str, Any]) -> CaseDetail:
    db_path = settings.resolved_database_path
    case_id = case_row["case_id"]
    bundle_id = case_row.get("bundle_id")

    raw_docs = db.list_case_documents(db_path, case_id)
    documents = [
        CaseDocumentRecord(
            id=doc["id"],
            case_id=doc["case_id"],
            filename=doc["filename"],
            neutral_alias=doc["neutral_alias"],
            display_label=doc["display_label"],
            silo=doc["silo"],
            file_path=doc["file_path"],
            static_url=_build_doc_preview_url(case_id, bundle_id, doc),
            sha256=doc["sha256"],
            document_type=doc["document_type"],
            extraction=doc["extraction"],
            family_summary=doc["family_summary"],
            cache_hit=doc["cache_hit"],
            created_at=doc["created_at"],
        )
        for doc in raw_docs
    ]

    co_heirs = [
        LegalHeirRecord.model_validate(row)
        for row in db.list_co_heirs(db_path, case_id)
    ]

    latest_audit_row = db.get_latest_audit_result(db_path, case_id)
    latest_audit: Optional[AuditResultPayload] = None
    if latest_audit_row is not None:
        latest_audit = AuditResultPayload.model_validate(latest_audit_row["audit_payload"])

    latest_readiness_row = db.get_latest_readiness_assessment(db_path, case_id)
    latest_readiness: Optional[TitleReadinessAssessment] = None
    if latest_readiness_row is not None:
        latest_readiness = TitleReadinessAssessment.model_validate(
            latest_readiness_row["assessment"]
        )

    cure_rows = db.list_cure_events(db_path, case_id)
    cure_events = [CureEventRecord.model_validate(row) for row in cure_rows]

    return CaseDetail(
        case_id=case_row["case_id"],
        bundle_id=bundle_id,
        case_name=case_row["case_name"],
        case_type=case_row.get("case_type"),
        status=case_row["status"],
        jurisdiction=case_row.get("jurisdiction"),
        financial_context=case_row.get("financial_context"),
        canonical_property=case_row.get("canonical_property"),
        language_detected=case_row.get("language_detected", []),
        documents=documents,
        co_heirs=co_heirs,
        latest_audit=latest_audit,
        latest_readiness=latest_readiness,
        cure_events=cure_events,
        created_at=case_row["created_at"],
        updated_at=case_row["updated_at"],
    )


def _require_case(settings: Settings, case_id: str) -> Dict[str, Any]:
    case_row = db.get_case(settings.resolved_database_path, case_id)
    if case_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )
    return case_row


# ---------------------------------------------------------------------------
# Bundles Discovery (Neutral Labels, No Leaked Ground-Truth Answers)
# ---------------------------------------------------------------------------


@router.get("/bundles", response_model=List[BundleSummary])
def list_available_bundles(settings: Settings = Depends(get_settings)) -> List[BundleSummary]:
    """List read-only case bundles under data/bundles/ with neutral display labels."""
    bundles_dir = settings.resolved_bundles_dir
    if not bundles_dir.is_dir():
        return []
    return [
        _build_bundle_summary(entry)
        for entry in sorted(bundles_dir.iterdir())
        if entry.is_dir()
    ]


@router.get("/bundles/{bundle_id}", response_model=BundleSummary)
def get_bundle_detail(
    bundle_id: str, settings: Settings = Depends(get_settings)
) -> BundleSummary:
    """Return neutral bundle metadata and static file URLs without ground-truth answers."""
    bundle_dir = settings.resolved_bundles_dir / bundle_id
    if not bundle_dir.is_dir():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bundle '{bundle_id}' not found.",
        )
    return _build_bundle_summary(bundle_dir)


# ---------------------------------------------------------------------------
# Case Lifecycle, Blind Bundle Intake & Multi-File Upload
# ---------------------------------------------------------------------------


@router.get("/cases", response_model=List[CaseSummary])
def list_cases(settings: Settings = Depends(get_settings)) -> List[CaseSummary]:
    """Return all cases persisted in SQLite."""
    rows = db.list_cases(settings.resolved_database_path)
    return [CaseSummary.model_validate(row) for row in rows]


@router.post("/cases/from-bundle/{bundle_id}", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_blind_case_from_bundle(
    bundle_id: str,
    case_name: Optional[str] = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> CaseDetail:
    """Create a blind case from a bundle using neutral aliases only (never loads ground_truth.json)."""
    bundle_dir = settings.resolved_bundles_dir / bundle_id
    if not bundle_dir.is_dir():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bundle '{bundle_id}' not found.",
        )

    db_path = settings.resolved_database_path
    case_row = db.create_case(
        db_path,
        case_name=case_name or neutral_bundle_label(bundle_id),
        bundle_id=bundle_id,
        status=CaseStatus.CREATED.value,
    )

    artifacts = sorted(
        p
        for p in bundle_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_ARTIFACT_SUFFIXES
    )
    for idx, artifact in enumerate(artifacts, start=1):
        sha256 = db.compute_file_sha256(artifact)
        db.upsert_case_document(
            db_path,
            case_id=case_row["case_id"],
            filename=artifact.name,
            neutral_alias=build_neutral_doc_alias(idx, artifact.suffix),
            display_label=neutral_display_label(bundle_id, idx, None),
            silo=None,
            file_path=str(artifact.relative_to(settings.resolved_bundles_dir.parent.parent)),
            sha256=sha256,
            document_type=None,
        )

    return _hydrate_case_detail(settings, case_row)


@router.post("/cases", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_case(
    payload: CaseCreateRequest,
    settings: Settings = Depends(get_settings),
) -> CaseDetail:
    """Create a case, optionally registering documents & co-heir context from a bundle."""
    db_path = settings.resolved_database_path
    bundle_dir: Optional[Path] = None
    gt: Optional[Dict[str, Any]] = None

    if payload.bundle_id:
        bundle_dir = settings.resolved_bundles_dir / payload.bundle_id
        if not bundle_dir.is_dir():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Bundle '{payload.bundle_id}' not found.",
            )
        gt = _load_bundle_ground_truth(bundle_dir)

    case_name = (
        payload.case_name
        or (neutral_bundle_label(payload.bundle_id) if payload.bundle_id else None)
    )
    if not case_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Either 'case_name' or 'bundle_id' must be provided.",
        )

    case_type = payload.case_type.value if payload.case_type else (gt.get("case_type") if gt else None)
    jurisdiction = (
        payload.jurisdiction.model_dump()
        if payload.jurisdiction
        else (gt.get("jurisdiction") if gt else None)
    )
    financial_context = (
        payload.financial_context.model_dump()
        if payload.financial_context
        else _extract_financial_context(gt)
    )
    canonical_property = (
        payload.canonical_property.model_dump()
        if payload.canonical_property
        else (gt.get("canonical_property") if gt else None)
    )
    language_detected = gt.get("language_detected", []) if gt else []

    case_row = db.create_case(
        db_path,
        case_name=case_name,
        bundle_id=payload.bundle_id,
        case_type=case_type,
        status=CaseStatus.CREATED.value,
        jurisdiction=jurisdiction,
        financial_context=financial_context,
        canonical_property=canonical_property,
        language_detected=language_detected,
    )

    if bundle_dir is not None:
        gt_docs = {
            d["filename"]: d
            for d in (gt.get("documents", []) if gt else [])
            if "filename" in d
        }
        artifacts = sorted(
            p
            for p in bundle_dir.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_ARTIFACT_SUFFIXES
        )
        for idx, artifact in enumerate(artifacts, start=1):
            sha256 = db.compute_file_sha256(artifact)
            doc_type = _infer_document_type(artifact.name, gt_docs)
            silo = _infer_silo(doc_type, gt_docs.get(artifact.name))
            db.upsert_case_document(
                db_path,
                case_id=case_row["case_id"],
                filename=artifact.name,
                neutral_alias=build_neutral_doc_alias(idx, artifact.suffix),
                display_label=neutral_display_label(payload.bundle_id, idx, doc_type),
                silo=silo,
                file_path=str(artifact.relative_to(settings.resolved_bundles_dir.parent.parent)),
                sha256=sha256,
                document_type=doc_type,
            )

        for heir in (gt.get("legal_heirs", []) if gt else []):
            db.create_co_heir_record(
                db_path,
                case_id=case_row["case_id"],
                name=heir["name"],
                relationship=heir["relationship"],
                status=heir["status"],
                consent_obtained=bool(heir.get("consent_obtained", False)),
                discussion_status="CONSENTED" if heir.get("consent_obtained") else "NOT_CONTACTED",
                notes=heir.get("notes"),
            )

    return _hydrate_case_detail(settings, case_row)


@router.post("/cases/upload", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
async def upload_case_documents(
    files: List[UploadFile] = File(...),
    case_name: Optional[str] = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> CaseDetail:
    """Create a case from uploaded PDF/PNG land record files with SHA-256 & neutral aliasing."""
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one PDF or image file must be uploaded.",
        )

    db_path = settings.resolved_database_path
    case_id = f"CASE-{uuid4().hex[:10].upper()}"
    upload_dir = settings.resolved_uploads_dir / case_id
    upload_dir.mkdir(parents=True, exist_ok=True)

    resolved_name = case_name or f"Uploaded Land Record Case ({case_id})"
    case_row = db.create_case(
        db_path,
        case_id=case_id,
        case_name=resolved_name,
        status=CaseStatus.CREATED.value,
    )

    for idx, upload in enumerate(files, start=1):
        orig_name = Path(upload.filename or f"upload_{idx}.bin").name
        suffix = Path(orig_name).suffix.lower()
        if suffix not in SUPPORTED_ARTIFACT_SUFFIXES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file type '{suffix}' for '{orig_name}'. Allowed: PDF, PNG, JPG, WEBP.",
            )

        neutral_alias = build_neutral_doc_alias(idx, suffix)
        target_path = upload_dir / neutral_alias
        content = await upload.read()
        target_path.write_bytes(content)

        sha256 = db.compute_file_sha256(target_path)
        doc_type = _infer_document_type(orig_name, {})
        silo = _infer_silo(doc_type)

        db.upsert_case_document(
            db_path,
            case_id=case_id,
            filename=orig_name,
            neutral_alias=neutral_alias,
            display_label=neutral_display_label(None, idx, doc_type),
            silo=silo,
            file_path=str(target_path),
            sha256=sha256,
            document_type=doc_type,
        )

    return _hydrate_case_detail(settings, case_row)


@router.get("/cases/{case_id}", response_model=CaseDetail)
def get_case(case_id: str, settings: Settings = Depends(get_settings)) -> CaseDetail:
    """Fetch full case details including documents, co-heirs, audit, readiness, and cures."""
    case_row = _require_case(settings, case_id)
    return _hydrate_case_detail(settings, case_row)


@router.delete("/cases/{case_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_case(case_id: str, settings: Settings = Depends(get_settings)) -> None:
    """Delete a case and its dependent records from SQLite."""
    deleted = db.delete_case(settings.resolved_database_path, case_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )


@router.get("/cases/{case_id}/documents", response_model=List[CaseDocumentRecord])
def list_case_documents(
    case_id: str, settings: Settings = Depends(get_settings)
) -> List[CaseDocumentRecord]:
    """List documents registered for a case with SHA-256 hashes and neutral aliases."""
    case_row = _require_case(settings, case_id)
    bundle_id = case_row.get("bundle_id")
    docs = db.list_case_documents(settings.resolved_database_path, case_id)
    return [
        CaseDocumentRecord(
            id=d["id"],
            case_id=d["case_id"],
            filename=d["filename"],
            neutral_alias=d["neutral_alias"],
            display_label=d["display_label"],
            silo=d["silo"],
            file_path=d["file_path"],
            static_url=_build_doc_preview_url(case_id, bundle_id, d),
            sha256=d["sha256"],
            document_type=d["document_type"],
            extraction=d["extraction"],
            family_summary=d["family_summary"],
            cache_hit=d["cache_hit"],
            created_at=d["created_at"],
        )
        for d in docs
    ]


@router.get("/cases/{case_id}/documents/{doc_id}/file")
def stream_case_document_file(
    case_id: str,
    doc_id: int,
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Safely stream an uploaded PDF/PNG file from uploads/<case_id>/ (or bundle fallback)."""
    case_row = _require_case(settings, case_id)
    docs = db.list_case_documents(settings.resolved_database_path, case_id)
    target_doc = next((d for d in docs if d["id"] == doc_id), None)
    if target_doc is None or not target_doc.get("file_path"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{doc_id}' not found for case '{case_id}'.",
        )

    raw_path = Path(target_doc["file_path"])
    resolved_path = (
        raw_path.resolve() if raw_path.is_absolute() else (PROJECT_ROOT / raw_path).resolve()
    )

    uploads_case_dir = (settings.resolved_uploads_dir / case_id).resolve()
    bundles_dir = settings.resolved_bundles_dir.resolve()
    in_uploads = resolved_path.is_relative_to(uploads_case_dir)
    in_bundles = bool(case_row.get("bundle_id")) and resolved_path.is_relative_to(bundles_dir)

    if not (in_uploads or in_bundles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: document path falls outside allowed case directory.",
        )

    if not resolved_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document artifact '{target_doc['neutral_alias']}' is missing on disk.",
        )

    mime_type, _ = mimetypes.guess_type(str(resolved_path))
    if not mime_type:
        mime_type = {
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(resolved_path.suffix.lower(), "application/octet-stream")

    return FileResponse(
        path=str(resolved_path),
        media_type=mime_type,
        filename=target_doc["neutral_alias"],
        content_disposition_type="inline",
    )


# ---------------------------------------------------------------------------
# Live 5-Agent Pipeline Execution, Audit, Matrix, Co-Heirs, Cures, Readiness & Petitions
# ---------------------------------------------------------------------------


@router.post("/cases/{case_id}/run", response_model=CaseDetail)
async def run_case_pipeline(
    case_id: str,
    use_cache: bool = Query(default=True),
    force_reextract: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
) -> CaseDetail:
    """Execute the live 5-agent Landtitle AI pipeline for a case."""
    _require_case(settings, case_id)

    if not settings.gemini_configured and not settings.groq_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM API keys configured (GEMINI_API_KEYS / GROQ_API_KEYS).",
        )

    orchestrator = PipelineOrchestrator(settings=settings)
    try:
        await orchestrator.run_case(
            case_id,
            use_cache=use_cache,
            force_reextract=force_reextract,
        )
    except LLMQuotaExhaustedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    updated_row = _require_case(settings, case_id)
    return _hydrate_case_detail(settings, updated_row)


@router.get("/cases/{case_id}/audit", response_model=AuditResultPayload)
def get_case_audit(
    case_id: str, settings: Settings = Depends(get_settings)
) -> AuditResultPayload:
    """Return the latest persisted audit result for a case."""
    _require_case(settings, case_id)
    audit = db.get_latest_audit_result(settings.resolved_database_path, case_id)
    if audit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No audit result found for case '{case_id}'.",
        )
    return AuditResultPayload.model_validate(audit["audit_payload"])


@router.get("/cases/{case_id}/register-matrix", response_model=RegisterComparisonMatrix)
def get_register_matrix(
    case_id: str, settings: Settings = Depends(get_settings)
) -> RegisterComparisonMatrix:
    """Return the cross-register comparison matrix from the latest case audit."""
    _require_case(settings, case_id)
    audit = db.get_latest_audit_result(settings.resolved_database_path, case_id)
    if audit is None or audit.get("register_matrix") is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No register comparison matrix available for case '{case_id}'.",
        )
    return RegisterComparisonMatrix.model_validate(audit["register_matrix"])


@router.get("/cases/{case_id}/co-heirs", response_model=List[LegalHeirRecord])
def list_case_co_heirs(
    case_id: str, settings: Settings = Depends(get_settings)
) -> List[LegalHeirRecord]:
    """List co-heirs and their discussion/consent tracking status for a case."""
    _require_case(settings, case_id)
    rows = db.list_co_heirs(settings.resolved_database_path, case_id)
    return [LegalHeirRecord.model_validate(row) for row in rows]


@router.post(
    "/cases/{case_id}/co-heirs",
    response_model=CoHeirCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_missing_co_heir(
    case_id: str,
    payload: CoHeirCreateRequest,
    settings: Settings = Depends(get_settings),
) -> CoHeirCreateResponse:
    """Manually report a missing co-heir omitted from documents and recompute Agent 5 readiness."""
    db_path = settings.resolved_database_path
    _require_case(settings, case_id)

    created = db.create_co_heir_record(
        db_path,
        case_id=case_id,
        name=payload.name.strip(),
        relationship=payload.relationship.strip(),
        status=payload.status.value,
        consent_obtained=False,
        discussion_status="NOT_CONTACTED",
        estimated_share_label=payload.estimated_share_label,
        preferred_language=payload.preferred_language,
        notes=payload.notes,
    )

    readiness: Optional[TitleReadinessAssessment] = None
    if db.get_latest_audit_result(db_path, case_id) is not None:
        readiness = PipelineOrchestrator(settings=settings).recompute_readiness(case_id)

    return CoHeirCreateResponse(
        heir=LegalHeirRecord.model_validate(created),
        readiness=readiness,
    )


@router.patch("/cases/{case_id}/co-heirs/{heir_id}", response_model=LegalHeirRecord)
def update_case_co_heir(
    case_id: str,
    heir_id: str,
    payload: CoHeirDiscussionUpdate,
    settings: Settings = Depends(get_settings),
) -> LegalHeirRecord:
    """Update co-heir consent/discussion status and auto-recompute Agent 5 readiness."""
    db_path = settings.resolved_database_path
    _require_case(settings, case_id)
    updated = db.update_co_heir_record(
        db_path,
        case_id=case_id,
        heir_id=heir_id,
        updates=payload.model_dump(exclude_unset=True),
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Co-heir '{heir_id}' not found in case '{case_id}'.",
        )

    if (
        (payload.consent_obtained is not None or payload.discussion_status is not None)
        and db.get_latest_audit_result(db_path, case_id) is not None
    ):
        PipelineOrchestrator(settings=settings).recompute_readiness(case_id)

    return LegalHeirRecord.model_validate(updated)


@router.get("/cases/{case_id}/cures", response_model=List[CureEventRecord])
def list_case_cures(
    case_id: str, settings: Settings = Depends(get_settings)
) -> List[CureEventRecord]:
    """List cure events recorded for a case."""
    _require_case(settings, case_id)
    rows = db.list_cure_events(settings.resolved_database_path, case_id)
    return [CureEventRecord.model_validate(row) for row in rows]


@router.post(
    "/cases/{case_id}/cures",
    response_model=CureEventRecord,
    status_code=status.HTTP_201_CREATED,
)
def record_case_cure(
    case_id: str,
    payload: CureEventCreate,
    settings: Settings = Depends(get_settings),
) -> CureEventRecord:
    """Persist a cure event, enforce Civil Court resolution guard, and recompute Agent 5."""
    db_path = settings.resolved_database_path
    _require_case(settings, case_id)

    latest_audit_row = db.get_latest_audit_result(db_path, case_id)
    if latest_audit_row is not None and payload.status_after in (
        CureStatus.COMPLETED,
        CureStatus.WAIVED,
    ):
        audit_payload = AuditResultPayload.model_validate(latest_audit_row["audit_payload"])
        cure_to_disc = {c.cure_id: c.discrepancy_id for c in audit_payload.cure_actions}
        target_disc_id = payload.discrepancy_id or cure_to_disc.get(payload.cure_id)
        disc_map = {d.discrepancy_id: d for d in audit_payload.discrepancies}
        target_disc = disc_map.get(target_disc_id) if target_disc_id else None
        if (
            target_disc is not None
            and target_disc.resolution_track == ResolutionTrack.CIVIL_COURT_MATTER
            and not is_authority_resolution_evidence(payload.evidence_note)
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Civil Court matters cannot be auto-cleared without citing a formal "
                    "court decree, order, settlement, or authority reference in 'evidence_note'."
                ),
            )

    event = db.create_cure_event(
        db_path,
        case_id=case_id,
        cure_id=payload.cure_id,
        discrepancy_id=payload.discrepancy_id,
        action=payload.action,
        status_after=payload.status_after.value,
        actor=payload.actor,
        evidence_note=payload.evidence_note,
    )

    if latest_audit_row is not None:
        PipelineOrchestrator(settings=settings).recompute_readiness(case_id)
    else:
        db.update_case_status(db_path, case_id, CaseStatus.CURE_IN_PROGRESS.value)

    return CureEventRecord.model_validate(event)


@router.get("/cases/{case_id}/readiness", response_model=TitleReadinessAssessment)
def get_title_readiness(
    case_id: str, settings: Settings = Depends(get_settings)
) -> TitleReadinessAssessment:
    """Return the latest 3-pillar Title Readiness assessment (Fair Sale, Inheritance, Bank Pledge)."""
    _require_case(settings, case_id)
    row = db.get_latest_readiness_assessment(settings.resolved_database_path, case_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No readiness assessment found for case '{case_id}'.",
        )
    return TitleReadinessAssessment.model_validate(row["assessment"])


@router.get("/cases/{case_id}/petitions/{petition_type}")
def get_case_petition(
    case_id: str,
    petition_type: str,
    download: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
) -> Any:
    """Return a drafted Revenue Authority petition or Civil Court dossier (JSON or Markdown download)."""
    _require_case(settings, case_id)
    artifact = db.get_latest_case_artifact(
        settings.resolved_database_path, case_id, petition_type
    )
    if artifact is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No drafted petition artifact of type '{petition_type}' found for case '{case_id}'.",
        )
    record = CaseArtifactRecord.model_validate(artifact)
    if download:
        return Response(
            content=record.content_markdown,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{petition_type}.md"'
            },
        )
    return record
