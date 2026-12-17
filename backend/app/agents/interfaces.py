"""Typed abstract contracts for Landtitle AI Agents 1-5.

Phase 1 defines the interfaces and data contracts only. Live Gemini multimodal
extraction and multi-agent orchestration will be implemented in Phase 2.
"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Optional

from ..schemas import (
    AuditResultPayload,
    CanonicalProperty,
    CureEventRecord,
    DiscrepancyItem,
    DocumentType,
    GeminiLandDocumentExtraction,
    LegalHeir,
    LoanApplicationContext,
    NormalizedSiloBundle,
    TitleLineageGraph,
)


class Phase2NotImplementedError(NotImplementedError):
    """Raised when a Phase 1 stub agent is invoked before Phase 2 wiring."""


class DocumentExtractionAgent(ABC):
    """Agent 1: Multimodal Tamil/English land document extraction via Gemini."""

    @abstractmethod
    async def extract(
        self,
        file_path: Path,
        source_file: str,
        hint_document_type: Optional[DocumentType] = None,
    ) -> GeminiLandDocumentExtraction:
        """Parse a PDF or image artifact into GeminiLandDocumentExtraction."""
        raise NotImplementedError


class SiloNormalizationAgent(ABC):
    """Agent 2: Institutional silo normalization and Tamil/English entity resolution."""

    @abstractmethod
    async def normalize(
        self,
        case_id: str,
        extractions: List[GeminiLandDocumentExtraction],
    ) -> NormalizedSiloBundle:
        """Group extractions by institutional silo and cluster name/survey variants."""
        raise NotImplementedError


class TitleLineageAgent(ABC):
    """Agent 3: Chronological chain-of-title and legal-heir consent graph builder."""

    @abstractmethod
    async def build_lineage(
        self,
        case_id: str,
        silo_bundle: NormalizedSiloBundle,
        legal_heirs: Optional[List[LegalHeir]] = None,
    ) -> TitleLineageGraph:
        """Construct title lineage nodes/edges and identify missing chain links."""
        raise NotImplementedError


class DiscrepancyAuditorAgent(ABC):
    """Agent 4: Cross-silo discrepancy & Madras High Court pattern auditor."""

    @abstractmethod
    async def audit(
        self,
        case_id: str,
        silo_bundle: NormalizedSiloBundle,
        lineage_graph: TitleLineageGraph,
        reference_patterns: Optional[List[str]] = None,
    ) -> List[DiscrepancyItem]:
        """Detect discrepancies across the 7 canonical land-record categories."""
        raise NotImplementedError


class TemenosBridgeSynthesizerAgent(ABC):
    """Agent 5: Bankability scorer, cure planner, and Temenos Bridge synthesizer."""

    @abstractmethod
    async def synthesize(
        self,
        case_id: str,
        loan_context: Optional[LoanApplicationContext],
        canonical_property: Optional[CanonicalProperty],
        silo_bundle: NormalizedSiloBundle,
        lineage_graph: TitleLineageGraph,
        discrepancies: List[DiscrepancyItem],
        cure_events: Optional[List[CureEventRecord]] = None,
    ) -> AuditResultPayload:
        """Produce full audit result and camelCase Temenos Collateral Bridge JSON."""
        raise NotImplementedError


class StubDocumentExtractionAgent(DocumentExtractionAgent):
    """Phase 1 placeholder for Agent 1 (no mocked LLM outputs)."""

    async def extract(
        self,
        file_path: Path,
        source_file: str,
        hint_document_type: Optional[DocumentType] = None,
    ) -> GeminiLandDocumentExtraction:
        raise Phase2NotImplementedError(
            "Agent 1 (DocumentExtractionAgent) will be wired to google-genai in Phase 2."
        )


class StubSiloNormalizationAgent(SiloNormalizationAgent):
    """Phase 1 placeholder for Agent 2."""

    async def normalize(
        self,
        case_id: str,
        extractions: List[GeminiLandDocumentExtraction],
    ) -> NormalizedSiloBundle:
        raise Phase2NotImplementedError(
            "Agent 2 (SiloNormalizationAgent) will be implemented in Phase 2."
        )


class StubTitleLineageAgent(TitleLineageAgent):
    """Phase 1 placeholder for Agent 3."""

    async def build_lineage(
        self,
        case_id: str,
        silo_bundle: NormalizedSiloBundle,
        legal_heirs: Optional[List[LegalHeir]] = None,
    ) -> TitleLineageGraph:
        raise Phase2NotImplementedError(
            "Agent 3 (TitleLineageAgent) will be implemented in Phase 2."
        )


class StubDiscrepancyAuditorAgent(DiscrepancyAuditorAgent):
    """Phase 1 placeholder for Agent 4."""

    async def audit(
        self,
        case_id: str,
        silo_bundle: NormalizedSiloBundle,
        lineage_graph: TitleLineageGraph,
        reference_patterns: Optional[List[str]] = None,
    ) -> List[DiscrepancyItem]:
        raise Phase2NotImplementedError(
            "Agent 4 (DiscrepancyAuditorAgent) will be implemented in Phase 2."
        )


class StubTemenosBridgeSynthesizerAgent(TemenosBridgeSynthesizerAgent):
    """Phase 1 placeholder for Agent 5."""

    async def synthesize(
        self,
        case_id: str,
        loan_context: Optional[LoanApplicationContext],
        canonical_property: Optional[CanonicalProperty],
        silo_bundle: NormalizedSiloBundle,
        lineage_graph: TitleLineageGraph,
        discrepancies: List[DiscrepancyItem],
        cure_events: Optional[List[CureEventRecord]] = None,
    ) -> AuditResultPayload:
        raise Phase2NotImplementedError(
            "Agent 5 (TemenosBridgeSynthesizerAgent) will be implemented in Phase 2."
        )
