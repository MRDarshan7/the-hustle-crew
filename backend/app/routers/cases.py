"""REST routes for Landtitle AI bundles, cases, uploads, 5-agent pipeline, status polling, co-heirs, cures, and readiness."""

import asyncio
import hashlib
import mimetypes
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status

from .. import db
from ..agents.orchestrator import PipelineOrchestrator, lookup_pipeline_cache
from ..agents.readiness_scorer import is_authority_resolution_evidence
from ..config import PROJECT_ROOT, Settings, get_settings
from ..crypto import (
    ENCRYPTION_ALGORITHM_DETAIL,
    DocumentValidationError,
    EnvelopeCryptoError,
    compute_nonce_fingerprint,
    encrypt_document,
    get_cached_kek_cipher,
    read_case_document_bytes,
    validate_document_magic_bytes,
)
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
    CaseStatusResponse,
    CaseSummary,
    CoHeirCreateRequest,
    CoHeirCreateResponse,
    CoHeirDiscussionUpdate,
    CureEventCreate,
    CureEventRecord,
    CureStatus,
    DocumentType,
    EncryptedFileEntry,
    EncryptionSummary,
    LegalHeirRecord,
    RegisterComparisonMatrix,
    ResolutionTrack,
    SiloType,
    StageProgressItem,
    TitleReadinessAssessment,
)

router = APIRouter(prefix="/api", tags=["cases"])

SUPPORTED_ARTIFACT_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}


def _infer_document_type(filename: str) -> Optional[str]:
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
    if "koorchit" in lower:
        return DocumentType.FAMILY_KOORCHIT.value
    if "moneylender" in lower or "death" in lower:
        return DocumentType.MONEYLENDER_NOTICE.value
    if "lawyer" in lower or "suit" in lower:
        return DocumentType.LAWYER_NOTICE.value
    return None


