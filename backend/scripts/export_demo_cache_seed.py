"""Export verified synthetic demo bundle cache rows into an AES-256-GCM encrypted seed."""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.cache_seed import DEFAULT_SEED_PATH, SEED_AAD, SEED_MAGIC  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.crypto import EnvelopeCryptoError  # noqa: E402
from app.db import compute_doc_set_sha256  # noqa: E402

SYNTHETIC_BUNDLE_IDS = (
    "bundle_a_unpartitioned_estate",
    "bundle_b_boundary_drift",
    "bundle_c_clean_control",
    "bundle_d_heavily_entangled_estate",
)


def export_seed(source_db: Path, output_path: Path) -> None:
    if not source_db.is_file():
        raise FileNotFoundError(f"Source database not found: {source_db}")

    get_settings.cache_clear()
    settings = get_settings()
    try:
        kek = settings.resolve_master_key_bytes()
    except EnvelopeCryptoError as exc:
        raise RuntimeError(
            "Refusing to export seed without a valid 32-byte LANDTITLE_MASTER_KEY."
        ) from exc

    conn = sqlite3.connect(f"file:{source_db.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        placeholders = ",".join("?" for _ in SYNTHETIC_BUNDLE_IDS)
        case_rows = conn.execute(
            f"""
            SELECT case_id, bundle_id
            FROM cases
            WHERE bundle_id IN ({placeholders})
            ORDER BY created_at DESC
            """,
            SYNTHETIC_BUNDLE_IDS,
        ).fetchall()

        bundle_to_case: dict[str, str] = {}
        for row in case_rows:
            bid = row["bundle_id"]
            if bid not in bundle_to_case:
                bundle_to_case[bid] = row["case_id"]

        if len(bundle_to_case) != len(SYNTHETIC_BUNDLE_IDS):
            missing = set(SYNTHETIC_BUNDLE_IDS) - set(bundle_to_case.keys())
            raise RuntimeError(
                f"Source database missing verified synthetic bundles: {sorted(missing)}"
            )

        doc_shas: set[str] = set()
        doc_set_shas: set[str] = set()
        for cid in bundle_to_case.values():
            shas = [
                r["sha256"]
                for r in conn.execute(
                    "SELECT sha256 FROM case_documents WHERE case_id = ?",
                    (cid,),
                ).fetchall()
            ]
            if not shas:
                raise RuntimeError(f"Bundle case '{cid}' has 0 documents.")
            doc_shas.update(shas)
            doc_set_shas.add(compute_doc_set_sha256(shas))

        doc_ph = ",".join("?" for _ in doc_shas)
        extraction_rows = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT sha256, extractor_version, silo, document_type,
                       extraction_json, family_summary_json, model_name, created_at
                FROM extraction_cache
                WHERE sha256 IN ({doc_ph})
                ORDER BY sha256 ASC
                """,
                tuple(sorted(doc_shas)),
            ).fetchall()
        ]

        set_ph = ",".join("?" for _ in doc_set_shas)
        pipeline_rows = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT doc_set_sha256, pipeline_version, extractions_json,
                       audit_payload_json, register_matrix_json, co_heirs_json,
                       artifacts_json, language_detected_json, provider_trace_json, created_at
                FROM pipeline_cache
                WHERE doc_set_sha256 IN ({set_ph})
                ORDER BY doc_set_sha256 ASC, pipeline_version ASC
                """,
                tuple(sorted(doc_set_shas)),
            ).fetchall()
        ]
    finally:
        conn.close()

    if not extraction_rows or not pipeline_rows:
        raise RuntimeError(
            "No matching synthetic extraction_cache or pipeline_cache rows found."
        )

    payload = {
        "format_version": 1,
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "pipeline_cache": pipeline_rows,
        "extraction_cache": extraction_rows,
    }
    json_bytes = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    compressed = gzip.compress(json_bytes, compresslevel=6)
    nonce = os.urandom(12)
    ciphertext = AESGCM(kek).encrypt(nonce, compressed, SEED_AAD)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(SEED_MAGIC + nonce + ciphertext)

    print(
        f"Exported encrypted demo seed: pipeline_cache={len(pipeline_rows)}, "
        f"extraction_cache={len(extraction_rows)}, bytes={output_path.stat().st_size}, "
        f"output={output_path}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export verified synthetic demo bundle caches to encrypted .enc seed."
    )
    parser.add_argument(
        "--source-db",
        type=Path,
        default=PROJECT_ROOT / "backend" / "landtitle_ai.db",
        help="Path to warm source SQLite DB containing synthetic demo bundle caches.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_SEED_PATH,
        help="Destination path for encrypted seed file.",
    )
    args = parser.parse_args()
    export_seed(args.source_db, args.output)


if __name__ == "__main__":
    main()
