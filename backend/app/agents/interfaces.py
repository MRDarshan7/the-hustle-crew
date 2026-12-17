"""Typed Protocol contracts and Phase 1.5 stubs for Landtitle AI Agents 1-5.

Phase 2 will wire live `google-genai` multimodal extraction and reasoning
behind these five Protocols.
"""

from pathlib import Path
from typing import List, Optional, Protocol, Tuple, runtime_checkable

from ..schemas import (
    AuditResultPayload,
    CanonicalProperty,
    CaseArtifactRecord,
    CaseFinancialContext,
    CureEventRecord,
    DiscrepancyItem,
    DocumentType,
    FamilyDocumentSummary,
    GeminiLandDocumentExtraction,
    LegalHeirRecord,
    RegisterComparisonMatrix,
    SiloCompleteness,
    TitleLineageGraph,
    TitleReadinessAssessment,
)


class Phase2NotImplementedError(NotImplementedError):
    """Raised when a Phase 1.5 stub agent is invoked before Phase 2 wiring."""


@runtime_checkable
class DocumentExtractionAgent(Protocol):
    """Agent 1: Multimodal EN/TA land document extraction + plain-language family reader."""

    async def extract_and_summarize(
        self,
        file_path: Path,
        neutral_alias: str,
        hint_document_type: Optional[DocumentType] = None,
    ) -> Tuple[GeminiLandDocumentExtraction, FamilyDocumentSummary]:
        ...


@runtime_checkable
class TitleLineageAgent(Protocol):
    """Agent 2: 4-holder silo unification, comparison matrix & hand-to-hand lineage graph."""

    async def build_lineage_and_matrix(
        self,
        case_id: str,
        extractions: List[GeminiLandDocumentExtraction],
        legal_heirs: Optional[List[LegalHeirRecord]] = None,
    ) -> Tuple[List[SiloCompleteness], RegisterComparisonMatrix, TitleLineageGraph]:
        ...


@runtime_checkable
class DiscrepancyAuditorAgent(Protocol):
    """Agent 3: 12-category discrepancy audit & Revenue/Court resolution track classifier."""

    async def audit_discrepancies(
        self,
        case_id: str,
        matrix: RegisterComparisonMatrix,
        lineage_graph: TitleLineageGraph,
        reference_patterns: Optional[List[str]] = None,
    ) -> List[DiscrepancyItem]:
        ...


@runtime_checkable
class TitleCureAndConsensusAgent(Protocol):
    """Agent 4: Cure planner, co-heir discussion briefs, and Tahsildar/Civil Court dossiers."""

    async def plan_cures_and_draft_artifacts(
        self,
        case_id: str,
        audit_payload: AuditResultPayload,
        co_heirs: List[LegalHeirRecord],
        cure_events: Optional[List[CureEventRecord]] = None,
    ) -> List[CaseArtifactRecord]:
        ...


@runtime_checkable
class ReadinessScorerAgent(Protocol):
    """Agent 5: 3-pillar Title Readiness scorer (Fair Sale, Inheritance, Bank Pledge)."""

    async def score_readiness(
        self,
        case_id: str,
        financial_context: Optional[CaseFinancialContext],
        canonical_property: Optional[CanonicalProperty],
        audit_payload: AuditResultPayload,
        co_heirs: List[LegalHeirRecord],
        cure_events: Optional[List[CureEventRecord]] = None,
    ) -> TitleReadinessAssessment:
        ...


class StubDocumentExtractionAgent:
    """Phase 1.5 placeholder for Agent 1 (no mocked LLM outputs)."""

    async def extract_and_summarize(
        self,
        file_path: Path,
        neutral_alias: str,
        hint_document_type: Optional[DocumentType] = None,
    ) -> Tuple[GeminiLandDocumentExtraction, FamilyDocumentSummary]:
        raise Phase2NotImplementedError(
            "DocumentExtractionAgent will be wired to google-genai in Phase 2."
        )


class StubTitleLineageAgent:
    """Phase 1.5 placeholder for Agent 2."""

    async def build_lineage_and_matrix(
        self,
        case_id: str,
        extractions: List[GeminiLandDocumentExtraction],
        legal_heirs: Optional[List[LegalHeirRecord]] = None,
    ) -> Tuple[List[SiloCompleteness], RegisterComparisonMatrix, TitleLineageGraph]:
        raise Phase2NotImplementedError(
            "TitleLineageAgent will be implemented in Phase 2."
        )


class StubDiscrepancyAuditorAgent:
    """Phase 1.5 placeholder for Agent 3."""

    async def audit_discrepancies(
        self,
        case_id: str,
        matrix: RegisterComparisonMatrix,
        lineage_graph: TitleLineageGraph,
        reference_patterns: Optional[List[str]] = None,
    ) -> List[DiscrepancyItem]:
        raise Phase2NotImplementedError(
            "DiscrepancyAuditorAgent will be implemented in Phase 2."
        )


class StubTitleCureAndConsensusAgent:
    """Phase 1.5 placeholder for Agent 4."""

    async def plan_cures_and_draft_artifacts(
        self,
        case_id: str,
        audit_payload: AuditResultPayload,
        co_heirs: List[LegalHeirRecord],
        cure_events: Optional[List[CureEventRecord]] = None,
    ) -> List[CaseArtifactRecord]:
        raise Phase2NotImplementedError(
            "TitleCureAndConsensusAgent will be implemented in Phase 2."
        )


class StubReadinessScorerAgent:
    """Phase 1.5 placeholder for Agent 5."""

    async def score_readiness(
        self,
        case_id: str,
        financial_context: Optional[CaseFinancialContext],
        canonical_property: Optional[CanonicalProperty],
        audit_payload: AuditResultPayload,
        co_heirs: List[LegalHeirRecord],
        cure_events: Optional[List[CureEventRecord]] = None,
    ) -> TitleReadinessAssessment:
        raise Phase2NotImplementedError(
            "ReadinessScorerAgent will be implemented in Phase 2."
        )
