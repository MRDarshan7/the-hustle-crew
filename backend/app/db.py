"""SQLite persistence layer and CRUD helpers for Landtitle AI (Phase 1.5).

Tables:
- cases: Case lifecycle metadata and structured property/context JSON blobs.
- extraction_cache: Content-addressed SHA-256 cache for Gemini extractions & family summaries.
- case_documents: Per-case document rows with sha256, neutral_alias, display_label, and silo.
- co_heir_records: Co-heir status and participation/discussion tracking.
- cure_events: Curative actions logged against a case.
- audit_results: Discrepancy audits, silo completeness, register matrix, and title lineage.
- readiness_assessments: 3-pillar Title Readiness assessments (Fair Sale, Inheritance, Bank Pledge).
- case_artifacts: Drafted petitions, Tahsildar briefs, and Civil Court dossiers.
"""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional
from uuid import uuid4


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


def compute_file_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest of a file using streaming chunks."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_doc_set_sha256(
    file_hashes: List[str],
    *,
    pipeline_version: Optional[str] = None,
    model_id: Optional[str] = None,
) -> str:
    """Compute an order- and filename-independent SHA-256 over sorted document hashes."""
    joined = "|".join(sorted(file_hashes))
    if pipeline_version:
        joined = f"{pipeline_version}|{model_id or ''}|{joined}"
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a configured SQLite connection with foreign keys and WAL mode enabled."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    """Create Phase 1.5 SQLite tables and indexes if they do not already exist."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS cases (
                case_id TEXT PRIMARY KEY,
                bundle_id TEXT,
                case_name TEXT NOT NULL,
                case_type TEXT,
                status TEXT NOT NULL DEFAULT 'CREATED',
                jurisdiction_json TEXT,
                financial_context_json TEXT,
                canonical_property_json TEXT,
                language_detected_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS extraction_cache (
                sha256 TEXT PRIMARY KEY,
                extractor_version TEXT NOT NULL DEFAULT 'v2_ps1_bilingual',
                silo TEXT,
                document_type TEXT,
                extraction_json TEXT NOT NULL,
                family_summary_json TEXT,
                model_name TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS case_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                neutral_alias TEXT NOT NULL,
                display_label TEXT NOT NULL,
                silo TEXT,
                file_path TEXT,
                sha256 TEXT NOT NULL,
                document_type TEXT,
                extraction_json TEXT,
                family_summary_json TEXT,
                cache_hit INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(case_id, filename),
                FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_case_documents_case
                ON case_documents(case_id);
            CREATE INDEX IF NOT EXISTS idx_case_documents_sha256
                ON case_documents(sha256);

            CREATE TABLE IF NOT EXISTS co_heir_records (
                heir_id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                name TEXT NOT NULL,
                relationship TEXT NOT NULL,
                status TEXT NOT NULL,
                consent_obtained INTEGER NOT NULL DEFAULT 0,
                discussion_status TEXT NOT NULL DEFAULT 'NOT_CONTACTED',
                estimated_share_label TEXT,
                preferred_language TEXT NOT NULL DEFAULT 'ta',
                discussion_summary_en TEXT,
                discussion_summary_ta TEXT,
                notes TEXT,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_co_heirs_case
                ON co_heir_records(case_id);

            CREATE TABLE IF NOT EXISTS cure_events (
                event_id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                cure_id TEXT NOT NULL,
                discrepancy_id TEXT,
                action TEXT NOT NULL,
                status_after TEXT NOT NULL,
                actor TEXT NOT NULL,
                evidence_note TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_cure_events_case
                ON cure_events(case_id, created_at ASC);

            CREATE TABLE IF NOT EXISTS audit_results (
                audit_id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                pipeline_mode TEXT NOT NULL,
                discrepancy_count INTEGER NOT NULL,
                audit_payload_json TEXT NOT NULL,
                register_matrix_json TEXT,
                provider_trace_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_audit_results_case
                ON audit_results(case_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS readiness_assessments (
                assessment_id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                title_readiness_score INTEGER NOT NULL,
                overall_status TEXT NOT NULL,
                collateral_status TEXT NOT NULL,
                assessment_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_readiness_case
                ON readiness_assessments(case_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS case_artifacts (
                artifact_id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                artifact_type TEXT NOT NULL,
                title TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'en',
                content_markdown TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_case_artifacts_lookup
                ON case_artifacts(case_id, artifact_type, created_at DESC);

            CREATE TABLE IF NOT EXISTS pipeline_cache (
                doc_set_sha256 TEXT NOT NULL,
                pipeline_version TEXT NOT NULL,
                extractions_json TEXT NOT NULL,
                audit_payload_json TEXT NOT NULL,
                register_matrix_json TEXT,
                co_heirs_json TEXT NOT NULL,
                artifacts_json TEXT NOT NULL,
                language_detected_json TEXT,
                provider_trace_json TEXT,
                created_at TEXT NOT NULL,
                PRIMARY KEY (doc_set_sha256, pipeline_version)
            );

            CREATE TABLE IF NOT EXISTS integration_assessments (
                assessment_id TEXT PRIMARY KEY,
                client_id TEXT NOT NULL,
                reference_id TEXT,
                purpose TEXT NOT NULL DEFAULT 'all',
                idempotency_key TEXT,
                case_id TEXT NOT NULL,
                status TEXT NOT NULL,
                progress_stage TEXT,
                error_message TEXT,
                cache_hit INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE UNIQUE INDEX IF NOT EXISTS idx_integration_idempotency
                ON integration_assessments(client_id, idempotency_key)
                WHERE idempotency_key IS NOT NULL;

            CREATE INDEX IF NOT EXISTS idx_integration_client_created
                ON integration_assessments(client_id, created_at DESC);
            """
        )
        _ensure_column(conn, "cases", "current_stage", "TEXT NOT NULL DEFAULT 'IDLE'")
        _ensure_column(conn, "cases", "stage_progress_json", "TEXT")
        _ensure_column(conn, "cases", "run_mode", "TEXT")
        _ensure_column(conn, "cases", "error_message", "TEXT")
        _ensure_column(
            conn,
            "extraction_cache",
            "extractor_version",
            "TEXT NOT NULL DEFAULT 'v1'",
        )
        _ensure_column(conn, "extraction_cache", "silo", "TEXT")
        _ensure_column(conn, "audit_results", "provider_trace_json", "TEXT")
        _ensure_column(conn, "case_documents", "is_encrypted", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "case_documents", "enc_nonce_b64", "TEXT")
        _ensure_column(conn, "case_documents", "wrapped_dek_b64", "TEXT")
        _ensure_column(conn, "case_documents", "wrap_nonce_b64", "TEXT")
        _ensure_column(conn, "case_documents", "enc_key_version", "TEXT")
        _ensure_column(conn, "case_documents", "enc_aad", "TEXT")
        _ensure_column(conn, "case_documents", "cipher_size_bytes", "INTEGER")


def _ensure_column(
    conn: sqlite3.Connection, table_name: str, column_name: str, column_def: str
) -> None:
    cols = {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table_name});").fetchall()
    }
    if column_name not in cols:
        conn.execute(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def};"
        )


def check_db_health(db_path: Path) -> bool:
    """Verify SQLite connection and basic query execution."""
    try:
        with get_connection(db_path) as conn:
            conn.execute("SELECT 1;").fetchone()
        return True
    except Exception:
        return False


def _json_dumps(value: Any) -> Optional[str]:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def _json_loads(value: Optional[str]) -> Any:
    if not value:
        return None
    return json.loads(value)


# ---------------------------------------------------------------------------
# Cases CRUD
# ---------------------------------------------------------------------------


def create_case(
    db_path: Path,
    *,
    case_name: str,
    bundle_id: Optional[str] = None,
    case_type: Optional[str] = None,
    status: str = "CREATED",
    jurisdiction: Optional[Dict[str, Any]] = None,
    financial_context: Optional[Dict[str, Any]] = None,
    canonical_property: Optional[Dict[str, Any]] = None,
    language_detected: Optional[List[str]] = None,
    case_id: Optional[str] = None,
) -> Dict[str, Any]:
    cid = case_id or f"CASE-{uuid4().hex[:10].upper()}"
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO cases (
                case_id, bundle_id, case_name, case_type, status,
                jurisdiction_json, financial_context_json, canonical_property_json,
                language_detected_json, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cid,
                bundle_id,
                case_name,
                case_type,
                status,
                _json_dumps(jurisdiction),
                _json_dumps(financial_context),
                _json_dumps(canonical_property),
                _json_dumps(language_detected or []),
                now,
                now,
            ),
        )
    created = get_case(db_path, cid)
    assert created is not None
    return created


def get_case(db_path: Path, case_id: str) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM cases WHERE case_id = ?",
            (case_id,),
        ).fetchone()
    if row is None:
        return None
    return _row_to_case_dict(row)


def get_latest_completed_case_for_bundle(
    db_path: Path,
    bundle_id: str,
) -> Optional[Dict[str, Any]]:
    """Return the latest finished/scored case matching a bundle_id, or None."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT c.*
            FROM cases c
            WHERE c.bundle_id = ?
              AND c.current_stage = 'DONE'
              AND EXISTS (
                  SELECT 1 FROM readiness_assessments r WHERE r.case_id = c.case_id
              )
              AND EXISTS (
                  SELECT 1 FROM audit_results a WHERE a.case_id = c.case_id
              )
            ORDER BY c.updated_at DESC, c.created_at DESC
            LIMIT 1
            """,
            (bundle_id,),
        ).fetchone()
    if row is None:
        return None
    return _row_to_case_dict(row)


def list_cases(db_path: Path) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                c.*,
                (SELECT COUNT(*) FROM case_documents d WHERE d.case_id = c.case_id) AS document_count,
                (
                    SELECT r.title_readiness_score
                    FROM readiness_assessments r
                    WHERE r.case_id = c.case_id
                    ORDER BY r.created_at DESC
                    LIMIT 1
                ) AS latest_score,
                (
                    SELECT r.overall_status
                    FROM readiness_assessments r
                    WHERE r.case_id = c.case_id
                    ORDER BY r.created_at DESC
                    LIMIT 1
                ) AS latest_overall_status
            FROM cases c
            ORDER BY c.created_at DESC
            """
        ).fetchall()
    return [_row_to_case_dict(r) for r in rows]


def update_case_status(db_path: Path, case_id: str, status: str) -> Optional[Dict[str, Any]]:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE cases SET status = ?, updated_at = ? WHERE case_id = ?",
            (status, now, case_id),
        )
        if cur.rowcount == 0:
            return None
    return get_case(db_path, case_id)


def delete_case(db_path: Path, case_id: str) -> bool:
    with get_connection(db_path) as conn:
        cur = conn.execute("DELETE FROM cases WHERE case_id = ?", (case_id,))
        return cur.rowcount > 0


def update_case_stage(
    db_path: Path,
    case_id: str,
    *,
    current_stage: str,
    stage_progress: List[Dict[str, Any]],
    run_mode: Optional[str] = None,
    error_message: Optional[str] = None,
    status: Optional[str] = None,
) -> None:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        if status is not None:
            conn.execute(
                """
                UPDATE cases
                SET current_stage = ?, stage_progress_json = ?, run_mode = COALESCE(?, run_mode),
                    error_message = ?, status = ?, updated_at = ?
                WHERE case_id = ?
                """,
                (
                    current_stage,
                    _json_dumps(stage_progress),
                    run_mode,
                    error_message,
                    status,
                    now,
                    case_id,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE cases
                SET current_stage = ?, stage_progress_json = ?, run_mode = COALESCE(?, run_mode),
                    error_message = ?, updated_at = ?
                WHERE case_id = ?
                """,
                (
                    current_stage,
                    _json_dumps(stage_progress),
                    run_mode,
                    error_message,
                    now,
                    case_id,
                ),
            )


def get_case_status_snapshot(db_path: Path, case_id: str) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT case_id, status, current_stage, stage_progress_json, run_mode, error_message, updated_at
            FROM cases
            WHERE case_id = ?
            """,
            (case_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "case_id": row["case_id"],
        "status": row["status"],
        "current_stage": row["current_stage"] or "IDLE",
        "stage_progress": _json_loads(row["stage_progress_json"]) or [],
        "run_mode": row["run_mode"],
        "error_message": row["error_message"],
        "updated_at": row["updated_at"],
    }


def _row_to_case_dict(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "case_id": row["case_id"],
        "bundle_id": row["bundle_id"],
        "case_name": row["case_name"],
        "case_type": row["case_type"],
        "status": row["status"],
        "current_stage": (row["current_stage"] if "current_stage" in keys else None) or "IDLE",
        "stage_progress": (
            _json_loads(row["stage_progress_json"]) if "stage_progress_json" in keys else None
        )
        or [],
        "run_mode": row["run_mode"] if "run_mode" in keys else None,
        "error_message": row["error_message"] if "error_message" in keys else None,
        "jurisdiction": _json_loads(row["jurisdiction_json"]),
        "financial_context": _json_loads(row["financial_context_json"]),
        "canonical_property": _json_loads(row["canonical_property_json"]),
        "language_detected": _json_loads(row["language_detected_json"]) or [],
        "document_count": row["document_count"] if "document_count" in keys else 0,
        "latest_score": row["latest_score"] if "latest_score" in keys else None,
        "latest_overall_status": (
            row["latest_overall_status"] if "latest_overall_status" in keys else None
        ),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# ---------------------------------------------------------------------------
# Case Documents & SHA-256 Extraction Cache CRUD
# ---------------------------------------------------------------------------


def get_cached_extraction_by_sha256(
    db_path: Path,
    sha256: str,
    extractor_version: str = "v2_ps1_bilingual",
    model_name: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM extraction_cache
            WHERE sha256 = ? AND extractor_version = ? AND (model_name = ? OR ? IS NULL)
            """,
            (sha256, extractor_version, model_name, model_name),
        ).fetchone()
    if row is None:
        return None
    return {
        "sha256": row["sha256"],
        "extractor_version": row["extractor_version"],
        "silo": row["silo"],
        "document_type": row["document_type"],
        "extraction": _json_loads(row["extraction_json"]),
        "family_summary": _json_loads(row["family_summary_json"]),
        "model_name": row["model_name"],
        "created_at": row["created_at"],
    }


def upsert_cached_extraction(
    db_path: Path,
    *,
    sha256: str,
    document_type: Optional[str],
    extraction: Dict[str, Any],
    family_summary: Optional[Dict[str, Any]] = None,
    model_name: Optional[str] = None,
    extractor_version: str = "v2_ps1_bilingual",
    silo: Optional[str] = None,
) -> None:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO extraction_cache (
                sha256, extractor_version, silo, document_type,
                extraction_json, family_summary_json, model_name, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(sha256) DO UPDATE SET
                extractor_version = excluded.extractor_version,
                silo = excluded.silo,
                document_type = excluded.document_type,
                extraction_json = excluded.extraction_json,
                family_summary_json = excluded.family_summary_json,
                model_name = excluded.model_name,
                created_at = excluded.created_at
            """,
            (
                sha256,
                extractor_version,
                silo,
                document_type,
                _json_dumps(extraction),
                _json_dumps(family_summary),
                model_name,
                now,
            ),
        )


def upsert_case_document(
    db_path: Path,
    *,
    case_id: str,
    filename: str,
    neutral_alias: str,
    display_label: str,
    sha256: str,
    silo: Optional[str] = None,
    file_path: Optional[str] = None,
    document_type: Optional[str] = None,
    extraction: Optional[Dict[str, Any]] = None,
    family_summary: Optional[Dict[str, Any]] = None,
    cache_hit: bool = False,
    is_encrypted: Optional[bool] = None,
    enc_nonce_b64: Optional[str] = None,
    wrapped_dek_b64: Optional[str] = None,
    wrap_nonce_b64: Optional[str] = None,
    enc_key_version: Optional[str] = None,
    enc_aad: Optional[str] = None,
    cipher_size_bytes: Optional[int] = None,
) -> Dict[str, Any]:
    now = utc_now_iso()
    if extraction is None:
        cached = get_cached_extraction_by_sha256(db_path, sha256)
        if cached is not None:
            extraction = cached["extraction"]
            family_summary = family_summary or cached.get("family_summary")
            document_type = document_type or cached["document_type"]
            silo = silo or cached.get("silo")
            cache_hit = True

    enc_flag_param = (1 if is_encrypted else 0) if is_encrypted is not None else None
    enc_flag_insert = enc_flag_param if enc_flag_param is not None else 0

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO case_documents (
                case_id, filename, neutral_alias, display_label, silo,
                file_path, sha256, document_type, extraction_json,
                family_summary_json, cache_hit,
                is_encrypted, enc_nonce_b64, wrapped_dek_b64,
                wrap_nonce_b64, enc_key_version, enc_aad, cipher_size_bytes,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(case_id, filename) DO UPDATE SET
                neutral_alias = excluded.neutral_alias,
                display_label = excluded.display_label,
                silo = excluded.silo,
                file_path = COALESCE(excluded.file_path, case_documents.file_path),
                sha256 = excluded.sha256,
                document_type = excluded.document_type,
                extraction_json = excluded.extraction_json,
                family_summary_json = excluded.family_summary_json,
                cache_hit = excluded.cache_hit,
                is_encrypted = COALESCE(?, case_documents.is_encrypted),
                enc_nonce_b64 = COALESCE(excluded.enc_nonce_b64, case_documents.enc_nonce_b64),
                wrapped_dek_b64 = COALESCE(excluded.wrapped_dek_b64, case_documents.wrapped_dek_b64),
                wrap_nonce_b64 = COALESCE(excluded.wrap_nonce_b64, case_documents.wrap_nonce_b64),
                enc_key_version = COALESCE(excluded.enc_key_version, case_documents.enc_key_version),
                enc_aad = COALESCE(excluded.enc_aad, case_documents.enc_aad),
                cipher_size_bytes = COALESCE(excluded.cipher_size_bytes, case_documents.cipher_size_bytes),
                created_at = excluded.created_at
            """,
            (
                case_id,
                filename,
                neutral_alias,
                display_label,
                silo,
                file_path,
                sha256,
                document_type,
                _json_dumps(extraction),
                _json_dumps(family_summary),
                1 if cache_hit else 0,
                enc_flag_insert,
                enc_nonce_b64,
                wrapped_dek_b64,
                wrap_nonce_b64,
                enc_key_version,
                enc_aad,
                cipher_size_bytes,
                now,
                enc_flag_param,
            ),
        )
        row = conn.execute(
            "SELECT * FROM case_documents WHERE case_id = ? AND filename = ?",
            (case_id, filename),
        ).fetchone()
    assert row is not None
    return _row_to_document_dict(row)


def list_case_documents(db_path: Path, case_id: str) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM case_documents
            WHERE case_id = ?
            ORDER BY neutral_alias ASC, id ASC
            """,
            (case_id,),
        ).fetchall()
    return [_row_to_document_dict(r) for r in rows]


def _row_to_document_dict(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "case_id": row["case_id"],
        "filename": row["filename"],
        "neutral_alias": row["neutral_alias"],
        "display_label": row["display_label"],
        "silo": row["silo"],
        "file_path": row["file_path"],
        "sha256": row["sha256"],
        "document_type": row["document_type"],
        "extraction": _json_loads(row["extraction_json"]),
        "family_summary": _json_loads(row["family_summary_json"]),
        "cache_hit": bool(row["cache_hit"]),
        "is_encrypted": bool(row["is_encrypted"]) if "is_encrypted" in keys else False,
        "enc_nonce_b64": row["enc_nonce_b64"] if "enc_nonce_b64" in keys else None,
        "wrapped_dek_b64": row["wrapped_dek_b64"] if "wrapped_dek_b64" in keys else None,
        "wrap_nonce_b64": row["wrap_nonce_b64"] if "wrap_nonce_b64" in keys else None,
        "enc_key_version": row["enc_key_version"] if "enc_key_version" in keys else None,
        "enc_aad": row["enc_aad"] if "enc_aad" in keys else None,
        "cipher_size_bytes": row["cipher_size_bytes"] if "cipher_size_bytes" in keys else None,
        "created_at": row["created_at"],
    }


# ---------------------------------------------------------------------------
# Co-Heir Records CRUD
# ---------------------------------------------------------------------------


def create_co_heir_record(
    db_path: Path,
    *,
    case_id: str,
    name: str,
    relationship: str,
    status: str,
    consent_obtained: bool = False,
    discussion_status: str = "NOT_CONTACTED",
    estimated_share_label: Optional[str] = None,
    preferred_language: str = "ta",
    discussion_summary_en: Optional[str] = None,
    discussion_summary_ta: Optional[str] = None,
    notes: Optional[str] = None,
    heir_id: Optional[str] = None,
) -> Dict[str, Any]:
    hid = heir_id or f"HEIR-{uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO co_heir_records (
                heir_id, case_id, name, relationship, status,
                consent_obtained, discussion_status, estimated_share_label,
                preferred_language, discussion_summary_en, discussion_summary_ta,
                notes, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                hid,
                case_id,
                name,
                relationship,
                status,
                1 if consent_obtained else 0,
                discussion_status,
                estimated_share_label,
                preferred_language,
                discussion_summary_en,
                discussion_summary_ta,
                notes,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM co_heir_records WHERE heir_id = ?",
            (hid,),
        ).fetchone()
    assert row is not None
    return _row_to_co_heir_dict(row)


def list_co_heirs(db_path: Path, case_id: str) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM co_heir_records WHERE case_id = ? ORDER BY rowid ASC",
            (case_id,),
        ).fetchall()
    return [_row_to_co_heir_dict(r) for r in rows]


def update_co_heir_record(
    db_path: Path,
    *,
    case_id: str,
    heir_id: str,
    updates: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    allowed = {
        "consent_obtained",
        "discussion_status",
        "estimated_share_label",
        "preferred_language",
        "discussion_summary_en",
        "discussion_summary_ta",
        "notes",
    }
    filtered = {k: v for k, v in updates.items() if k in allowed and v is not None}
    if "consent_obtained" in filtered:
        filtered["consent_obtained"] = 1 if filtered["consent_obtained"] else 0
    filtered["updated_at"] = utc_now_iso()

    assignments = ", ".join(f"{col} = ?" for col in filtered.keys())
    params = list(filtered.values()) + [case_id, heir_id]

    with get_connection(db_path) as conn:
        cur = conn.execute(
            f"UPDATE co_heir_records SET {assignments} WHERE case_id = ? AND heir_id = ?",
            params,
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM co_heir_records WHERE case_id = ? AND heir_id = ?",
            (case_id, heir_id),
        ).fetchone()
    return _row_to_co_heir_dict(row) if row is not None else None


def _row_to_co_heir_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "heir_id": row["heir_id"],
        "case_id": row["case_id"],
        "name": row["name"],
        "relationship": row["relationship"],
        "status": row["status"],
        "consent_obtained": bool(row["consent_obtained"]),
        "discussion_status": row["discussion_status"],
        "estimated_share_label": row["estimated_share_label"],
        "preferred_language": row["preferred_language"],
        "discussion_summary_en": row["discussion_summary_en"],
        "discussion_summary_ta": row["discussion_summary_ta"],
        "notes": row["notes"],
        "updated_at": row["updated_at"],
    }


# ---------------------------------------------------------------------------
# Audit Results & Readiness Assessments CRUD
# ---------------------------------------------------------------------------


def save_audit_result(
    db_path: Path,
    *,
    case_id: str,
    pipeline_mode: str,
    discrepancy_count: int,
    audit_payload: Dict[str, Any],
    register_matrix: Optional[Dict[str, Any]] = None,
    provider_trace: Optional[Dict[str, Any]] = None,
    audit_id: Optional[str] = None,
) -> Dict[str, Any]:
    aid = audit_id or f"AUD-{uuid4().hex[:10].upper()}"
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO audit_results (
                audit_id, case_id, pipeline_mode, discrepancy_count,
                audit_payload_json, register_matrix_json, provider_trace_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                aid,
                case_id,
                pipeline_mode,
                discrepancy_count,
                _json_dumps(audit_payload),
                _json_dumps(register_matrix),
                _json_dumps(provider_trace or {}),
                now,
            ),
        )
    saved = get_latest_audit_result(db_path, case_id)
    assert saved is not None
    return saved


def get_latest_audit_result(db_path: Path, case_id: str) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM audit_results
            WHERE case_id = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (case_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "audit_id": row["audit_id"],
        "case_id": row["case_id"],
        "pipeline_mode": row["pipeline_mode"],
        "discrepancy_count": row["discrepancy_count"],
        "audit_payload": _json_loads(row["audit_payload_json"]),
        "register_matrix": _json_loads(row["register_matrix_json"]),
        "provider_trace": _json_loads(row["provider_trace_json"]) or {},
        "created_at": row["created_at"],
    }


def save_readiness_assessment(
    db_path: Path,
    *,
    case_id: str,
    title_readiness_score: int,
    overall_status: str,
    collateral_status: str,
    assessment: Dict[str, Any],
    assessment_id: Optional[str] = None,
) -> Dict[str, Any]:
    rid = assessment_id or f"RDY-{uuid4().hex[:10].upper()}"
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO readiness_assessments (
                assessment_id, case_id, title_readiness_score,
                overall_status, collateral_status, assessment_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rid,
                case_id,
                title_readiness_score,
                overall_status,
                collateral_status,
                _json_dumps(assessment),
                now,
            ),
        )
    saved = get_latest_readiness_assessment(db_path, case_id)
    assert saved is not None
    return saved


def get_latest_readiness_assessment(
    db_path: Path, case_id: str
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM readiness_assessments
            WHERE case_id = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (case_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "assessment_id": row["assessment_id"],
        "case_id": row["case_id"],
        "title_readiness_score": row["title_readiness_score"],
        "overall_status": row["overall_status"],
        "collateral_status": row["collateral_status"],
        "assessment": _json_loads(row["assessment_json"]),
        "created_at": row["created_at"],
    }


# ---------------------------------------------------------------------------
# Cure Events & Case Artifacts CRUD
# ---------------------------------------------------------------------------


def create_cure_event(
    db_path: Path,
    *,
    case_id: str,
    cure_id: str,
    action: str,
    status_after: str,
    actor: str,
    discrepancy_id: Optional[str] = None,
    evidence_note: Optional[str] = None,
    event_id: Optional[str] = None,
) -> Dict[str, Any]:
    eid = event_id or f"CURE-{uuid4().hex[:10].upper()}"
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO cure_events (
                event_id, case_id, cure_id, discrepancy_id,
                action, status_after, actor, evidence_note, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                eid,
                case_id,
                cure_id,
                discrepancy_id,
                action,
                status_after,
                actor,
                evidence_note,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM cure_events WHERE event_id = ?",
            (eid,),
        ).fetchone()
    assert row is not None
    return _row_to_cure_event_dict(row)


def list_cure_events(db_path: Path, case_id: str) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM cure_events
            WHERE case_id = ?
            ORDER BY created_at ASC
            """,
            (case_id,),
        ).fetchall()
    return [_row_to_cure_event_dict(r) for r in rows]


def _row_to_cure_event_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "event_id": row["event_id"],
        "case_id": row["case_id"],
        "cure_id": row["cure_id"],
        "discrepancy_id": row["discrepancy_id"],
        "action": row["action"],
        "status_after": row["status_after"],
        "actor": row["actor"],
        "evidence_note": row["evidence_note"],
        "created_at": row["created_at"],
    }


def save_case_artifact(
    db_path: Path,
    *,
    case_id: str,
    artifact_type: str,
    title: str,
    content_markdown: str,
    language: str = "en",
    artifact_id: Optional[str] = None,
) -> Dict[str, Any]:
    aid = artifact_id or f"ART-{uuid4().hex[:10].upper()}"
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO case_artifacts (
                artifact_id, case_id, artifact_type, title,
                language, content_markdown, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (aid, case_id, artifact_type, title, language, content_markdown, now),
        )
        row = conn.execute(
            "SELECT * FROM case_artifacts WHERE artifact_id = ?",
            (aid,),
        ).fetchone()
    assert row is not None
    return dict(row)


def get_latest_case_artifact(
    db_path: Path, case_id: str, artifact_type: str
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM case_artifacts
            WHERE case_id = ? AND artifact_type = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (case_id, artifact_type),
        ).fetchone()
    return dict(row) if row is not None else None


def list_latest_case_artifacts(
    db_path: Path, case_id: str
) -> List[Dict[str, Any]]:
    """Return the latest saved artifact record per artifact_type for a case."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM case_artifacts
            WHERE case_id = ?
            ORDER BY created_at DESC, artifact_id DESC
            """,
            (case_id,),
        ).fetchall()
    seen_types = set()
    latest: List[Dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        atype = item.get("artifact_type")
        if atype and atype not in seen_types:
            seen_types.add(atype)
            latest.append(item)
    return latest


def clear_case_artifacts(db_path: Path, case_id: str) -> None:
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM case_artifacts WHERE case_id = ?", (case_id,))


def replace_co_heirs_preserving_discussions(
    db_path: Path, case_id: str, heirs: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Sync co-heir records from Agent 2 while preserving existing manual discussion/consent edits."""
    existing = {row["name"].strip().lower(): row for row in list_co_heirs(db_path, case_id)}
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM co_heir_records WHERE case_id = ?", (case_id,))

    saved: List[Dict[str, Any]] = []
    for heir in heirs:
        key = heir["name"].strip().lower()
        prev = existing.get(key)
        consent = prev["consent_obtained"] if prev else bool(heir.get("consent_obtained", False))
        discussion_status = (
            prev["discussion_status"]
            if prev
            else heir.get("discussion_status", "CONSENTED" if consent else "NOT_CONTACTED")
        )
        saved.append(
            create_co_heir_record(
                db_path,
                case_id=case_id,
                heir_id=prev["heir_id"] if prev else heir.get("heir_id"),
                name=heir["name"],
                relationship=heir["relationship"],
                status=heir["status"],
                consent_obtained=consent,
                discussion_status=discussion_status,
                estimated_share_label=(prev["estimated_share_label"] if prev else None)
                or heir.get("estimated_share_label"),
                preferred_language=(prev["preferred_language"] if prev else None)
                or heir.get("preferred_language", "ta"),
                discussion_summary_en=(prev["discussion_summary_en"] if prev else None)
                or heir.get("discussion_summary_en"),
                discussion_summary_ta=(prev["discussion_summary_ta"] if prev else None)
                or heir.get("discussion_summary_ta"),
                notes=(prev["notes"] if prev else None) or heir.get("notes"),
            )
        )
    return saved


# ---------------------------------------------------------------------------
# Full Document-Set Pipeline Cache CRUD
# ---------------------------------------------------------------------------


def get_pipeline_cache(
    db_path: Path,
    doc_set_sha256: str,
    pipeline_version: str = "v3_ps1_consistent",
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM pipeline_cache
            WHERE doc_set_sha256 = ? AND pipeline_version = ?
            """,
            (doc_set_sha256, pipeline_version),
        ).fetchone()
    if row is None:
        return None
    return {
        "doc_set_sha256": row["doc_set_sha256"],
        "pipeline_version": row["pipeline_version"],
        "extractions": _json_loads(row["extractions_json"]) or [],
        "audit_payload": _json_loads(row["audit_payload_json"]),
        "register_matrix": _json_loads(row["register_matrix_json"]),
        "co_heirs": _json_loads(row["co_heirs_json"]) or [],
        "artifacts": _json_loads(row["artifacts_json"]) or [],
        "language_detected": _json_loads(row["language_detected_json"]) or [],
        "provider_trace": _json_loads(row["provider_trace_json"]) or {},
        "created_at": row["created_at"],
    }


def upsert_pipeline_cache(
    db_path: Path,
    *,
    doc_set_sha256: str,
    pipeline_version: str,
    extractions: List[Dict[str, Any]],
    audit_payload: Dict[str, Any],
    register_matrix: Optional[Dict[str, Any]],
    co_heirs: List[Dict[str, Any]],
    artifacts: List[Dict[str, Any]],
    language_detected: List[str],
    provider_trace: Dict[str, Any],
) -> None:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO pipeline_cache (
                doc_set_sha256, pipeline_version, extractions_json,
                audit_payload_json, register_matrix_json, co_heirs_json,
                artifacts_json, language_detected_json, provider_trace_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(doc_set_sha256, pipeline_version) DO UPDATE SET
                extractions_json = excluded.extractions_json,
                audit_payload_json = excluded.audit_payload_json,
                register_matrix_json = excluded.register_matrix_json,
                co_heirs_json = excluded.co_heirs_json,
                artifacts_json = excluded.artifacts_json,
                language_detected_json = excluded.language_detected_json,
                provider_trace_json = excluded.provider_trace_json,
                created_at = excluded.created_at
            """,
            (
                doc_set_sha256,
                pipeline_version,
                _json_dumps(extractions),
                _json_dumps(audit_payload),
                _json_dumps(register_matrix),
                _json_dumps(co_heirs),
                _json_dumps(artifacts),
                _json_dumps(language_detected),
                _json_dumps(provider_trace),
                now,
            ),
        )


# ---------------------------------------------------------------------------
# Integration API v1 Assessments CRUD
# ---------------------------------------------------------------------------


def _row_to_integration_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "assessment_id": row["assessment_id"],
        "client_id": row["client_id"],
        "reference_id": row["reference_id"],
        "purpose": row["purpose"],
        "idempotency_key": row["idempotency_key"],
        "case_id": row["case_id"],
        "status": row["status"],
        "progress_stage": row["progress_stage"],
        "error_message": row["error_message"],
        "cache_hit": bool(row["cache_hit"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_integration_assessment(
    db_path: Path,
    *,
    assessment_id: str,
    client_id: str,
    reference_id: Optional[str],
    purpose: str,
    idempotency_key: Optional[str],
    case_id: str,
    status: str = "queued",
    progress_stage: Optional[str] = "Queued",
) -> Dict[str, Any]:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO integration_assessments (
                assessment_id, client_id, reference_id, purpose,
                idempotency_key, case_id, status, progress_stage,
                error_message, cache_hit, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, ?)
            """,
            (
                assessment_id,
                client_id,
                reference_id,
                purpose,
                idempotency_key,
                case_id,
                status,
                progress_stage,
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM integration_assessments WHERE assessment_id = ?",
            (assessment_id,),
        ).fetchone()
    assert row is not None
    return _row_to_integration_dict(row)


def get_integration_assessment(
    db_path: Path, assessment_id: str, client_id: str
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM integration_assessments
            WHERE assessment_id = ? AND client_id = ?
            """,
            (assessment_id, client_id),
        ).fetchone()
    return _row_to_integration_dict(row) if row is not None else None


def get_integration_assessment_by_idempotency(
    db_path: Path, client_id: str, idempotency_key: str
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM integration_assessments
            WHERE client_id = ? AND idempotency_key = ?
            """,
            (client_id, idempotency_key),
        ).fetchone()
    return _row_to_integration_dict(row) if row is not None else None


def list_integration_assessments(
    db_path: Path, client_id: str, *, limit: int = 20
) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM integration_assessments
            WHERE client_id = ?
            ORDER BY created_at DESC, assessment_id DESC
            LIMIT ?
            """,
            (client_id, limit),
        ).fetchall()
    return [_row_to_integration_dict(r) for r in rows]


def update_integration_assessment_status(
    db_path: Path,
    assessment_id: str,
    *,
    status: str,
    progress_stage: Optional[str] = None,
    error_message: Optional[str] = None,
    cache_hit: Optional[bool] = None,
) -> Optional[Dict[str, Any]]:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE integration_assessments
            SET status = ?,
                progress_stage = COALESCE(?, progress_stage),
                error_message = ?,
                cache_hit = COALESCE(?, cache_hit),
                updated_at = ?
            WHERE assessment_id = ?
            """,
            (
                status,
                progress_stage,
                error_message,
                (1 if cache_hit else 0) if cache_hit is not None else None,
                now,
                assessment_id,
            ),
        )
        row = conn.execute(
            "SELECT * FROM integration_assessments WHERE assessment_id = ?",
            (assessment_id,),
        ).fetchone()
    return _row_to_integration_dict(row) if row is not None else None
