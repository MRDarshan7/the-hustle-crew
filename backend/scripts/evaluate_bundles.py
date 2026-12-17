"""Blind end-to-end evaluation harness across Bundles A, B, C, and D.

Runs the live 5-agent pipeline strictly blind (neutral aliases only; never
passes ground_truth.json into any prompt or case setup) and compares outputs
against data/bundles/*/ground_truth.json afterward.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Set

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app import db
from backend.app.agents.orchestrator import PipelineOrchestrator
from backend.app.config import get_settings
from backend.app.privacy import build_neutral_doc_alias, neutral_bundle_label, neutral_display_label
from backend.app.schemas import CaseStatus

SUPPORTED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def _create_blind_bundle_case(bundle_dir: Path) -> str:
    settings = get_settings()
    db_path = settings.resolved_database_path
    bundle_id = bundle_dir.name
    case_row = db.create_case(
        db_path,
        case_name=f"Eval {neutral_bundle_label(bundle_id)}",
        bundle_id=bundle_id,
        status=CaseStatus.CREATED.value,
    )
    artifacts = sorted(
        p
        for p in bundle_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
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
            file_path=str(artifact.relative_to(ROOT_DIR)),
            sha256=sha256,
            document_type=None,
        )
    return case_row["case_id"]


async def evaluate_all(
    *,
    use_cache: bool = True,
    force_reextract: bool = False,
) -> List[Dict[str, Any]]:
    settings = get_settings()
    db.init_db(settings.resolved_database_path)
    bundles_dir = settings.resolved_bundles_dir
    bundle_dirs = sorted(p for p in bundles_dir.iterdir() if p.is_dir())

    rows: List[Dict[str, Any]] = []
    for bundle_dir in bundle_dirs:
        gt_path = bundle_dir / "ground_truth.json"
        gt = json.loads(gt_path.read_text(encoding="utf-8"))
        expected_cats: Set[str] = {
            d["category"] for d in gt.get("discrepancies", [])
        }
        expected_heirs = len(gt.get("legal_heirs", []))
        expected_outcome = gt.get("expected_outcome", {})
        expected_score = expected_outcome.get("bankability_score")
        expected_status = (
            gt.get("readiness_assessment", {}).get("overall_status")
            or expected_outcome.get("collateral_status")
        )

        print(f"[eval] starting {bundle_dir.name} ({len(gt.get('documents', []))} docs)...", flush=True)
        case_id = _create_blind_bundle_case(bundle_dir)
        orchestrator = PipelineOrchestrator(settings=settings)
        t0 = time.perf_counter()
        try:
            result = await orchestrator.run_case(
                case_id,
                use_cache=use_cache,
                force_reextract=force_reextract,
            )
            elapsed = time.perf_counter() - t0
            print(f"[eval] finished {bundle_dir.name} in {elapsed:.1f}s (disc={len(result['audit'].discrepancies)}, score={result['readiness'].title_readiness_score})", flush=True)
            audit = result["audit"]
            readiness = result["readiness"]
            trace = result["provider_trace"]

            detected_cats: Set[str] = {d.category.value for d in audit.discrepancies}
            tp = len(expected_cats & detected_cats)
            recall = (tp / len(expected_cats)) if expected_cats else (1.0 if not detected_cats else 0.0)
            precision = (tp / len(detected_cats)) if detected_cats else (1.0 if not expected_cats else 0.0)

            slots = sorted({str(v.get("key_slot")) for v in trace.values() if v.get("key_slot")})
            rows.append(
                {
                    "bundle": bundle_dir.name,
                    "docs_extracted": len(db.list_case_documents(settings.resolved_database_path, case_id)),
                    "docs_expected": len(gt.get("documents", [])),
                    "disc_detected": len(audit.discrepancies),
                    "disc_expected": len(gt.get("discrepancies", [])),
                    "recall": recall,
                    "precision": precision,
                    "missed": sorted(expected_cats - detected_cats),
                    "extra": sorted(detected_cats - expected_cats),
                    "heirs_found": len(audit.lineage_graph.legal_heirs) if audit.lineage_graph else 0,
                    "heirs_expected": expected_heirs,
                    "score_actual": readiness.title_readiness_score,
                    "score_expected": expected_score,
                    "status_actual": readiness.overall_status.value,
                    "status_expected": expected_status,
                    "latency_s": round(elapsed, 2),
                    "slots": slots,
                    "error": None,
                }
            )
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            rows.append(
                {
                    "bundle": bundle_dir.name,
                    "docs_extracted": 0,
                    "docs_expected": len(gt.get("documents", [])),
                    "disc_detected": 0,
                    "disc_expected": len(gt.get("discrepancies", [])),
                    "recall": 0.0,
                    "precision": 0.0,
                    "missed": sorted(expected_cats),
                    "extra": [],
                    "heirs_found": 0,
                    "heirs_expected": expected_heirs,
                    "score_actual": None,
                    "score_expected": expected_score,
                    "status_actual": "ERROR",
                    "status_expected": expected_status,
                    "latency_s": round(elapsed, 2),
                    "slots": [],
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
        finally:
            db.delete_case(settings.resolved_database_path, case_id)

    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Blind evaluation across Bundles A-D.")
    parser.add_argument(
        "--use-cache",
        action="store_true",
        default=True,
        help="Reuse SQLite SHA-256 Agent 1 extraction cache (default: enabled).",
    )
    parser.add_argument(
        "--force-reextract",
        action="store_true",
        default=False,
        help="Bypass SHA-256 extraction cache and re-run Agent 1 Gemini OCR.",
    )
    args = parser.parse_args()

    results = asyncio.run(
        evaluate_all(
            use_cache=args.use_cache,
            force_reextract=args.force_reextract,
        )
    )

    print("\n=== Landtitle AI Blind Evaluation (Bundles A-D) ===")
    header = (
        f"{'Bundle':34} | {'Docs':5} | {'Disc':5} | {'Rec':5} | {'Prec':5} | "
        f"{'Heirs':5} | {'Score(A/E)':10} | {'Status(Actual -> Expected)':44} | {'Time':6} | Providers"
    )
    print(header)
    print("-" * len(header))
    for r in results:
        docs_s = f"{r['docs_extracted']}/{r['docs_expected']}"
        disc_s = f"{r['disc_detected']}/{r['disc_expected']}"
        heirs_s = f"{r['heirs_found']}/{r['heirs_expected']}"
        score_s = f"{r['score_actual']}/{r['score_expected']}"
        status_s = f"{r['status_actual']} -> {r['status_expected']}"
        print(
            f"{r['bundle']:34} | {docs_s:5} | {disc_s:5} | {r['recall']:5.2f} | {r['precision']:5.2f} | "
            f"{heirs_s:5} | {score_s:10} | {status_s[:44]:44} | {r['latency_s']:5.1f}s | {', '.join(r['slots'])}"
        )
        if r["missed"]:
            print(f"   MISSED categories: {r['missed']}")
        if r["extra"]:
            print(f"   EXTRA  categories: {r['extra']}")
        if r["error"]:
            print(f"   ERROR: {r['error']}")


if __name__ == "__main__":
    main()
