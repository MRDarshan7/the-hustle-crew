"""Agent 4: Cure Roadmap Planner, EN/TA Co-Heir Brief, and Petition/Dossier Drafter."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from ..config import Settings, get_settings
from ..db import utc_now_iso
from ..llm_client import LLMRouter
from ..schemas import (
    AuditResultPayload,
    CaseArtifactRecord,
    CureAction,
    CureEventRecord,
    CureStatus,
    LegalHeirRecord,
    ResolutionTrack,
)

REQUIRED_ARTIFACT_TYPES = (
    "tahsildar_mutation_petition",
    "co_heir_release_or_partition_brief",
    "affidavit_name_and_survey",
    "advocate_court_dossier",
)


class DraftedArtifactItem(BaseModel):
    artifact_type: str
    title: str
    language: str = "en"
    content_markdown: str


class CurePlanningOutput(BaseModel):
    cure_actions: List[CureAction] = Field(default_factory=list)
    co_heir_brief_en: str
    co_heir_brief_ta: str
    artifacts: List[DraftedArtifactItem] = Field(default_factory=list)


_CURE_SYSTEM_INSTRUCTION = """You are a Tamil Nadu land-record title cure planner and legal-brief drafter for Landtitle AI.

CRITICAL LEGAL BOUNDARY:
- Landtitle AI organizes facts and drafts structured petitions/dossiers for families, Tahsildars, Taluk Surveyors, SROs, and Civil Courts.
- NEVER claim that Landtitle AI decides contested ownership, cancels civil suits, or overrides Revenue Authorities / Civil Courts.
- For any `CIVIL_COURT_MATTER` or `REVENUE_AUTHORITY_DECISION` item, clearly route it to the appropriate statutory forum.

Tasks:
1. Build prioritized `cure_actions` mapped to `discrepancy_id` and `resolution_track`, with realistic `score_impact` (positive integer) and `required_artifact`.
2. Write warm, neutral, accurate `co_heir_brief_en` (English) and `co_heir_brief_ta` (Tamil) explaining the current record status, what is missing, and how resident/absent/overseas/branch heirs can participate fairly.
3. Draft ALL four structured Markdown documents in `artifacts`:
   - `tahsildar_mutation_petition`: Application to the jurisdictional Tahsildar / Taluk Head Surveyor for Patta mutation, A-Register correlation, FMB boundary verification, and any kist arrears clearance (citing neutral document aliases).
   - `co_heir_release_or_partition_brief`: Family consensus & co-heir participation memo (with EN + TA summary blocks) outlining registered Partition / Release Deed or consular POA steps.
   - `affidavit_name_and_survey`: One-and-the-Same Identity & Survey Correlation Affidavit draft reconciling Tamil/English transliteration variants and pre-resurvey/resurvey references.
   - `advocate_court_dossier`: Structured Legal & Authority Escalation Dossier summarizing chain gaps, uncancelled encumbrances/GPAs, unregistered memos, informal credit demands, and pending suits/inquiries for an Advocate or Civil Court.