def _infer_silo(doc_type: Optional[str]) -> Optional[str]:
    mapping = {
        "SALE_DEED": SiloType.DOCUMENT_WRITER_SUBREGISTRAR.value,
        "ENCUMBRANCE_CERTIFICATE": SiloType.DOCUMENT_WRITER_SUBREGISTRAR.value,
        "PATTA_CHITTA": SiloType.TALUK_OFFICE.value,
        "FMB_SKETCH": SiloType.TALUK_OFFICE.value,
        "VAO_ADANGAL": SiloType.VILLAGE_ACCOUNTANT.value,
        "LEGAL_HEIR_CERT": SiloType.TALUK_OFFICE.value,
        "FAMILY_KOORCHIT": SiloType.FAMILY_LAWYER.value,
        "PRIVATE_SALE_MEMO": SiloType.FAMILY_LAWYER.value,
        "DEATH_CERTIFICATE": SiloType.FAMILY_LAWYER.value,
        "MONEYLENDER_NOTICE": SiloType.FAMILY_LAWYER.value,
        "LAWYER_NOTICE": SiloType.FAMILY_LAWYER.value,
        "CIVIL_SUIT_SUMMONS": SiloType.FAMILY_LAWYER.value,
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


def _build_bundle_summary(bundle_dir: Path) -> BundleSummary:
    bundle_id = bundle_dir.name
    artifact_files = sorted(
        p
        for p in bundle_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_ARTIFACT_SUFFIXES
    )

    doc_summaries: List[BundleDocumentSummary] = []
    for idx, artifact in enumerate(artifact_files, start=1):
        doc_type = _infer_document_type(artifact.name)
        silo = _infer_silo(doc_type)
        doc_summaries.append(
            BundleDocumentSummary(
                neutral_alias=build_neutral_doc_alias(idx, artifact.suffix),
                display_label=neutral_display_label(bundle_id, idx, doc_type),
                silo=silo,
                doc_type=None,
                static_url=f"/static/bundles/{bundle_id}/{artifact.name}",
            )
        )

    return BundleSummary(
        bundle_id=bundle_id,
        display_name=neutral_bundle_label(bundle_id),
        jurisdiction=None,
        document_count=len(doc_summaries),
        documents=doc_summaries,
    )


def _hydrate_case_detail(
    settings: Settings,
    case_row: Dict[str, Any],
    *,
    encryption_summary: Optional[EncryptionSummary] = None,
) -> CaseDetail:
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
            is_encrypted=bool(doc.get("is_encrypted")),
            enc_key_version=doc.get("enc_key_version"),
            cipher_size_bytes=doc.get("cipher_size_bytes"),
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
    stage_progress = [
        StageProgressItem.model_validate(item)
        for item in (case_row.get("stage_progress") or [])
    ]

    return CaseDetail(
        case_id=case_row["case_id"],
        bundle_id=bundle_id,
        case_name=case_row["case_name"],
        case_type=case_row.get("case_type"),
        status=case_row["status"],
        current_stage=case_row.get("current_stage") or "IDLE",
        stage_progress=stage_progress,
        run_mode=case_row.get("run_mode"),
        error_message=case_row.get("error_message"),
        jurisdiction=case_row.get("jurisdiction"),
        financial_context=case_row.get("financial_context"),
        canonical_property=case_row.get("canonical_property"),
        language_detected=case_row.get("language_detected", []),
        documents=documents,
        co_heirs=co_heirs,
        latest_audit=latest_audit,
        latest_readiness=latest_readiness,
        cure_events=cure_events,
        encryption_summary=encryption_summary,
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
# Bundles Discovery (Neutral Labels, Zero Ground-Truth Access)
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
    """Return neutral bundle metadata and static file URLs."""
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


def _register_bundle_artifacts(
    settings: Settings, case_id: str, bundle_id: str, bundle_dir: Path
) -> None:
    db_path = settings.resolved_database_path
    artifacts = sorted(
        p
        for p in bundle_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_ARTIFACT_SUFFIXES
    )
    for idx, artifact in enumerate(artifacts, start=1):
        sha256 = db.compute_file_sha256(artifact)
        db.upsert_case_document(
            db_path,
            case_id=case_id,
            filename=artifact.name,
            neutral_alias=build_neutral_doc_alias(idx, artifact.suffix),
            display_label=neutral_display_label(bundle_id, idx, None),
            silo=None,
            file_path=str(artifact.relative_to(settings.resolved_bundles_dir.parent.parent)),
            sha256=sha256,
            document_type=None,
        )


@router.post("/cases/from-bundle/{bundle_id}", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_blind_case_from_bundle(
    bundle_id: str,
    response: Response,
    case_name: Optional[str] = Query(default=None),
    reuse_existing: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
) -> CaseDetail:
    """Create a blind case from a bundle using neutral aliases, or reuse latest completed case."""
    bundle_dir = settings.resolved_bundles_dir / bundle_id
    if not bundle_dir.is_dir():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bundle '{bundle_id}' not found.",
        )

    db_path = settings.resolved_database_path
    if reuse_existing:
        existing_row = db.get_latest_completed_case_for_bundle(db_path, bundle_id)
        if existing_row is not None:
            response.status_code = status.HTTP_200_OK
            return _hydrate_case_detail(settings, existing_row)

    case_row = db.create_case(
        db_path,
        case_name=case_name or neutral_bundle_label(bundle_id),
        bundle_id=bundle_id,
        status=CaseStatus.CREATED.value,
    )
    _register_bundle_artifacts(settings, case_row["case_id"], bundle_id, bundle_dir)
    return _hydrate_case_detail(settings, case_row)


@router.post("/cases", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_case(
    payload: CaseCreateRequest,
    settings: Settings = Depends(get_settings),
) -> CaseDetail:
    """Create a case, optionally registering blind document artifacts from a bundle."""
    db_path = settings.resolved_database_path
    bundle_dir: Optional[Path] = None

    if payload.bundle_id:
        bundle_dir = settings.resolved_bundles_dir / payload.bundle_id
        if not bundle_dir.is_dir():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Bundle '{payload.bundle_id}' not found.",
            )

    case_name = (
        payload.case_name
        or (neutral_bundle_label(payload.bundle_id) if payload.bundle_id else None)
    )
    if not case_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Either 'case_name' or 'bundle_id' must be provided.",
        )

    case_row = db.create_case(
        db_path,
        case_name=case_name,
        bundle_id=payload.bundle_id,
        case_type=payload.case_type.value if payload.case_type else None,
        status=CaseStatus.CREATED.value,
        jurisdiction=payload.jurisdiction.model_dump() if payload.jurisdiction else None,
        financial_context=(
            payload.financial_context.model_dump() if payload.financial_context else None
        ),
        canonical_property=(
            payload.canonical_property.model_dump() if payload.canonical_property else None
        ),
    )

    if bundle_dir is not None and payload.bundle_id:
        _register_bundle_artifacts(settings, case_row["case_id"], payload.bundle_id, bundle_dir)

    return _hydrate_case_detail(settings, case_row)


@router.post("/cases/upload", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
async def upload_case_documents(
    request: Request,
    response: Response,
    files: List[UploadFile] = File(...),
    case_name: Optional[str] = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> CaseDetail:
    """Validate magic bytes, hash raw content once in RAM, and batch envelope encryption + SQLite."""
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one PDF or image file must be uploaded.",
        )

    t_read_start = time.perf_counter()
    raw_items: List[tuple[str, str, bytes]] = []
    for idx, upload in enumerate(files, start=1):
        raw_filename = (upload.filename or f"upload_{idx}.bin").replace("\\", "/")
        orig_name = Path(raw_filename).name or f"upload_{idx}.bin"
        suffix = Path(orig_name).suffix.lower()
        content = await upload.read()
        if suffix not in SUPPORTED_ARTIFACT_SUFFIXES:
            continue
        raw_items.append((orig_name, suffix, content))
    read_ms = round((time.perf_counter() - t_read_start) * 1000, 2)

    if not raw_items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No supported document files found. Allowed formats: PDF, PNG, JPG, WEBP, TIF.",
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

    forwarded_proto = (
        request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    )
    transit_mode = (
        "https"
        if (request.url.scheme == "https" or forwarded_proto == "https")
        else "local-dev-http"
    )

    def _process_and_persist_sync() -> tuple[CaseDetail, str]:
        t_hash_start = time.perf_counter()
        validated: List[tuple[str, str, str, bytes, str]] = []
        for orig_name, suffix, content in raw_items:
            try:
                canonical_ext, mime_type = validate_document_magic_bytes(content, suffix)
            except DocumentValidationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Rejected '{orig_name}': {exc}",
                ) from exc
            sha256 = hashlib.sha256(content).hexdigest()
            validated.append((orig_name, canonical_ext, mime_type, content, sha256))
        hash_ms = round((time.perf_counter() - t_hash_start) * 1000, 2)

        db_path = settings.resolved_database_path
        case_id = f"CASE-{uuid4().hex[:10].upper()}"
        upload_dir = settings.resolved_uploads_dir / case_id
        upload_dir.mkdir(parents=True, exist_ok=True)
        resolved_name = case_name or f"Uploaded Land Record Case ({case_id})"
        now = db.utc_now_iso()

        t_enc_acc = 0.0
        t_db_start = time.perf_counter()
        encrypted_entries: List[EncryptedFileEntry] = []
        doc_records: List[CaseDocumentRecord] = []
        plaintext_total = 0
        ciphertext_total = 0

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
                (case_id, resolved_name, CaseStatus.CREATED.value, "[]", now, now),
            )

            seen_filenames: set[str] = set()
            for idx, (orig_name, suffix, mime_type, content, sha256) in enumerate(
                validated, start=1
            ):
                neutral_alias = build_neutral_doc_alias(idx, suffix)
                doc_type = _infer_document_type(orig_name)
                silo = _infer_silo(doc_type)
                label = neutral_display_label(None, idx, doc_type)
                plaintext_total += len(content)

                # Look up cached extraction inside the same open SQLite connection
                cached_row = conn.execute(
                    """
                    SELECT * FROM extraction_cache
                    WHERE sha256 = ? AND extractor_version = 'v2_ps1_bilingual'
                    """,
                    (sha256,),
                ).fetchone()
                ext_obj = db._json_loads(cached_row["extraction_json"]) if cached_row else None
                sum_obj = db._json_loads(cached_row["family_summary_json"]) if cached_row else None
                cache_hit = bool(cached_row is not None and ext_obj is not None)
                if cache_hit and cached_row is not None:
                    doc_type = doc_type or cached_row["document_type"]
                    silo = silo or cached_row["silo"]

                # Ensure distinct filename key within the case batch
                unique_filename = orig_name
                if unique_filename in seen_filenames:
                    stem = Path(orig_name).stem
                    unique_filename = f"{stem}_{idx}{suffix}"
                seen_filenames.add(unique_filename)

                cur = conn.execute(
                    """
                    INSERT INTO case_documents (
                        case_id, filename, neutral_alias, display_label, silo,
                        file_path, sha256, document_type, extraction_json,
                        family_summary_json, cache_hit, is_encrypted, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        case_id,
                        unique_filename,
                        neutral_alias,
                        label,
                        silo,
                        sha256,
                        doc_type,
                        db._json_dumps(ext_obj),
                        db._json_dumps(sum_obj),
                        1 if cache_hit else 0,
                        now,
                    ),
                )
                doc_id_int = int(cur.lastrowid)
                doc_id_str = str(doc_id_int)

                t_file_start = time.perf_counter()
                if settings.ENCRYPTION_ENABLED and kek is not None:
                    blob = encrypt_document(
                        content,
                        kek,
                        case_id=case_id,
                        doc_id=doc_id_str,
                        key_version=settings.ENCRYPTION_KEY_VERSION,
                        kek_cipher=kek_cipher,
                    )
                    target_path = upload_dir / f"{neutral_alias}.enc"
                    target_path.write_bytes(blob.ciphertext)
                    cipher_size = len(blob.ciphertext)
                    ciphertext_total += cipher_size
                    file_elapsed = time.perf_counter() - t_file_start
                    t_enc_acc += file_elapsed
                    file_ms = round(file_elapsed * 1000, 2)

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
                    encrypted_entries.append(
                        EncryptedFileEntry(
                            neutral_alias=neutral_alias,
                            mime_type=mime_type,
                            size_bytes=len(content),
                            cipher_size_bytes=cipher_size,
                            nonce_fingerprint=blob.nonce_fingerprint,
                            key_version=blob.key_version,
                            encrypt_ms=file_ms,
                        )
                    )
                    is_enc_flag = True
                    enc_ver: Optional[str] = blob.key_version
                else:
                    target_path = upload_dir / neutral_alias
                    target_path.write_bytes(content)
                    cipher_size = len(content)
                    ciphertext_total += cipher_size
                    file_elapsed = time.perf_counter() - t_file_start
                    t_enc_acc += file_elapsed
                    file_ms = round(file_elapsed * 1000, 2)

                    conn.execute(
                        """
                        UPDATE case_documents
                        SET file_path = ?, is_encrypted = 0, cipher_size_bytes = ?
                        WHERE id = ?
                        """,
                        (str(target_path), cipher_size, doc_id_int),
                    )
                    encrypted_entries.append(
                        EncryptedFileEntry(
                            neutral_alias=neutral_alias,
                            mime_type=mime_type,
                            size_bytes=len(content),
                            cipher_size_bytes=cipher_size,
                            nonce_fingerprint="plaintext",
                            key_version="none",
                            encrypt_ms=file_ms,
                        )
                    )
                    is_enc_flag = False
                    enc_ver = None

                doc_records.append(
                    CaseDocumentRecord(
                        id=doc_id_int,
                        case_id=case_id,
                        filename=unique_filename,
                        neutral_alias=neutral_alias,
                        display_label=label,
                        silo=SiloType(silo) if silo else None,
                        file_path=str(target_path),
                        static_url=f"/api/cases/{case_id}/documents/{doc_id_int}/file",
                        sha256=sha256,
                        document_type=doc_type,
                        extraction=ext_obj,
                        family_summary=sum_obj,
                        cache_hit=cache_hit,
                        is_encrypted=is_enc_flag,
                        enc_key_version=enc_ver,
                        cipher_size_bytes=cipher_size,
                        created_at=now,
                    )
                )

        db_total_ms = round(max(0.0, (time.perf_counter() - t_db_start) - t_enc_acc) * 1000, 2)
        total_encrypt_ms = round(t_enc_acc * 1000, 2)

        encryption_summary = EncryptionSummary(
            enabled=settings.ENCRYPTION_ENABLED,
            algorithm=(
                ENCRYPTION_ALGORITHM_DETAIL
                if settings.ENCRYPTION_ENABLED
                else "NONE (Plaintext)"
            ),
            key_version=(
                settings.ENCRYPTION_KEY_VERSION
                if settings.ENCRYPTION_ENABLED
                else "none"
            ),
            aad_binding="case_id|doc_id",
            transit_mode=transit_mode,
            pqc_tls_proxy="X25519MLKEM768 (edge proxy config ready)",
            pqc_signing_ready=settings.pqc_signing_ready,
            total_encrypt_ms=total_encrypt_ms,
            plaintext_bytes_total=plaintext_total,
            ciphertext_bytes_total=ciphertext_total,
            files=encrypted_entries,
        )

        detail = CaseDetail(
            case_id=case_id,
            bundle_id=None,
            case_name=resolved_name,
            case_type=None,
            status=CaseStatus.CREATED,
            current_stage="IDLE",
            stage_progress=[],
            run_mode=None,
            error_message=None,
            jurisdiction=None,
            financial_context=None,
            canonical_property=None,
            language_detected=[],
            documents=doc_records,
            co_heirs=[],
            latest_audit=None,
            latest_readiness=None,
            cure_events=[],
            encryption_summary=encryption_summary,
            created_at=now,
            updated_at=now,
        )
        server_timing = (
            f"read;dur={read_ms}, hash;dur={hash_ms}, "
            f"encrypt;dur={total_encrypt_ms}, db;dur={db_total_ms}"
        )
        return detail, server_timing

    detail, server_timing = await asyncio.to_thread(_process_and_persist_sync)
    response.headers["Server-Timing"] = server_timing
    return detail


@router.get("/cases/{case_id}", response_model=CaseDetail)
def get_case(case_id: str, settings: Settings = Depends(get_settings)) -> CaseDetail:
    """Fetch full case details including documents, co-heirs, audit, readiness, and cures."""
    case_row = _require_case(settings, case_id)
    return _hydrate_case_detail(settings, case_row)


@router.get("/cases/{case_id}/status", response_model=CaseStatusResponse)
def get_case_status(
    case_id: str, settings: Settings = Depends(get_settings)
) -> CaseStatusResponse:
    """Lightweight non-blocking stage progress poll endpoint."""
    snap = db.get_case_status_snapshot(settings.resolved_database_path, case_id)
    if snap is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )
    return CaseStatusResponse.model_validate(snap)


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
            is_encrypted=bool(d.get("is_encrypted")),
            enc_key_version=d.get("enc_key_version"),
            cipher_size_bytes=d.get("cipher_size_bytes"),
            created_at=d["created_at"],
        )
        for d in docs
    ]


@router.get("/cases/{case_id}/documents/{doc_id}/file")
def stream_case_document_file(
    case_id: str,
    doc_id: int,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Safely stream an uploaded or sample PDF/PNG file, decrypting .enc blobs strictly in RAM."""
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

    try:
        doc_payload = dict(target_doc)
        if case_row.get("bundle_id"):
            doc_payload["bundle_id"] = case_row["bundle_id"]
        raw_bytes = read_case_document_bytes(doc_payload, settings=settings)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to decrypt document '{target_doc['neutral_alias']}': {type(exc).__name__}",
        ) from exc

    alias = target_doc["neutral_alias"]
    mime_type, _ = mimetypes.guess_type(alias)
    if not mime_type:
        mime_type = {
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".tif": "image/tiff",
            ".tiff": "image/tiff",
        }.get(Path(alias).suffix.lower(), "application/octet-stream")

    return Response(
        content=raw_bytes,
        media_type=mime_type,
        headers={"Content-Disposition": f'inline; filename="{alias}"'},
    )


