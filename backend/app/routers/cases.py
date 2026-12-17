"""Phase 1 REST routes for Landtitle AI bundles, cases, documents, audits, and cures."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status

from .. import db
from ..config import Settings, get_settings
from ..schemas import (
    AuditResultPayload,
    BundleSummary,
    CaseCreateRequest,
    CaseDetail,
    CaseDocumentRecord,
    CaseStatus,
    CaseSummary,
    CureEventCreate,
    CureEventRecord,
    DocumentType,
    TemenosCollateralBridgePayload,
)

router = APIRouter(prefix="/api", tags=["cases"])

SUPPORTED_ARTIFACT_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def _infer_document_type(filename: str, gt_docs: Dict[str, str]) -> Optional[str]:
    if filename in gt_docs:
        return gt_docs[filename]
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


def _build_static_url(bundle_id: Optional[str], filename: str) -> Optional[str]:
    if not bundle_id:
        return None
    return f"/static/bundles/{bundle_id}/{filename}"


def _load_bundle_ground_truth(bundle_dir: Path) -> Optional[Dict[str, Any]]:
    gt_path = bundle_dir / "ground_truth.json"
    if not gt_path.is_file():
        return None
    return json.loads(gt_path.read_text(encoding="utf-8"))


def _hydrate_case_detail(settings: Settings, case_row: Dict[str, Any]) -> CaseDetail:
    db_path = settings.resolved_database_path
    case_id = case_row["case_id"]
    bundle_id = case_row.get("bundle_id")

    raw_docs = db.list_case_documents(db_path, case_id)
    documents: List[CaseDocumentRecord] = []
    for doc in raw_docs:
        documents.append(
            CaseDocumentRecord(
                id=doc["id"],
                case_id=doc["case_id"],
                filename=doc["filename"],
                file_path=doc["file_path"],
                static_url=_build_static_url(bundle_id, doc["filename"]),
                file_sha256=doc["file_sha256"],
                document_type=doc["document_type"],
                extraction=doc["extraction"],
                cache_hit=doc["cache_hit"],
                created_at=doc["created_at"],
            )
        )

    latest_audit_row = db.get_latest_audit_result(db_path, case_id)
    latest_audit: Optional[AuditResultPayload] = None
    if latest_audit_row is not None:
        latest_audit = AuditResultPayload.model_validate(latest_audit_row["audit_payload"])

    cure_rows = db.list_cure_events(db_path, case_id)
    cure_events = [CureEventRecord.model_validate(row) for row in cure_rows]

    return CaseDetail(
        case_id=case_row["case_id"],
        bundle_id=bundle_id,
        case_name=case_row["case_name"],
        case_type=case_row.get("case_type"),
        status=case_row["status"],
        jurisdiction=case_row.get("jurisdiction"),
        loan_application_context=case_row.get("loan_application_context"),
        canonical_property=case_row.get("canonical_property"),
        language_detected=case_row.get("language_detected", []),
        documents=documents,
        latest_audit=latest_audit,
        cure_events=cure_events,
        created_at=case_row["created_at"],
        updated_at=case_row["updated_at"],
    )


@router.get("/bundles", response_model=List[BundleSummary])
def list_available_bundles(settings: Settings = Depends(get_settings)) -> List[BundleSummary]:
    """List read-only synthetic land record bundles under data/bundles/."""
    bundles_dir = settings.resolved_bundles_dir
    if not bundles_dir.is_dir():
        return []

    summaries: List[BundleSummary] = []
    for entry in sorted(bundles_dir.iterdir()):
        if not entry.is_dir():
            continue

        artifact_files = sorted(
            p.name
            for p in entry.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_ARTIFACT_SUFFIXES
        )
        gt = _load_bundle_ground_truth(entry)
        gt_summary: Optional[Dict[str, Any]] = None
        if gt is not None:
            expected = gt.get("expected_outcome", {})
            gt_summary = {
                "discrepancy_count": expected.get("discrepancy_count"),
                "collateral_status": expected.get("collateral_status"),
                "bankability_score": expected.get("bankability_score"),
            }

        summaries.append(
            BundleSummary(
                bundle_id=entry.name,
                case_name=gt.get("case_name", entry.name) if gt else entry.name,
                case_type=gt.get("case_type") if gt else None,
                jurisdiction=gt.get("jurisdiction") if gt else None,
                document_files=artifact_files,
                has_ground_truth=gt is not None,
                ground_truth_summary=gt_summary,
            )
        )
    return summaries


@router.get("/cases", response_model=List[CaseSummary])
def list_cases(settings: Settings = Depends(get_settings)) -> List[CaseSummary]:
    """Return all cases persisted in SQLite."""
    rows = db.list_cases(settings.resolved_database_path)
    return [CaseSummary.model_validate(row) for row in rows]


@router.post("/cases", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_case(
    payload: CaseCreateRequest,
    settings: Settings = Depends(get_settings),
) -> CaseDetail:
    """Create a case, optionally ingesting file metadata & SHA-256 hashes from a bundle."""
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

    case_name = payload.case_name or (gt.get("case_name") if gt else None) or payload.bundle_id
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
    loan_context = (
        payload.loan_application_context.model_dump()
        if payload.loan_application_context
        else (gt.get("loan_application_context") if gt else None)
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
        loan_context=loan_context,
        canonical_property=canonical_property,
        language_detected=language_detected,
    )

    if bundle_dir is not None:
        gt_doc_types = {
            d["filename"]: d.get("doc_type")
            for d in (gt.get("documents", []) if gt else [])
            if "filename" in d and d.get("doc_type")
        }
        for artifact in sorted(bundle_dir.iterdir()):
            if artifact.is_file() and artifact.suffix.lower() in SUPPORTED_ARTIFACT_SUFFIXES:
                sha256 = db.compute_file_sha256(artifact)
                db.upsert_case_document(
                    db_path,
                    case_id=case_row["case_id"],
                    filename=artifact.name,
                    file_path=str(artifact.relative_to(settings.resolved_bundles_dir.parent.parent)),
                    file_sha256=sha256,
                    document_type=_infer_document_type(artifact.name, gt_doc_types),
                )

    return _hydrate_case_detail(settings, case_row)


@router.get("/cases/{case_id}", response_model=CaseDetail)
def get_case(case_id: str, settings: Settings = Depends(get_settings)) -> CaseDetail:
    """Fetch full case details including documents, audit snapshot, and cure events."""
    case_row = db.get_case(settings.resolved_database_path, case_id)
    if case_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )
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
    """List documents registered for a case with SHA-256 hashes and cache flags."""
    case_row = db.get_case(settings.resolved_database_path, case_id)
    if case_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )
    bundle_id = case_row.get("bundle_id")
    docs = db.list_case_documents(settings.resolved_database_path, case_id)
    return [
        CaseDocumentRecord(
            id=d["id"],
            case_id=d["case_id"],
            filename=d["filename"],
            file_path=d["file_path"],
            static_url=_build_static_url(bundle_id, d["filename"]),
            file_sha256=d["file_sha256"],
            document_type=d["document_type"],
            extraction=d["extraction"],
            cache_hit=d["cache_hit"],
            created_at=d["created_at"],
        )
        for d in docs
    ]


@router.post("/cases/{case_id}/run", status_code=status.HTTP_501_NOT_IMPLEMENTED)
def run_case_pipeline(case_id: str, settings: Settings = Depends(get_settings)) -> Dict[str, str]:
    """Phase 1 stub endpoint for triggering the 5-agent Gemini pipeline."""
    case_row = db.get_case(settings.resolved_database_path, case_id)
    if case_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Live multi-agent pipeline (Agents 1-5) will be wired in Phase 2.",
    )


@router.get("/cases/{case_id}/audit", response_model=AuditResultPayload)
def get_case_audit(
    case_id: str, settings: Settings = Depends(get_settings)
) -> AuditResultPayload:
    """Return the latest persisted audit result for a case."""
    case_row = db.get_case(settings.resolved_database_path, case_id)
    if case_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )
    audit = db.get_latest_audit_result(settings.resolved_database_path, case_id)
    if audit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No audit result found for case '{case_id}'.",
        )
    return AuditResultPayload.model_validate(audit["audit_payload"])


@router.get("/cases/{case_id}/temenos-bridge", response_model=TemenosCollateralBridgePayload)
def get_temenos_bridge(
    case_id: str, settings: Settings = Depends(get_settings)
) -> TemenosCollateralBridgePayload:
    """Return the latest camelCase Temenos Collateral Bridge payload for a case."""
    case_row = db.get_case(settings.resolved_database_path, case_id)
    if case_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )
    audit = db.get_latest_audit_result(settings.resolved_database_path, case_id)
    if audit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No Temenos bridge payload found for case '{case_id}'.",
        )
    return TemenosCollateralBridgePayload.model_validate(audit["temenos_bridge"])


@router.get("/cases/{case_id}/cures", response_model=List[CureEventRecord])
def list_case_cures(
    case_id: str, settings: Settings = Depends(get_settings)
) -> List[CureEventRecord]:
    """List cure events recorded for a case."""
    case_row = db.get_case(settings.resolved_database_path, case_id)
    if case_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )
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
    """Persist a cure event for a case and transition status to CURE_IN_PROGRESS."""
    db_path = settings.resolved_database_path
    case_row = db.get_case(db_path, case_id)
    if case_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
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
    db.update_case_status(db_path, case_id, CaseStatus.CURE_IN_PROGRESS.value)
    return CureEventRecord.model_validate(event)