4. Format Markdown cleanly: never leave unclosed `**` bold markers (keep salutations like `Respected Sir/Madam,` as plain text, not `**Respected Sir/Madam,`)."""


def _strip_unmatched_bold_in_line(line: str) -> str:
    """Pair valid CommonMark '**' spans on a single line and remove only unmatched markers."""
    positions = [m.start() for m in re.finditer(r"\*\*", line)]
    if len(positions) % 2 == 0:
        return line
    if len(positions) == 1:
        idx = positions[0]
        return line[:idx] + line[idx + 2 :]

    # Stack match: opening '**' has non-whitespace after it; closing '**' has non-whitespace before it.
    open_stack: List[int] = []
    unmatched: List[int] = []
    for pos in positions:
        before = line[pos - 1] if pos > 0 else " "
        after = line[pos + 2] if pos + 2 < len(line) else " "
        can_close = not before.isspace()
        can_open = not after.isspace()
        if can_close and open_stack:
            open_stack.pop()
        elif can_open:
            open_stack.append(pos)
        else:
            unmatched.append(pos)

    to_remove = sorted(set(unmatched + open_stack), reverse=True)
    result = line
    for pos in to_remove:
        result = result[:pos] + result[pos + 2 :]
    return result


def sanitize_artifact_markdown(text: str) -> str:
    """Remove stray unmatched '**' markers so drafted petitions render cleanly in Markdown."""
    if not text:
        return text
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = normalized.split("\n\n")
    fixed_paragraphs: List[str] = []
    for para in paragraphs:
        if para.count("**") % 2 == 1:
            para = "\n".join(_strip_unmatched_bold_in_line(ln) for ln in para.split("\n"))
        fixed_paragraphs.append(para)
    return "\n\n".join(fixed_paragraphs)


def _load_reference_snippets(settings: Settings, max_chars: int = 1600) -> str:
    ref_dir = settings.resolved_raw_references_dir
    if not ref_dir.is_dir():
        return ""
    chunks: List[str] = []
    for pattern_file in sorted((ref_dir / "court_dispute_patterns").glob("pattern_*.md")):
        lines = [
            ln.strip()
            for ln in pattern_file.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith(">")
        ]
        chunks.append(f"### {pattern_file.name}\n" + "\n".join(lines[:10]))
    combined = "\n\n".join(chunks)
    return combined[:max_chars]


class CurePlannerAndDrafter:
    """Agent 4 implementation grounded in Tamil Nadu court dispute patterns & portal references."""

    def __init__(
        self,
        router: LLMRouter,
        settings: Optional[Settings] = None,
    ) -> None:
        self.router = router
        self.settings = settings or get_settings()

    async def plan_and_draft(
        self,
        case_id: str,
        audit_payload: AuditResultPayload,
        co_heirs: List[LegalHeirRecord],
        cure_events: Optional[List[CureEventRecord]] = None,
        jurisdiction: Optional[Dict[str, str]] = None,
    ) -> Tuple[List[CureAction], str, str, List[CaseArtifactRecord]]:
        """Generate prioritized cures, EN/TA co-heir briefs, and downloadable Markdown artifacts."""
        references = _load_reference_snippets(self.settings)
        prompt_obj = {
            "case_id": case_id,
            "jurisdiction": jurisdiction or {},
            "discrepancies": [
                {
                    "id": d.discrepancy_id,
                    "category": d.category.value,
                    "severity": d.severity.value,
                    "track": d.resolution_track.value,
                    "summary": d.summary,
                    "sources": d.conflicting_sources,
                    "remediation": d.remediation_action,
                }
                for d in audit_payload.discrepancies
            ],
            "co_heirs": [
                {
                    "name": h.name,
                    "relationship": h.relationship,
                    "status": h.status.value,
                    "consent_obtained": h.consent_obtained,
                }
                for h in co_heirs
            ],
            "recorded_cures": [c.cure_id for c in (cure_events or [])],
            "tn_legal_references": references,
        }
        prompt = json.dumps(prompt_obj, ensure_ascii=False)

        output = await self.router.generate_text_structured(
            prompt=prompt,
            model_cls=CurePlanningOutput,
            system_instruction=_CURE_SYSTEM_INSTRUCTION,
            gemini_model=self.settings.GEMINI_PRO_MODEL,
            groq_model=self.settings.GROQ_MODEL,
            thinking_level="LOW",
            stage="agent4:cure_planner",
        )

        # Apply recorded cure statuses if any cure_events already exist
        completed_cure_ids = {
            ev.cure_id
            for ev in (cure_events or [])
            if ev.status_after in (CureStatus.COMPLETED, CureStatus.WAIVED)
        }
        cures: List[CureAction] = []
        for idx, action in enumerate(output.cure_actions, start=1):
            if not action.cure_id:
                action.cure_id = f"CURE-{idx:02d}"
            if action.cure_id in completed_cure_ids:
                action.status = CureStatus.COMPLETED
            cures.append(action)

        now = utc_now_iso()
        by_type = {a.artifact_type: a for a in output.artifacts}
        artifacts: List[CaseArtifactRecord] = []
        for art_type in REQUIRED_ARTIFACT_TYPES:
            drafted = by_type.get(art_type)
            if drafted is None:
                drafted = DraftedArtifactItem(
                    artifact_type=art_type,
                    title=art_type.replace("_", " ").title(),
                    language="en",
                    content_markdown=(
                        f"# {art_type.replace('_', ' ').title()}\n\n"
                        f"Case ID: `{case_id}`\n\n"
                        "No blocking items required for this track, or pending detailed inputs.\n"
                    ),
                )
            artifacts.append(
                CaseArtifactRecord(
                    artifact_id=f"ART-{case_id[-6:]}-{art_type[:8].upper()}",
                    case_id=case_id,
                    artifact_type=art_type,
                    title=drafted.title,
                    language=drafted.language,
                    content_markdown=sanitize_artifact_markdown(drafted.content_markdown),
                    created_at=now,
                )
            )

        return cures, output.co_heir_brief_en, output.co_heir_brief_ta, artifacts
