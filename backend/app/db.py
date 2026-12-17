"""SQLite persistence layer and CRUD helpers for Landtitle AI.

Tables:
- cases: Case lifecycle metadata and structured context JSON blobs.
- extraction_cache: Content-addressed SHA-256 cache of Gemini extractions.
- document_extractions: Per-case document records linked to SHA-256 cache entries.
- audit_results: Discrepancy audit snapshots and Temenos Collateral Bridge payloads.
- cure_events: Underwriter / applicant cure actions logged against a case.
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


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a configured SQLite connection with foreign keys enabled."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    """Create SQLite tables and indexes if they do not already exist."""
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
                loan_context_json TEXT,
                canonical_property_json TEXT,
                language_detected_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS extraction_cache (
                file_sha256 TEXT PRIMARY KEY,
                document_type TEXT,
                extraction_json TEXT NOT NULL,
                model_name TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS document_extractions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_path TEXT,
                file_sha256 TEXT NOT NULL,
                document_type TEXT,
                extraction_json TEXT,
                cache_hit INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(case_id, filename),
                FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_doc_extractions_case
                ON document_extractions(case_id);
            CREATE INDEX IF NOT EXISTS idx_doc_extractions_sha256
                ON document_extractions(file_sha256);

            CREATE TABLE IF NOT EXISTS audit_results (
                audit_id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                pipeline_mode TEXT NOT NULL,
                collateral_status TEXT NOT NULL,
                bankability_score INTEGER NOT NULL,
                discrepancy_count INTEGER NOT NULL,
                audit_payload_json TEXT NOT NULL,
                temenos_bridge_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_audit_results_case
                ON audit_results(case_id, created_at DESC);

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
            """
        )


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
    loan_context: Optional[Dict[str, Any]] = None,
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
                jurisdiction_json, loan_context_json, canonical_property_json,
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
                _json_dumps(loan_context),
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


def list_cases(db_path: Path) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                c.*,
                (SELECT COUNT(*) FROM document_extractions d WHERE d.case_id = c.case_id) AS document_count,
                (
                    SELECT a.bankability_score
                    FROM audit_results a
                    WHERE a.case_id = c.case_id
                    ORDER BY a.created_at DESC
                    LIMIT 1
                ) AS latest_score,
                (
                    SELECT a.collateral_status
                    FROM audit_results a
                    WHERE a.case_id = c.case_id
                    ORDER BY a.created_at DESC
                    LIMIT 1
                ) AS latest_collateral_status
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


def _row_to_case_dict(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "case_id": row["case_id"],
        "bundle_id": row["bundle_id"],
        "case_name": row["case_name"],
        "case_type": row["case_type"],
        "status": row["status"],
        "jurisdiction": _json_loads(row["jurisdiction_json"]),
        "loan_application_context": _json_loads(row["loan_context_json"]),
        "canonical_property": _json_loads(row["canonical_property_json"]),
        "language_detected": _json_loads(row["language_detected_json"]) or [],
        "document_count": row["document_count"] if "document_count" in keys else 0,
        "latest_score": row["latest_score"] if "latest_score" in keys else None,
        "latest_collateral_status": (
            row["latest_collateral_status"] if "latest_collateral_status" in keys else None
        ),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# ---------------------------------------------------------------------------
# Document Extractions & SHA-256 Cache CRUD
# ---------------------------------------------------------------------------


def get_cached_extraction_by_sha256(
    db_path: Path, file_sha256: str
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM extraction_cache WHERE file_sha256 = ?",
            (file_sha256,),
        ).fetchone()
    if row is None:
        return None
    return {
        "file_sha256": row["file_sha256"],
        "document_type": row["document_type"],
        "extraction": _json_loads(row["extraction_json"]),
        "model_name": row["model_name"],
        "created_at": row["created_at"],
    }


def upsert_cached_extraction(
    db_path: Path,
    *,
    file_sha256: str,
    document_type: Optional[str],
    extraction: Dict[str, Any],
    model_name: Optional[str] = None,
) -> None:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO extraction_cache (
                file_sha256, document_type, extraction_json, model_name, created_at
            )
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(file_sha256) DO UPDATE SET
                document_type = excluded.document_type,
                extraction_json = excluded.extraction_json,
                model_name = excluded.model_name,
                created_at = excluded.created_at
            """,
            (file_sha256, document_type, _json_dumps(extraction), model_name, now),
        )


def upsert_case_document(
    db_path: Path,
    *,
    case_id: str,
    filename: str,
    file_sha256: str,
    file_path: Optional[str] = None,
    document_type: Optional[str] = None,
    extraction: Optional[Dict[str, Any]] = None,
    cache_hit: bool = False,
) -> Dict[str, Any]:
    now = utc_now_iso()
    if extraction is None:
        cached = get_cached_extraction_by_sha256(db_path, file_sha256)
        if cached is not None:
            extraction = cached["extraction"]
            document_type = document_type or cached["document_type"]
            cache_hit = True

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO document_extractions (
                case_id, filename, file_path, file_sha256,
                document_type, extraction_json, cache_hit, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(case_id, filename) DO UPDATE SET
                file_path = excluded.file_path,
                file_sha256 = excluded.file_sha256,
                document_type = excluded.document_type,
                extraction_json = excluded.extraction_json,
                cache_hit = excluded.cache_hit,
                created_at = excluded.created_at
            """,
            (
                case_id,
                filename,
                file_path,
                file_sha256,
                document_type,
                _json_dumps(extraction),
                1 if cache_hit else 0,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM document_extractions WHERE case_id = ? AND filename = ?",
            (case_id, filename),
        ).fetchone()
    assert row is not None
    return _row_to_document_dict(row)


def list_case_documents(db_path: Path, case_id: str) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM document_extractions
            WHERE case_id = ?
            ORDER BY filename ASC
            """,
            (case_id,),
        ).fetchall()
    return [_row_to_document_dict(r) for r in rows]


def _row_to_document_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "case_id": row["case_id"],
        "filename": row["filename"],
        "file_path": row["file_path"],
        "file_sha256": row["file_sha256"],
        "document_type": row["document_type"],
        "extraction": _json_loads(row["extraction_json"]),
        "cache_hit": bool(row["cache_hit"]),
        "created_at": row["created_at"],
    }


# ---------------------------------------------------------------------------
# Audit Results CRUD
# ---------------------------------------------------------------------------


def save_audit_result(
    db_path: Path,
    *,
    case_id: str,
    pipeline_mode: str,
    collateral_status: str,
    bankability_score: int,
    discrepancy_count: int,
    audit_payload: Dict[str, Any],
    temenos_bridge: Dict[str, Any],
    audit_id: Optional[str] = None,
) -> Dict[str, Any]:
    aid = audit_id or f"AUD-{uuid4().hex[:10].upper()}"
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO audit_results (
                audit_id, case_id, pipeline_mode, collateral_status,
                bankability_score, discrepancy_count, audit_payload_json,
                temenos_bridge_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                aid,
                case_id,
                pipeline_mode,
                collateral_status,
                bankability_score,
                discrepancy_count,
                _json_dumps(audit_payload),
                _json_dumps(temenos_bridge),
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
        "collateral_status": row["collateral_status"],
        "bankability_score": row["bankability_score"],
        "discrepancy_count": row["discrepancy_count"],
        "audit_payload": _json_loads(row["audit_payload_json"]),
        "temenos_bridge": _json_loads(row["temenos_bridge_json"]),
        "created_at": row["created_at"],
    }


# ---------------------------------------------------------------------------
# Cure Events CRUD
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
