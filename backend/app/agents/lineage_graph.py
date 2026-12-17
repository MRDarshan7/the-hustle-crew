"""Agent 2: Title Lineage & Co-Heir Graph Agent."""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

from pydantic import BaseModel, Field

from ..config import Settings, get_settings
from ..llm_client import LLMRouter
from ..schemas import (
    CoHeirDiscussionStatus,
    GeminiLandDocumentExtraction,
    HeirStatus,
    LegalHeirRecord,
    TitleLineageEdge,
    TitleLineageEdgeType,
    TitleLineageGraph,
    TitleLineageNode,
)

CURRENT_ASSESSMENT_YEAR = 2026


class ExtractedHeirCandidate(BaseModel):
    name: str
    relationship: str
    status: HeirStatus
    consent_obtained: bool = False
    estimated_share_label: Optional[str] = None
    notes: Optional[str] = None


class SpellingCluster(BaseModel):
    canonical_name: str
    variants: List[str] = Field(default_factory=list)


class LineageSynthesisOutput(BaseModel):
    """Structured output returned by Agent 2 LLM reasoning."""

    nodes: List[TitleLineageNode] = Field(default_factory=list)
    edges: List[TitleLineageEdge] = Field(default_factory=list)
    heirs: List[ExtractedHeirCandidate] = Field(default_factory=list)
    patta_mutated: Optional[bool] = None
    owner_death_year: Optional[int] = None
    spelling_clusters: List[SpellingCluster] = Field(default_factory=list)
    missing_links: List[str] = Field(default_factory=list)


_LINEAGE_SYSTEM_INSTRUCTION = """You are a Tamil Nadu land title lineage & legal-heirship analyst.
Given ONLY the neutralized JSON extractions from a land record case (identified by neutral aliases like document_01.pdf):

1. Construct a chronological `nodes` and `edges` graph of all title, revenue, encumbrance, family-split, GPA, and dispute events visible across the documents.
   - Use edge_type strictly from:
     REGISTERED_TRANSFER, INFORMAL_ORAL_TRANSFER, INHERITANCE_PENDING_MUTATION,
     MORTGAGE_ENCUMBRANCE, GPA_AUTHORIZATION, DISPUTED_SPLIT.
   - Cite only `source_alias` (e.g. `document_01.pdf`).
2. Extract ONLY the current beneficial owners / living legal heirs / omitted family branches into `heirs`:
   - NEVER include prior vendors/sellers (who already sold the land), abutting neighbor owners, brokers/mortgagees, or the deceased original ancestor/pattadar in `heirs`!
   - If a sole living purchaser holds a registered Sale Deed and mutated Patta (or sole-owner Patta + EC) with no family partition/heir dispute, return ONLY that 1 person with `status=SOLE_OWNER` and `consent_obtained=true`.
   - Classify each heir's `status` strictly as:
     LIVING_RESIDENT, LIVING_ABSENT_DOMESTIC, LIVING_ABSENT_OVERSEAS, DECEASED, or SOLE_OWNER.
   - If an heir resides in another Indian city (e.g., Bengaluru, Madurai) -> LIVING_ABSENT_DOMESTIC.
   - If an heir resides abroad (e.g., Singapore, Dubai, UAE) -> LIVING_ABSENT_OVERSEAS.
   - If an heir is omitted/non-signatory in a Koorchit, GPA, or legal notice -> consent_obtained=false.
   - Capture predeceased branch representatives (e.g., granddaughter via predeceased son) as separate heir entries.
3. Determine `patta_mutated` (true/false) and `owner_death_year` (4-digit integer year if an ancestor/pattadar died, else null).
4. Group transliteration/spelling variants of the same person across documents into `spelling_clusters` (e.g. 'K. Subramanian' & 'K. Subramaniyan', or 'P. Velayutham' & 'P. Velayudam').
5. List concrete `missing_links` (e.g. missing registered Partition Deed, missing Old-to-Resurvey A-Register correlation, uncancelled mortgage discharge, missing Varisu/Legal Heirship Certificate)."""


