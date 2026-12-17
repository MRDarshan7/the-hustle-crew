"""5-Agent Pipeline Orchestrator for Landtitle AI."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .. import db
from ..config import PROJECT_ROOT, Settings, get_settings
from ..llm_client import LLMQuotaExhaustedError, LLMRouter
from ..privacy import neutral_display_label
from ..schemas import (
    AuditResultPayload,
    CanonicalProperty,
    CaseDetail,
    CaseDocumentRecord,
    CaseFinancialContext,
    CaseStatus,
    CureEventRecord,
    DocumentType,
    GeminiLandDocumentExtraction,
    LegalHeirRecord,
    ReadinessOverallStatus,
    TitleReadinessAssessment,
)
from .cure_planner import CurePlannerAndDrafter
from .discrepancy_auditor import CrossRegisterDiscrepancyAuditor
from .lineage_graph import TitleLineageBuilder
from .readiness_scorer import DeterministicReadinessScorer
from .silo_extractor import SiloDocumentExtractor, map_document_type_to_silo


class PipelineOrchestrator:
    """Coordinates Agents 1-5 and persists outputs into SQLite."""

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

    async def run_case(
        self,
        case_id: str,
        *,
        use_cache: bool = True,
        force_reextract: bool = False,
    ) -> Dict[str, Any]:
        """Run Agents 1-5 end-to-end on a case (strictly blind to any ground-truth files)."""
        db_path = self.settings.resolved_database_path
        case_row = db.get_case(db_path, case_id)
        if case_row is None:
            raise ValueError(f"Case '{case_id}' not found.")

        doc_rows = db.list_case_documents(db_path, case_id)
        if not doc_rows:
            raise ValueError(f"Case '{case_id}' has no documents attached.")

        bundle_id = case_row.get("bundle_id")

        # Agent 1: Multimodal extraction + bilingual family summary (per document)
        extractions: List[GeminiLandDocumentExtraction] = []
        display_labels: Dict[str, str] = {}
        detected_langs: List[str] = []

        for idx, doc_row in enumerate(doc_rows, start=1):
            doc_path = self._resolve_doc_path(case_row, doc_row)
            neutral_alias = doc_row["neutral_alias"]
            hint_type: Optional[DocumentType] = None
            raw_hint = doc_row.get("document_type")
            if raw_hint:
                try:
                    hint_type = DocumentType(raw_hint)
                except ValueError:
                    hint_type = None

            # Check cache hit flag before calling Agent 1
            cached_before = (
                db.get_cached_extraction_by_sha256(db_path, doc_row["sha256"])
                if (use_cache and not force_reextract)
                else None
            )
            was_cache_hit = bool(
                cached_before
                and cached_before.get("extraction")
                and cached_before.get("family_summary")
            )

            extraction, family_summary = await self.extractor.extract_and_summarize(
                file_path=doc_path,
                neutral_alias=neutral_alias,
                hint_document_type=hint_type,
                force_reextract=force_reextract,
                use_cache=use_cache,
                file_sha256=doc_row["sha256"],
            )
            silo = map_document_type_to_silo(extraction.document_type)
            masked_label = neutral_display_label(
                bundle_id, idx, extraction.document_type.value
            )
            display_labels[neutral_alias] = masked_label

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
                extraction=extraction.model_dump(mode="json"),
                family_summary=family_summary.model_dump(mode="json"),
                cache_hit=was_cache_hit,
            )
            extractions.append(extraction)
            for lang in extraction.language_detected:
                if lang not in detected_langs:
                    detected_langs.append(lang)

        # Agent 2: Title Lineage & Co-Heir Graph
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

        # Agent 3: Deterministic Pre-Checks + LLM Cross-Register Audit
        silo_completeness, register_matrix, discrepancies = await self.auditor.audit(
            case_id=case_id,
            extractions=extractions,
            lineage_graph=lineage_graph,
            spelling_clusters=spelling_clusters,
            display_labels=display_labels,
        )

        # Agent 4: Cure Roadmap, EN/TA Co-Heir Briefs & Statutory Drafts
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

        # Persist bilingual brief onto co-heirs that don't yet have custom discussion notes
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

        # Agent 5: Deterministic 3-Pillar Title Readiness Scorer
        readiness = self.recompute_readiness(case_id)

        # Update case language_detected & status
        with db.get_connection(db_path) as conn:
            conn.execute(
                "UPDATE cases SET language_detected_json = ?, updated_at = ? WHERE case_id = ?",
                (
                    db._json_dumps(detected_langs or ["ta", "en"]),
                    db.utc_now_iso(),
                    case_id,
                ),
            )

        return {
            "audit": draft_audit,
            "readiness": readiness,
            "provider_trace": dict(self.router.stage_trace),
        }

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