# ---------------------------------------------------------------------------
# Live 5-Agent Pipeline Execution, Audit, Matrix, Co-Heirs, Cures, Readiness & Petitions
# ---------------------------------------------------------------------------


@router.post("/cases/{case_id}/run", response_model=CaseDetail)
def run_case_pipeline(
    case_id: str,
    use_cache: bool = Query(default=True),
    force_reextract: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
) -> CaseDetail:
    """Execute the 5-agent Landtitle AI pipeline in a worker thread so /status polling stays responsive."""
    _require_case(settings, case_id)
    db_path = settings.resolved_database_path

    docs = db.list_case_documents(db_path, case_id)
    if not docs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Case '{case_id}' has no documents attached.",
        )

    doc_set_sha256 = db.compute_doc_set_sha256([d["sha256"] for d in docs])
    has_pipeline_cache = bool(
        use_cache
        and not force_reextract
        and lookup_pipeline_cache(db_path, doc_set_sha256, settings) is not None
    )

    if (
        not has_pipeline_cache
        and not settings.openrouter_configured
        and not settings.gemini_configured
        and not settings.groq_configured
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM API keys configured (OPENROUTER_API_KEYS / GEMINI_API_KEYS / GROQ_API_KEYS).",
        )

    orchestrator = PipelineOrchestrator(settings=settings)
    try:
        asyncio.run(
            orchestrator.run_case(
                case_id,
                use_cache=use_cache,
                force_reextract=force_reextract,
            )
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