def _infer_death_year_fallback(extractions: List[GeminiLandDocumentExtraction]) -> Optional[int]:
    death_pattern = re.compile(
        r"(?:expired|died|death|deceased|demise)[^\d]{0,35}((?:19|20)\d{2})",
        flags=re.IGNORECASE,
    )
    year_first_pattern = re.compile(
        r"\b(\d{2}[-/]\d{2}[-/]((?:19|20)\d{2}))\b"
    )
    for ext in extractions:
        text_blobs = list(ext.extracted_fields.handwritten_margin_notes) + list(
            ext.anomalies_observed
        )
        for p in ext.extracted_fields.parties:
            if p.status_note:
                text_blobs.append(p.status_note)
        joined = " | ".join(text_blobs)
        m = death_pattern.search(joined)
        if m:
            return int(m.group(1))
        if ext.document_type.value == "DEATH_CERTIFICATE":
            for blob in text_blobs:
                ym = year_first_pattern.search(blob)
                if ym:
                    return int(ym.group(2))
    return None


def _canonical_doc_sort_key(ext: GeminiLandDocumentExtraction) -> Tuple[Tuple[int, int, int], str, str]:
    raw_date = (ext.extracted_fields.registration_date or "").strip()
    parsed = (9999, 99, 99)
    m_dmy = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$", raw_date)
    m_ymd = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", raw_date)
    if m_dmy:
        parsed = (int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
    elif m_ymd:
        parsed = (int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3)))
    return (parsed, ext.document_type.value, ext.source_file)


def sort_extractions_canonically(
    extractions: List[GeminiLandDocumentExtraction],
) -> List[GeminiLandDocumentExtraction]:
    """Return documents in deterministic chronological/type order independent of upload sequence."""
    return sorted(extractions, key=_canonical_doc_sort_key)


def _recover_heirs_from_extractions(
    extractions: List[GeminiLandDocumentExtraction],
) -> List[ExtractedHeirCandidate]:
    """Fallback recovery when failover returns empty heirs despite explicit heir parties."""
    recovered: List[ExtractedHeirCandidate] = []
    seen_names: set[str] = set()
    for ext in extractions:
        for party in ext.extracted_fields.parties:
            role_low = (party.role or "").lower()
            note_low = (party.status_note or "").lower()
            combined = f"{role_low} {note_low}"
            if any(skip in combined for skip in ("deceased father", "deceased owner", "deceased land", "vendor", "seller", "mortgagee", "witness", "advocate", "applicant")):
                if "heir" not in role_low:
                    continue
            if not any(tok in combined for tok in ("heir", "son", "daughter", "வாரிசு", "granddaughter", "grandson", "sole owner")):
                continue
            key = re.sub(r"[^a-z0-9]+", "", party.name.lower())
            if not key or key in seen_names:
                continue
            seen_names.add(key)
            if "sole owner" in combined:
                status = HeirStatus.SOLE_OWNER
                consent = True
            elif any(o in combined for o in ("singapore", "dubai", "uae", "overseas", "abroad", "usa", "uk")):
                status = HeirStatus.LIVING_ABSENT_OVERSEAS
                consent = False
            elif any(d in combined for d in ("bengaluru", "bangalore", "madurai", "coimbatore", "absent", "other city")):
                status = HeirStatus.LIVING_ABSENT_DOMESTIC
                consent = False
            elif any(x in combined for x in ("deceased", "died", "expired")):
                status = HeirStatus.DECEASED
                consent = False
            else:
                status = HeirStatus.LIVING_RESIDENT
                consent = "not consented" not in combined and "omitted" not in combined
            recovered.append(
                ExtractedHeirCandidate(
                    name=party.name,
                    relationship=party.role or "Legal Heir",
                    status=status,
                    consent_obtained=consent,
                    notes=party.status_note,
                )
            )
    return recovered


