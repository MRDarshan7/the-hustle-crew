"""5-Agent Pipeline Orchestrator for Landtitle AI."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from .. import db
from ..config import PROJECT_ROOT, Settings, get_settings
from ..crypto import read_case_document_bytes
from ..llm_client import LLMRouter
from ..privacy import neutral_display_label
from ..schemas import (
    AuditResultPayload,
    CanonicalProperty,
    CaseFinancialContext,
    CaseStatus,
    CureEventRecord,
    DocumentType,
    FamilyDocumentSummary,
    GeminiLandDocumentExtraction,
    LegalHeirRecord,
    ReadinessOverallStatus,
    TitleReadinessAssessment,
)
from .cure_planner import CurePlannerAndDrafter
from .discrepancy_auditor import CrossRegisterDiscrepancyAuditor
from .lineage_graph import TitleLineageBuilder
from .readiness_scorer import DeterministicReadinessScorer
from .silo_extractor import EXTRACTOR_VERSION, SiloDocumentExtractor, map_document_type_to_silo

PIPELINE_VERSION = "v3_ps1_consistent"


def active_pipeline_model(settings: Settings) -> str:
    """Return the active primary model identifier governing cache validity."""
    if settings.openrouter_configured:
        return settings.OPENROUTER_MODEL
    if settings.gemini_configured:
        return settings.GEMINI_FLASH_MODEL
    if settings.groq_configured:
        return settings.GROQ_MODEL
    return settings.OPENROUTER_MODEL


def pipeline_cache_version_key(settings: Settings) -> str:
    """Return pipeline cache key combining pipeline version, extractor version, and model ID."""
    return f"{PIPELINE_VERSION}:{EXTRACTOR_VERSION}:{active_pipeline_model(settings)}"


def lookup_pipeline_cache(
    db_path: Path,
    doc_set_sha256: str,
    settings: Settings,
) -> Optional[Dict[str, Any]]:
    """Look up model/extractor-scoped pipeline cache, with safe compatibility for existing warm rows."""
    scoped = db.get_pipeline_cache(
        db_path, doc_set_sha256, pipeline_version=pipeline_cache_version_key(settings)
    )
    if scoped is not None:
        return scoped

    legacy = db.get_pipeline_cache(db_path, doc_set_sha256, pipeline_version=PIPELINE_VERSION)
    if legacy is None:
        return None

    no_live_keys = (
        not settings.openrouter_configured
        and not settings.gemini_configured
        and not settings.groq_configured
    )
    if no_live_keys:
        return legacy

    target_model = active_pipeline_model(settings)
    trace = legacy.get("provider_trace") or {}
    trace_models = {
        v.get("model")
        for v in trace.values()
        if isinstance(v, dict) and v.get("model")
    }
    if not trace_models or target_model in trace_models:
        return legacy
    return None

STAGE_ORDER = (
    "AGENT_1_EXTRACT",
    "AGENT_2_LINEAGE",
    "AGENT_3_AUDIT",
    "AGENT_4_CURE",
    "AGENT_5_SCORE",
)


def _initial_stage_progress() -> List[Dict[str, Any]]:
    return [
        {
            "stage": stage,
            "status": "PENDING",
            "elapsed_ms": None,
            "provider_slot": None,
            "detail": None,
        }
        for stage in STAGE_ORDER
    ]


def _set_stage_state(
    progress: List[Dict[str, Any]],
    stage: str,
    *,
    status: str,
    elapsed_ms: Optional[int] = None,
    provider_slot: Optional[str] = None,
    detail: Optional[str] = None,
) -> None:
    for item in progress:
        if item["stage"] == stage:
            item["status"] = status
            if elapsed_ms is not None:
                item["elapsed_ms"] = elapsed_ms
            if provider_slot is not None:
                item["provider_slot"] = provider_slot
            if detail is not None:
                item["detail"] = detail
            break


class PipelineOrchestrator:
    """Coordinates Agents 1-5 with real SQLite stage tracking and document-set caching."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        router: Optional[LLMRouter] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.router = router or LLMRouter(settings=self.settings)
        self.extractor = SiloDocumentExtractor(self.router, self.settings)
        self.lineage_builder = TitleLineageBuilder(self.router, self.settings)
        self.auditor = CrossRegisterDiscrepancyAuditor(self.router, self.settings)
        self.cure_planner = CurePlannerAndDrafter(self.router, self.settings)
        self.readiness_scorer = DeterministicReadinessScorer()

    def _resolve_doc_path(self, case_row: Dict[str, Any], doc_row: Dict[str, Any]) -> Path:
        raw_fp = doc_row.get("file_path")
        if raw_fp:
            p = Path(raw_fp)
            if p.is_absolute() and p.is_file():
                return p
            candidate = (PROJECT_ROOT / p).resolve()
            if candidate.is_file():
                return candidate
        bundle_id = case_row.get("bundle_id")
        if bundle_id:
            candidate = self.settings.resolved_bundles_dir / bundle_id / doc_row["filename"]
            if candidate.is_file():
                return candidate
        raise FileNotFoundError(
            f"Document artifact '{doc_row['neutral_alias']}' could not be located on disk."
        )

    def _restore_from_pipeline_cache(
        self,
        *,
        case_id: str,
        case_row: Dict[str, Any],
        doc_rows: List[Dict[str, Any]],
        cached: Dict[str, Any],
        progress: List[Dict[str, Any]],
        run_mode: str,
    ) -> Dict[str, Any]:
        db_path = self.settings.resolved_database_path
        bundle_id = case_row.get("bundle_id")
        t_start = time.perf_counter()

        ext_by_sha = {item["sha256"]: item for item in cached["extractions"]}
        alias_map: Dict[str, str] = {}
        detected_langs: List[str] = list(cached.get("language_detected") or [])
        t_s1 = time.perf_counter()
        for idx, doc_row in enumerate(doc_rows, start=1):
            entry = ext_by_sha.get(doc_row["sha256"], {})
            ext_dict = entry.get("extraction")
            summary_dict = entry.get("family_summary")
            doc_type = entry.get("document_type") or doc_row.get("document_type")
            silo = entry.get("silo") or doc_row.get("silo")
            if ext_dict:
                old_alias = ext_dict.get("source_file")
                if old_alias:
                    alias_map[str(old_alias)] = doc_row["neutral_alias"]
                ext_dict = dict(ext_dict)
                ext_dict["source_file"] = doc_row["neutral_alias"]
            masked_label = neutral_display_label(bundle_id, idx, doc_type)
            db.upsert_case_document(
                db_path,
                case_id=case_id,
                filename=doc_row["filename"],
                neutral_alias=doc_row["neutral_alias"],
                display_label=masked_label,
                silo=silo,
                file_path=doc_row.get("file_path"),
                sha256=doc_row["sha256"],
                document_type=doc_type,
                extraction=ext_dict,
                family_summary=summary_dict,
                cache_hit=True,
            )
        extract_ms = max(1, int((time.perf_counter() - t_s1) * 1000))

        t_s2 = time.perf_counter()
        fresh_heirs: List[Dict[str, Any]] = []
        for idx, h in enumerate(cached.get("co_heirs") or [], start=1):
            cloned = dict(h)
            cloned["heir_id"] = f"HEIR-{case_id[-6:]}-{idx:02d}"
            cloned["case_id"] = case_id
            fresh_heirs.append(cloned)
        synced_heirs = db.replace_co_heirs_preserving_discussions(
            db_path, case_id, fresh_heirs
        )
        co_heirs = [LegalHeirRecord.model_validate(r) for r in synced_heirs]
        lineage_ms = max(1, int((time.perf_counter() - t_s2) * 1000))

        t_s3 = time.perf_counter()
        audit_dict = dict(cached["audit_payload"])
        new_audit_id = f"AUD-{uuid4().hex[:10].upper()}"
        audit_dict["audit_id"] = new_audit_id
        audit_dict["case_id"] = case_id
        audit_dict["pipeline_mode"] = "CACHED_DOCSET"
        audit_dict["created_at"] = db.utc_now_iso()
        if audit_dict.get("lineage_graph"):
            lg = dict(audit_dict["lineage_graph"])
            lg["case_id"] = case_id
            lg["legal_heirs"] = [h.model_dump(mode="json") for h in co_heirs]
            if alias_map:
                if lg.get("nodes"):
                    remapped_nodes = []
                    for n in lg["nodes"]:
                        nc = dict(n)
                        if nc.get("source_alias") in alias_map:
                            nc["source_alias"] = alias_map[nc["source_alias"]]
                        remapped_nodes.append(nc)
                    lg["nodes"] = remapped_nodes
                if lg.get("edges"):
                    remapped_edges = []
                    for e in lg["edges"]:
                        ec = dict(e)
                        if ec.get("source_alias") in alias_map:
                            ec["source_alias"] = alias_map[ec["source_alias"]]
                        remapped_edges.append(ec)
                    lg["edges"] = remapped_edges
            audit_dict["lineage_graph"] = lg
        if alias_map and audit_dict.get("discrepancies"):
            remapped_discs = []
            for d in audit_dict["discrepancies"]:
                dc = dict(d)
                if dc.get("conflicting_sources"):
                    dc["conflicting_sources"] = [
                        alias_map.get(s, s) for s in dc["conflicting_sources"]
                    ]
                remapped_discs.append(dc)
            audit_dict["discrepancies"] = remapped_discs
        matrix_dict = cached.get("register_matrix")
        if matrix_dict:
            matrix_dict = dict(matrix_dict)
            matrix_dict["case_id"] = case_id
            if alias_map and matrix_dict.get("rows"):
                remapped_rows = []
                for r in matrix_dict["rows"]:
                    rc = dict(r)
                    if rc.get("source_alias") in alias_map:
                        rc["source_alias"] = alias_map[rc["source_alias"]]
                    remapped_rows.append(rc)
                matrix_dict["rows"] = remapped_rows
            audit_dict["register_matrix"] = matrix_dict
        audit_ms = max(1, int((time.perf_counter() - t_s3) * 1000))

        t_s4 = time.perf_counter()
        db.clear_case_artifacts(db_path, case_id)
        for art in cached.get("artifacts") or []:
            art_type = art["artifact_type"]
            db.save_case_artifact(
                db_path,
                case_id=case_id,
                artifact_type=art_type,
                title=art["title"],
                content_markdown=art["content_markdown"],
                language=art.get("language", "en"),
                artifact_id=f"ART-{case_id[-6:]}-{art_type[:8].upper()}-{uuid4().hex[:4]}",
            )
        cure_ms = max(1, int((time.perf_counter() - t_s4) * 1000))

        trace = dict(cached.get("provider_trace") or {})
        provider_slot = next(
            (v.get("key_slot") for v in trace.values() if isinstance(v, dict) and v.get("key_slot")),
            "pipeline_cache",
        )
        _set_stage_state(
            progress,
            "AGENT_1_EXTRACT",
            status="CACHED",
            elapsed_ms=extract_ms,
            provider_slot=provider_slot,
            detail=f"Restored {len(doc_rows)} extractions from doc-set cache",
        )
        _set_stage_state(
            progress,
            "AGENT_2_LINEAGE",
            status="CACHED",
            elapsed_ms=lineage_ms,
            provider_slot=provider_slot,
            detail=f"Restored {len(co_heirs)} co-heir record(s)",
        )
        _set_stage_state(
            progress,
            "AGENT_3_AUDIT",
            status="CACHED",
            elapsed_ms=audit_ms,
            provider_slot=provider_slot,
            detail=f"Restored {audit_dict.get('discrepancy_count', 0)} discrepancy findings",
        )
        _set_stage_state(
            progress,
            "AGENT_4_CURE",
            status="CACHED",
            elapsed_ms=cure_ms,
            provider_slot=provider_slot,
            detail=f"Restored {len(cached.get('artifacts') or [])} drafted artifacts",
        )
        _set_stage_state(progress, "AGENT_5_SCORE", status="RUNNING")
        db.update_case_stage(
            db_path,
            case_id,
            current_stage="AGENT_5_SCORE",
            stage_progress=progress,
            run_mode=run_mode,
        )

        t_s5 = time.perf_counter()
        # Persist audit before recompute_readiness reads it
        timings_ms = {
            "extract_ms": extract_ms,
            "lineage_ms": lineage_ms,
            "audit_ms": audit_ms,
            "cure_ms": cure_ms,
            "score_ms": 0,
            "total_ms": 0,
        }
        audit_dict["timings_ms"] = timings_ms
        db.save_audit_result(
            db_path,
            case_id=case_id,
            pipeline_mode="CACHED_DOCSET",
            discrepancy_count=audit_dict.get("discrepancy_count", 0),
            audit_payload=audit_dict,
            register_matrix=matrix_dict,
            provider_trace=trace,
            audit_id=new_audit_id,
        )

        readiness = self.recompute_readiness(case_id)
        score_ms = max(1, int((time.perf_counter() - t_s5) * 1000))
        total_ms = max(1, int((time.perf_counter() - t_start) * 1000))
        timings_ms["score_ms"] = score_ms
        timings_ms["total_ms"] = total_ms
        audit_dict["timings_ms"] = timings_ms

        _set_stage_state(
            progress,
            "AGENT_5_SCORE",
            status="DONE",
            elapsed_ms=score_ms,
            provider_slot="deterministic:python",
            detail=f"Score {readiness.title_readiness_score}/100 ({readiness.overall_status.value})",
        )
        with db.get_connection(db_path) as conn:
            conn.execute(
                "UPDATE cases SET language_detected_json = ? WHERE case_id = ?",
                (db._json_dumps(detected_langs or ["ta", "en"]), case_id),
            )
            conn.execute(
                "UPDATE audit_results SET audit_payload_json = ? WHERE audit_id = ?",
                (db._json_dumps(audit_dict), new_audit_id),
            )
        db.update_case_stage(
            db_path,
            case_id,
            current_stage="DONE",
            stage_progress=progress,
            run_mode=run_mode,
        )
        return {
            "audit": AuditResultPayload.model_validate(audit_dict),
            "readiness": readiness,
            "provider_trace": trace,
            "timings_ms": timings_ms,
        }

    async def run_case(
        self,
        case_id: str,
        *,
        use_cache: bool = True,
        force_reextract: bool = False,
    ) -> Dict[str, Any]:
        """Run Agents 1-5 end-to-end on a case with real stage tracking and doc-set caching."""
        db_path = self.settings.resolved_database_path
        case_row = db.get_case(db_path, case_id)
        if case_row is None:
            raise ValueError(f"Case '{case_id}' not found.")

        doc_rows = db.list_case_documents(db_path, case_id)
        if not doc_rows:
            raise ValueError(f"Case '{case_id}' has no documents attached.")

        bundle_id = case_row.get("bundle_id")
        doc_set_sha256 = db.compute_doc_set_sha256([d["sha256"] for d in doc_rows])
        cached_pipeline = (
            lookup_pipeline_cache(db_path, doc_set_sha256, self.settings)
            if (use_cache and not force_reextract)
            else None
        )
        run_mode = (
            "CACHED"
            if cached_pipeline is not None
            else ("UPLOAD" if not bundle_id else "LIVE")
        )
        progress = _initial_stage_progress()
        db.update_case_stage(
            db_path,
            case_id,
            current_stage="AGENT_1_EXTRACT",
            stage_progress=progress,
            run_mode=run_mode,
            error_message=None,
        )

        if cached_pipeline is not None:
            return self._restore_from_pipeline_cache(
                case_id=case_id,
                case_row=case_row,
                doc_rows=doc_rows,
                cached=cached_pipeline,
                progress=progress,
                run_mode=run_mode,
            )

        t_total_start = time.perf_counter()
        try:
            # ------------------------------------------------------------------
            # Agent 1: Bounded parallel extraction + EN/TA family summary
            # ------------------------------------------------------------------
            _set_stage_state(progress, "AGENT_1_EXTRACT", status="RUNNING")
            db.update_case_stage(
                db_path,
                case_id,
                current_stage="AGENT_1_EXTRACT",
                stage_progress=progress,
                run_mode=run_mode,
            )

            t_s1 = time.perf_counter()
            max_workers = (
                3
                if self.settings.openrouter_configured
                else min(3, max(1, len(self.settings.gemini_keys_list)))
            )
            active_extract_model = (
                self.settings.OPENROUTER_MODEL
                if self.settings.openrouter_configured
                else self.settings.GEMINI_FLASH_MODEL
            )
            # Decoupled extraction_cache: reuse Agent 1 per-file extraction whenever exact
            # (sha256, extractor_version, model_name) match unless force_reextract=True.
            use_extraction_cache = not force_reextract

            def _extract_one_doc(
                item: Tuple[int, Dict[str, Any]],
            ) -> Tuple[int, Dict[str, Any], GeminiLandDocumentExtraction, FamilyDocumentSummary, bool]:
                idx, doc_row = item
                doc_path = self._resolve_doc_path(case_row, doc_row)
                neutral_alias = doc_row["neutral_alias"]
                hint_type: Optional[DocumentType] = None
                raw_hint = doc_row.get("document_type")
                if raw_hint:
                    try:
                        hint_type = DocumentType(raw_hint)
                    except ValueError:
                        hint_type = None

                cached_before = (
                    db.get_cached_extraction_by_sha256(
                        db_path,
                        doc_row["sha256"],
                        extractor_version=EXTRACTOR_VERSION,
                        model_name=active_extract_model,
                    )
                    if use_extraction_cache
                    else None
                )
                was_cache_hit = bool(
                    cached_before
                    and cached_before.get("extraction")
                    and cached_before.get("family_summary")
                )
                raw_bytes: Optional[bytes] = None
                if not was_cache_hit:
                    doc_with_bundle = dict(doc_row)
                    if case_row.get("bundle_id") and not doc_with_bundle.get("bundle_id"):
                        doc_with_bundle["bundle_id"] = case_row.get("bundle_id")
                    raw_bytes = read_case_document_bytes(
                        doc_with_bundle, settings=self.settings
                    )
                extraction, summary = self.extractor.extract_and_summarize_sync(
                    file_path=doc_path,
                    neutral_alias=neutral_alias,
                    hint_document_type=hint_type,
                    force_reextract=force_reextract,
                    use_cache=use_extraction_cache,
                    file_sha256=doc_row["sha256"],
                    file_bytes=raw_bytes,
                )
                return idx, doc_row, extraction, summary, was_cache_hit

            def _run_agent1_pool() -> List[
                Tuple[int, Dict[str, Any], GeminiLandDocumentExtraction, FamilyDocumentSummary, bool]
            ]:
                indexed = list(enumerate(doc_rows, start=1))
                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    return list(pool.map(_extract_one_doc, indexed))

            extracted_items = await asyncio.to_thread(_run_agent1_pool)
            extracted_items.sort(key=lambda x: x[0])

            extractions: List[GeminiLandDocumentExtraction] = []
            cached_doc_records: List[Dict[str, Any]] = []
            display_labels: Dict[str, str] = {}
            detected_langs: List[str] = []
            cache_hits = 0

            for idx, doc_row, extraction, family_summary, was_cache_hit in extracted_items:
                if was_cache_hit:
                    cache_hits += 1
                neutral_alias = doc_row["neutral_alias"]
                silo = map_document_type_to_silo(extraction.document_type)
                masked_label = neutral_display_label(
                    bundle_id, idx, extraction.document_type.value
                )
                display_labels[neutral_alias] = masked_label
                ext_json = extraction.model_dump(mode="json")
                sum_json = family_summary.model_dump(mode="json")

                db.upsert_case_document(
                    db_path,
                    case_id=case_id,
                    filename=doc_row["filename"],
                    neutral_alias=neutral_alias,
                    display_label=masked_label,
                    silo=silo.value,
                    file_path=doc_row.get("file_path"),
                    sha256=doc_row["sha256"],
                    document_type=extraction.document_type.value,
                    extraction=ext_json,
                    family_summary=sum_json,
                    cache_hit=was_cache_hit,
                )
                cached_doc_records.append(
                    {
                        "sha256": doc_row["sha256"],
                        "silo": silo.value,
                        "document_type": extraction.document_type.value,
                        "extraction": ext_json,
                        "family_summary": sum_json,
                    }
                )
                extractions.append(extraction)
                for lang in extraction.language_detected:
                    if lang not in detected_langs:
                        detected_langs.append(lang)

            extract_ms = max(1, int((time.perf_counter() - t_s1) * 1000))
            _set_stage_state(
                progress,
                "AGENT_1_EXTRACT",
                status="CACHED" if cache_hits == len(doc_rows) else "DONE",
                elapsed_ms=extract_ms,
                provider_slot=self.router.last_key_slot or "extraction_cache",
                detail=f"{len(extractions)} docs ({cache_hits} cached, {len(extractions) - cache_hits} live)",
            )

            # ------------------------------------------------------------------
            # Agent 2: Title Lineage & Co-Heir Graph
            # ------------------------------------------------------------------
            _set_stage_state(progress, "AGENT_2_LINEAGE", status="RUNNING")
            db.update_case_stage(
                db_path,
                case_id,
                current_stage="AGENT_2_LINEAGE",
                stage_progress=progress,
                run_mode=run_mode,
            )
            t_s2 = time.perf_counter()
            lineage_graph, spelling_clusters = await self.lineage_builder.build_lineage(
                case_id=case_id,
                extractions=extractions,
            )
            synced_heirs = db.replace_co_heirs_preserving_discussions(
                db_path,
                case_id,
                [h.model_dump(mode="json") for h in lineage_graph.legal_heirs],
            )
            co_heirs = [LegalHeirRecord.model_validate(r) for r in synced_heirs]
            lineage_graph.legal_heirs = co_heirs
            lineage_ms = max(1, int((time.perf_counter() - t_s2) * 1000))
            _set_stage_state(
                progress,
                "AGENT_2_LINEAGE",
                status="DONE",
                elapsed_ms=lineage_ms,
                provider_slot=self.router.last_key_slot,
                detail=f"{len(lineage_graph.nodes)} nodes, {len(co_heirs)} co-heirs",
            )

            # ------------------------------------------------------------------
            # Agent 3: Deterministic Pre-Checks + LLM Cross-Register Audit
            # ------------------------------------------------------------------
            _set_stage_state(progress, "AGENT_3_AUDIT", status="RUNNING")
            db.update_case_stage(
                db_path,
                case_id,
                current_stage="AGENT_3_AUDIT",
                stage_progress=progress,
                run_mode=run_mode,
            )
            t_s3 = time.perf_counter()
            silo_completeness, register_matrix, discrepancies = await self.auditor.audit(
                case_id=case_id,
                extractions=extractions,
                lineage_graph=lineage_graph,
                spelling_clusters=spelling_clusters,
                display_labels=display_labels,
            )
            audit_ms = max(1, int((time.perf_counter() - t_s3) * 1000))
            _set_stage_state(
                progress,
                "AGENT_3_AUDIT",
                status="DONE",
                elapsed_ms=audit_ms,
                provider_slot=self.router.last_key_slot,
                detail=f"{len(discrepancies)} discrepancies audited",
            )

            # ------------------------------------------------------------------
            # Agent 4: Cure Roadmap, EN/TA Co-Heir Briefs & Statutory Drafts
            # ------------------------------------------------------------------
            _set_stage_state(progress, "AGENT_4_CURE", status="RUNNING")
            db.update_case_stage(
                db_path,
                case_id,
                current_stage="AGENT_4_CURE",
                stage_progress=progress,
                run_mode=run_mode,
            )
            t_s4 = time.perf_counter()
            cure_events = [
                CureEventRecord.model_validate(r)
                for r in db.list_cure_events(db_path, case_id)
            ]
            draft_audit = AuditResultPayload(
                audit_id=f"AUD-{uuid4().hex[:10].upper()}",
                case_id=case_id,
                pipeline_mode="LIVE_5_AGENT",
                discrepancy_count=len(discrepancies),
                language_detected=detected_langs or ["ta", "en"],
                silo_completeness=silo_completeness,
                register_matrix=register_matrix,
                lineage_graph=lineage_graph,
                discrepancies=discrepancies,
                cure_actions=[],
                provider_trace=dict(self.router.stage_trace),
                timings_ms={},
                created_at=db.utc_now_iso(),
            )
            cures, brief_en, brief_ta, artifacts = await self.cure_planner.plan_and_draft(
                case_id=case_id,
                audit_payload=draft_audit,
                co_heirs=co_heirs,
                cure_events=cure_events,
                jurisdiction=case_row.get("jurisdiction"),
            )
            draft_audit.cure_actions = cures
            draft_audit.provider_trace = dict(self.router.stage_trace)

            for heir in co_heirs:
                if not heir.discussion_summary_en or not heir.discussion_summary_ta:
                    updated = db.update_co_heir_record(
                        db_path,
                        case_id=case_id,
                        heir_id=heir.heir_id,
                        updates={
                            "discussion_summary_en": heir.discussion_summary_en or brief_en,
                            "discussion_summary_ta": heir.discussion_summary_ta or brief_ta,
                        },
                    )
                    if updated:
                        heir.discussion_summary_en = updated["discussion_summary_en"]
                        heir.discussion_summary_ta = updated["discussion_summary_ta"]

            db.clear_case_artifacts(db_path, case_id)
            for art in artifacts:
                db.save_case_artifact(
                    db_path,
                    case_id=case_id,
                    artifact_type=art.artifact_type,
                    title=art.title,
                    content_markdown=art.content_markdown,
                    language=art.language,
                    artifact_id=art.artifact_id,
                )
            cure_ms = max(1, int((time.perf_counter() - t_s4) * 1000))
            _set_stage_state(
                progress,
                "AGENT_4_CURE",
                status="DONE",
                elapsed_ms=cure_ms,
                provider_slot=self.router.last_key_slot,
                detail=f"{len(cures)} cure actions, {len(artifacts)} drafts",
            )

            # ------------------------------------------------------------------
            # Agent 5: Deterministic 3-Pillar Title Readiness Scorer
            # ------------------------------------------------------------------
            _set_stage_state(progress, "AGENT_5_SCORE", status="RUNNING")
            db.update_case_stage(
                db_path,
                case_id,
                current_stage="AGENT_5_SCORE",
                stage_progress=progress,
                run_mode=run_mode,
            )

            t_s5 = time.perf_counter()
            timings_ms = {
                "extract_ms": extract_ms,
                "lineage_ms": lineage_ms,
                "audit_ms": audit_ms,
                "cure_ms": cure_ms,
                "score_ms": 0,
                "total_ms": 0,
            }
            draft_audit.timings_ms = timings_ms
            db.save_audit_result(
                db_path,
                case_id=case_id,
                pipeline_mode="LIVE_5_AGENT",
                discrepancy_count=len(discrepancies),
                audit_payload=draft_audit.model_dump(mode="json"),
                register_matrix=register_matrix.model_dump(mode="json"),
                provider_trace=dict(self.router.stage_trace),
                audit_id=draft_audit.audit_id,
            )

            readiness = self.recompute_readiness(case_id)
            score_ms = max(1, int((time.perf_counter() - t_s5) * 1000))
            total_ms = max(1, int((time.perf_counter() - t_total_start) * 1000))
            timings_ms["score_ms"] = score_ms
            timings_ms["total_ms"] = total_ms
            draft_audit.timings_ms = timings_ms

            _set_stage_state(
                progress,
                "AGENT_5_SCORE",
                status="DONE",
                elapsed_ms=score_ms,
                provider_slot="deterministic:python",
                detail=f"Score {readiness.title_readiness_score}/100 ({readiness.overall_status.value})",
            )

            with db.get_connection(db_path) as conn:
                conn.execute(
                    "UPDATE cases SET language_detected_json = ? WHERE case_id = ?",
                    (db._json_dumps(detected_langs or ["ta", "en"]), case_id),
                )
                conn.execute(
                    "UPDATE audit_results SET audit_payload_json = ? WHERE audit_id = ?",
                    (db._json_dumps(draft_audit.model_dump(mode="json")), draft_audit.audit_id),
                )
            db.update_case_stage(
                db_path,
                case_id,
                current_stage="DONE",
                stage_progress=progress,
                run_mode=run_mode,
            )

            # Save genuine pipeline run into content-addressed pipeline_cache
            db.upsert_pipeline_cache(
                db_path,
                doc_set_sha256=doc_set_sha256,
                pipeline_version=pipeline_cache_version_key(self.settings),
                extractions=cached_doc_records,
                audit_payload=draft_audit.model_dump(mode="json"),
                register_matrix=register_matrix.model_dump(mode="json"),
                co_heirs=[h.model_dump(mode="json") for h in co_heirs],
                artifacts=[a.model_dump(mode="json") for a in artifacts],
                language_detected=detected_langs or ["ta", "en"],
                provider_trace=dict(self.router.stage_trace),
            )

            return {
                "audit": draft_audit,
                "readiness": readiness,
                "provider_trace": dict(self.router.stage_trace),
                "timings_ms": timings_ms,
            }
        except Exception as exc:
            for item in progress:
                if item["status"] == "RUNNING":
                    item["status"] = "FAILED"
                    item["detail"] = str(exc)[:240]
            db.update_case_stage(
                db_path,
                case_id,
                current_stage="FAILED",
                stage_progress=progress,
                run_mode=run_mode,
                error_message=str(exc)[:400],
            )
            raise

    def recompute_readiness(self, case_id: str) -> TitleReadinessAssessment:
        """Pure-Python Agent 5 recalculation triggered after pipeline run, cures, or co-heir updates."""
        db_path = self.settings.resolved_database_path
        case_row = db.get_case(db_path, case_id)
        if case_row is None:
            raise ValueError(f"Case '{case_id}' not found.")

        audit_row = db.get_latest_audit_result(db_path, case_id)
        if audit_row is None:
            raise ValueError(f"No audit result found for case '{case_id}'.")

        audit_payload = AuditResultPayload.model_validate(audit_row["audit_payload"])
        co_heirs = [
            LegalHeirRecord.model_validate(r)
            for r in db.list_co_heirs(db_path, case_id)
        ]
        cure_events = [
            CureEventRecord.model_validate(r)
            for r in db.list_cure_events(db_path, case_id)
        ]
        fin_ctx = (
            CaseFinancialContext.model_validate(case_row["financial_context"])
            if case_row.get("financial_context")
            else None
        )
        prop = (
            CanonicalProperty.model_validate(case_row["canonical_property"])
            if case_row.get("canonical_property")
            else None
        )

        readiness = self.readiness_scorer.score_sync(
            case_id=case_id,
            financial_context=fin_ctx,
            canonical_property=prop,
            audit_payload=audit_payload,
            co_heirs=co_heirs,
            cure_events=cure_events,
        )

        db.save_readiness_assessment(
            db_path,
            case_id=case_id,
            title_readiness_score=readiness.title_readiness_score,
            overall_status=readiness.overall_status.value,
            collateral_status=readiness.collateral_status.value,
            assessment=readiness.model_dump(mode="json"),
        )

        status_map = {
            ReadinessOverallStatus.READY: CaseStatus.READY.value,
            ReadinessOverallStatus.ACTION_NEEDED: CaseStatus.CURE_IN_PROGRESS.value,
            ReadinessOverallStatus.BLOCKED_HOLD: CaseStatus.HOLD.value,
            ReadinessOverallStatus.AUTHORITY_ESCALATION_REQUIRED: CaseStatus.ESCALATED.value,
        }
        db.update_case_status(db_path, case_id, status_map[readiness.overall_status])
        return readiness