class TitleLineageBuilder:
    """Agent 2 implementation using Gemini Pro (with Groq text failover)."""

    def __init__(
        self,
        router: LLMRouter,
        settings: Optional[Settings] = None,
    ) -> None:
        self.router = router
        self.settings = settings or get_settings()

    async def build_lineage(
        self,
        case_id: str,
        extractions: List[GeminiLandDocumentExtraction],
    ) -> Tuple[TitleLineageGraph, List[SpellingCluster]]:
        """Build chronological title lineage graph, years_unmutated, and co-heir records."""
        ordered_extractions = sort_extractions_canonically(extractions)
        neutral_payload = [
            ext.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
            for ext in ordered_extractions
        ]
        prompt = (
            f"Case Reference: {case_id}\n"
            f"Assessment Year: {CURRENT_ASSESSMENT_YEAR}\n\n"
            "Neutralized Document Extractions:\n"
            f"{json.dumps(neutral_payload, ensure_ascii=False, separators=(',', ':'))}"
        )

        synthesized = await self.router.generate_text_structured(
            prompt=prompt,
            model_cls=LineageSynthesisOutput,
            system_instruction=_LINEAGE_SYSTEM_INSTRUCTION,
            gemini_model=self.settings.GEMINI_PRO_MODEL,
            groq_model=self.settings.GROQ_MODEL,
            thinking_level="MEDIUM",
            stage="agent2:lineage_graph",
        )

        death_year = synthesized.owner_death_year or _infer_death_year_fallback(ordered_extractions)
        patta_mutated = synthesized.patta_mutated
        if patta_mutated is None and death_year is not None:
            combined_notes = " ".join(
                note
                for ext in ordered_extractions
                for note in (
                    list(ext.extracted_fields.handwritten_margin_notes)
                    + list(ext.anomalies_observed)
                )
            ).lower()
            if any(
                kw in combined_notes
                for kw in (
                    "not been transferred",
                    "no legal heir mutation",
                    "unmutated",
                    "not mutated",
                    "வாரிசு மாற்றம் செய்யப்படவில்லை",
                )
            ):
                patta_mutated = False

        years_unmutated: Optional[int] = None
        if death_year is not None and patta_mutated is False:
            years_unmutated = max(0, CURRENT_ASSESSMENT_YEAR - death_year)

        raw_heirs = list(synthesized.heirs)
        if not raw_heirs:
            raw_heirs = _recover_heirs_from_extractions(ordered_extractions)

        heir_records: List[LegalHeirRecord] = []
        for idx, h in enumerate(raw_heirs, start=1):
            discussion = (
                CoHeirDiscussionStatus.CONSENTED
                if h.consent_obtained
                else CoHeirDiscussionStatus.NOT_CONTACTED
            )
            heir_records.append(
                LegalHeirRecord(
                    heir_id=f"HEIR-{case_id[-6:]}-{idx:02d}",
                    case_id=case_id,
                    name=h.name,
                    relationship=h.relationship,
                    status=h.status,
                    consent_obtained=h.consent_obtained,
                    discussion_status=discussion,
                    estimated_share_label=h.estimated_share_label,
                    preferred_language="ta",
                    notes=h.notes,
                )
            )

        living_heirs = [
            h for h in heir_records if h.status != HeirStatus.DECEASED
        ]
        if living_heirs:
            consented_count = sum(1 for h in living_heirs if h.consent_obtained)
            consent_ratio = round(consented_count / len(living_heirs), 2)
        else:
            consent_ratio = 0.0

        graph = TitleLineageGraph(
            case_id=case_id,
            nodes=synthesized.nodes,
            edges=synthesized.edges,
            legal_heirs=heir_records,
            patta_mutated=patta_mutated,
            years_unmutated=years_unmutated,
            consent_coverage_ratio=consent_ratio,
            missing_links=synthesized.missing_links,
        )
        return graph, synthesized.spelling_clusters
