"""Agent 3: Deterministic Pre-Checks + LLM Discrepancy Auditor & Register Matrix."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, Field

from ..config import Settings, get_settings
from ..llm_client import LLMRouter
from ..schemas import (
    DiscrepancyCategory,
    DiscrepancyItem,
    DiscrepancySeverity,
    DocumentType,
    GeminiLandDocumentExtraction,
    RegisterComparisonMatrix,
    RegisterComparisonRow,
    ResolutionTrack,
    SiloCompleteness,
    SiloType,
    TitleLineageGraph,
)
from .lineage_graph import SpellingCluster, sort_extractions_canonically
from .silo_extractor import map_document_type_to_silo

EXTENT_DRIFT_TOLERANCE_ACRES = 0.01

_EXPECTED_DOCS_BY_SILO: Dict[SiloType, List[str]] = {
    SiloType.DOCUMENT_WRITER_SUBREGISTRAR: [
        "Mother Sale Deed",
        "Encumbrance Certificate (EC)",
    ],
    SiloType.TALUK_OFFICE: [
        "Computerized Patta / Chitta",
        "Field Measurement Book (FMB) Sketch",
    ],
    SiloType.VILLAGE_ACCOUNTANT: [
        "VAO Adangal / Village Account Extract",
    ],
    SiloType.FAMILY_LAWYER: [
        "Family Arrangement / Legal Review Papers (when applicable)",
    ],
}

_MAIN_EXTENT_DOC_TYPES = {
    DocumentType.SALE_DEED,
    DocumentType.PATTA_CHITTA,
    DocumentType.VAO_ADANGAL,
    DocumentType.FMB_SKETCH,
}


@dataclass
class DeterministicAuditFindings:
    """Findings produced purely by deterministic Python rules before LLM reasoning."""

    discrepancies: List[DiscrepancyItem] = field(default_factory=list)
    kist_notes: List[str] = field(default_factory=list)
    silo_completeness: List[SiloCompleteness] = field(default_factory=list)


def _normalize_survey_token(val: str) -> str:
    return re.sub(r"\s+", "", val.strip().upper())


def _normalize_boundary_text(val: Optional[str]) -> str:
    if not val:
        return ""
    cleaned = re.sub(r"[^a-z0-9/ ]+", " ", val.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_survey_codes(text: str) -> Set[str]:
    return set(re.findall(r"\b\d+/\d+[a-zA-Z0-9]*\b", text.upper()))


def compute_silo_completeness(
    extractions: Sequence[GeminiLandDocumentExtraction],
) -> List[SiloCompleteness]:
    """Deterministically check coverage across the 4 land-record holder silos."""
    by_silo: Dict[SiloType, List[GeminiLandDocumentExtraction]] = {
        s: [] for s in SiloType
    }
    for ext in extractions:
        by_silo[map_document_type_to_silo(ext.document_type)].append(ext)

    results: List[SiloCompleteness] = []
    for silo in SiloType:
        docs = by_silo[silo]
        present_files = [d.source_file for d in docs]
        doc_types = {d.document_type for d in docs}
        missing: List[str] = []

        if silo == SiloType.DOCUMENT_WRITER_SUBREGISTRAR:
            if DocumentType.SALE_DEED not in doc_types:
                missing.append("Mother Sale Deed")
            if DocumentType.ENCUMBRANCE_CERTIFICATE not in doc_types:
                missing.append("Encumbrance Certificate (EC)")
        elif silo == SiloType.TALUK_OFFICE:
            if DocumentType.PATTA_CHITTA not in doc_types:
                missing.append("Computerized Patta / Chitta")
            if DocumentType.FMB_SKETCH not in doc_types:
                missing.append("Field Measurement Book (FMB) Sketch")
        elif silo == SiloType.VILLAGE_ACCOUNTANT:
            if DocumentType.VAO_ADANGAL not in doc_types:
                missing.append("VAO Adangal / Village Account Extract")
        elif silo == SiloType.FAMILY_LAWYER:
            pass

        if not present_files and missing:
            status = "MISSING"
        elif missing:
            status = "PARTIAL"
        elif present_files:
            status = "COMPLETE"
        else:
            status = "OPTIONAL_NONE_PRESENT"

        results.append(
            SiloCompleteness(
                silo=silo,
                present_files=present_files,
                missing_expected_docs=missing,
                completeness_status=status,
            )
        )
    return results


def _normalize_latin_tokens(val: str) -> List[str]:
    tokens = re.findall(r"[a-z]{2,}", val.lower())
    return [t for t in tokens if t not in {"sri", "smt", "thiru", "mr", "mrs", "ms", "late"}]


def _names_fuzzy_match(name_a: str, name_b: str) -> bool:
    tokens_a = _normalize_latin_tokens(name_a)
    tokens_b = _normalize_latin_tokens(name_b)
    if not tokens_a or not tokens_b:
        return False
    for ta in tokens_a:
        for tb in tokens_b:
            if ta == tb or SequenceMatcher(None, ta, tb).ratio() >= 0.84:
                return True
    return False


def _extract_year(text: str) -> Optional[int]:
    m = re.search(r"\b((?:19|20)\d{2})\b", text)
    return int(m.group(1)) if m else None


def _check_kist_arithmetic(
    extractions: Sequence[GeminiLandDocumentExtraction],
) -> List[str]:
    notes: List[str] = []
    annual_kist_re = re.compile(
        r"(?:annual\s*kist|yearly\s*kist|kist\s*/\s*yr|kist\s+per\s+year)[^\d]{0,20}(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)",
        flags=re.IGNORECASE,
    )
    arrears_re = re.compile(
        r"(?:unpaid\s*kist|kist\s*arrears|pending\s*kist[^0-9]{0,25}|land\s*tax\s*arrears|arrears\s*(?:of)?|கஸ்து|கிஸ்து)[^\d]{0,20}(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)",
        flags=re.IGNORECASE,
    )
    for ext in extractions:
        text = " | ".join(
            list(ext.extracted_fields.handwritten_margin_notes)
            + list(ext.anomalies_observed)
        )
        ann_m = annual_kist_re.search(text)
        arr_m = arrears_re.search(text)
        if arr_m:
            arrears = float(arr_m.group(1))
            if ann_m and float(ann_m.group(1)) > 0:
                annual = float(ann_m.group(1))
                years = arrears / annual
                notes.append(
                    f"{ext.source_file}: Unpaid kist arrears Rs. {arrears:.0f} "
                    f"(annual kist Rs. {annual:.0f} x {years:.1f} yrs)."
                )
            else:
                notes.append(
                    f"{ext.source_file}: Unpaid kist arrears Rs. {arrears:.0f} recorded."
                )
    return notes


def run_deterministic_audit_checks(
    extractions: Sequence[GeminiLandDocumentExtraction],
    lineage_graph: Optional[TitleLineageGraph] = None,
) -> DeterministicAuditFindings:
    """Execute deterministic Python cross-document integrity checks first."""
    findings = DeterministicAuditFindings(
        silo_completeness=compute_silo_completeness(extractions),
        kist_notes=_check_kist_arithmetic(extractions),
    )
    discrepancies: List[DiscrepancyItem] = []

    # 1. Extent drift (> 0.01 acres across main land registers)
    extent_points: List[Tuple[str, float]] = []
    for ext in extractions:
        if ext.document_type not in _MAIN_EXTENT_DOC_TYPES:
            continue
        extent = ext.extracted_fields.extent
        if extent and extent.acres is not None and extent.acres > 0:
            extent_points.append((ext.source_file, float(extent.acres)))

    if len(extent_points) >= 2:
        acres_vals = [a for _, a in extent_points]
        spread = max(acres_vals) - min(acres_vals)
        if spread > EXTENT_DRIFT_TOLERANCE_ACRES:
            sources = [src for src, _ in extent_points]
            detail_str = ", ".join(f"{src}: {val:.2f} Ac" for src, val in extent_points)
            discrepancies.append(
                DiscrepancyItem(
                    discrepancy_id="DET-AREA-DRIFT",
                    category=DiscrepancyCategory.AREA_EXTENT_DRIFT,
                    severity=DiscrepancySeverity.HIGH,
                    resolution_track=ResolutionTrack.REVENUE_AUTHORITY_DECISION,
                    summary=f"Area extent drift of {spread:.2f} acres across registers ({detail_str}).",
                    conflicting_sources=sources,
                    remediation_action=(
                        "Commission Taluk Surveyor measurement and FMB boundary reconciliation "
                        "under the TN Survey & Boundaries Act, 1923."
                    ),
                    legal_pattern_ref="pattern_02_fmb_resurvey_boundary_drift.md",
                )
            )

    # 2. Old Survey vs Resurvey correlation gap
    old_surveys: Set[str] = set()
    resurveys: Set[str] = set()
    old_sources: List[str] = []
    resurvey_sources: List[str] = []
    correlation_noted = False

    for ext in extractions:
        ef = ext.extracted_fields
        if ef.old_survey_numbers:
            old_surveys.update(_normalize_survey_token(s) for s in ef.old_survey_numbers)
            old_sources.append(ext.source_file)
        if ef.resurvey_numbers:
            resurveys.update(_normalize_survey_token(s) for s in ef.resurvey_numbers)
            resurvey_sources.append(ext.source_file)
        notes_blob = " ".join(ef.handwritten_margin_notes + ext.anomalies_observed).lower()
        if "a-register correlation" in notes_blob or "correlation certificate" in notes_blob:
            if "missing" not in notes_blob and "no " not in notes_blob and "without" not in notes_blob:
                correlation_noted = True

    if old_surveys and resurveys and not old_surveys.intersection(resurveys) and not correlation_noted:
        discrepancies.append(
            DiscrepancyItem(
                discrepancy_id="DET-SURVEY-GAP",
                category=DiscrepancyCategory.SURVEY_RESURVEY_CORRELATION_GAP,
                severity=DiscrepancySeverity.HIGH,
                resolution_track=ResolutionTrack.REVENUE_AUTHORITY_DECISION,
                summary=(
                    f"Unbridged Old Survey ({', '.join(sorted(old_surveys))}) vs "
                    f"Resurvey ({', '.join(sorted(resurveys))}) without an A-Register Correlation Statement."
                ),
                conflicting_sources=sorted(set(old_sources + resurvey_sources)),
                remediation_action=(
                    "Obtain a certified Old-to-New Survey Correlation Statement / A-Register extract "
                    "from the jurisdictional Taluk Office."
                ),
                legal_pattern_ref="pattern_02_fmb_resurvey_boundary_drift.md",
            )
        )

    # 3. N/S/E/W neighbor boundary conflicts
    directions = ("north", "south", "east", "west")
    conflicting_dirs: List[str] = []
    boundary_sources: Set[str] = set()
    for direction in directions:
        entries: List[Tuple[str, str, Set[str]]] = []
        for ext in extractions:
            b = ext.extracted_fields.boundaries_nsew
            if not b:
                continue
            raw_val = getattr(b, direction, None)
            norm = _normalize_boundary_text(raw_val)
            if norm:
                entries.append((ext.source_file, norm, _extract_survey_codes(raw_val or "")))
        if len(entries) >= 2:
            code_sets = [codes for _, _, codes in entries if codes]
            has_canal_vs_private = any(
                "canal" in txt or "poramboke" in txt or "vaikkal" in txt
                for _, txt, _ in entries
            ) and any(
                "canal" not in txt and "poramboke" not in txt and "vaikkal" not in txt
                for _, txt, _ in entries
            )
            distinct_codes = len({tuple(sorted(c)) for c in code_sets}) > 1
            distinct_road_fence = any("road" in txt for _, txt, _ in entries) and any(
                "fence" in txt or "disputed" in txt for _, txt, _ in entries
            )
            if has_canal_vs_private or distinct_road_fence or (distinct_codes and not (old_surveys and resurveys and len(code_sets) == 2 and all(len(c) == 1 for c in code_sets) and False)):
                # Only trigger distinct_codes if codes actually conflict (and not just pure old->new identical pairs unless canal/dispute)
                if has_canal_vs_private or distinct_road_fence or (
                    distinct_codes and any("conflict" in " ".join(e.anomalies_observed).lower() or "poramboke" in txt or "disputed" in txt for e in extractions for _, txt, _ in entries)
                ):
                    conflicting_dirs.append(direction.capitalize())
                    for src, _, _ in entries:
                        boundary_sources.add(src)

    if conflicting_dirs:
        discrepancies.append(
            DiscrepancyItem(
                discrepancy_id="DET-BOUNDARY-CONFLICT",
                category=DiscrepancyCategory.BOUNDARY_NEIGHBOR_CONFLICT,
                severity=DiscrepancySeverity.CRITICAL,
                resolution_track=ResolutionTrack.REVENUE_AUTHORITY_DECISION,
                summary=(
                    f"Neighbor boundary mismatch on {', '.join(conflicting_dirs)} boundary "
                    "between deed schedule and FMB/village records."
                ),
                conflicting_sources=sorted(boundary_sources),
                remediation_action=(
                    "Conduct joint Taluk Surveyor field verification under TN Survey & Boundaries Act, 1923 "
                    "and seek FMB / Rectification Deed alignment."
                ),
                legal_pattern_ref="pattern_02_fmb_resurvey_boundary_drift.md",
            )
        )

    # 4. Uncancelled mortgages & unrevoked GPAs in EC
    for ext in extractions:
        for enc in ext.extracted_fields.encumbrance_entries:
            nature_low = enc.nature.lower()
            if not enc.discharge_recorded:
                if "mortgage" in nature_low or "hypothecation" in nature_low:
                    discrepancies.append(
                        DiscrepancyItem(
                            discrepancy_id=f"DET-MORTGAGE-{enc.doc_no_year}",
                            category=DiscrepancyCategory.UNRELEASED_MORTGAGE_ENCUMBRANCE,
                            severity=DiscrepancySeverity.CRITICAL,
                            resolution_track=ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL,
                            summary=(
                                f"Uncancelled mortgage {enc.doc_no_year} ({enc.nature}) in favor of "
                                f"{enc.claimant} with no registered Discharge Receipt."
                            ),
                            conflicting_sources=[ext.source_file],
                            remediation_action=(
                                f"Settle dues with {enc.claimant} and register a Discharge Receipt at the SRO."
                            ),
                            legal_pattern_ref="pattern_03_ec_cooperative_mortgage_subdivision.md",
                        )
                    )
                elif "gpa" in nature_low or "power of attorney" in nature_low:
                    discrepancies.append(
                        DiscrepancyItem(
                            discrepancy_id=f"DET-GPA-{enc.doc_no_year}",
                            category=DiscrepancyCategory.UNAUTHORIZED_GPA_OR_PARTIAL_SALE,
                            severity=DiscrepancySeverity.CRITICAL,
                            resolution_track=ResolutionTrack.CIVIL_COURT_MATTER,
                            summary=(
                                f"Unrevoked General Power of Attorney {enc.doc_no_year} "
                                f"({enc.executant} -> {enc.claimant}) without full co-heir authority."
                            ),
                            conflicting_sources=[ext.source_file],
                            remediation_action=(
                                f"Execute and register a formal Revocation/Cancellation of GPA {enc.doc_no_year} at the SRO."
                            ),
                        )
                    )

    # 5. Unmutated deceased pattadar (operates strictly on AI-extracted fields)
    deceased_names: List[str] = []
    death_years: List[int] = []
    death_sources: List[str] = []
    explicit_unmutated_note = False

    death_name_re = re.compile(
        r"(?:pattadar|owner|பட்டாதாரர்)\s+([A-Za-z.\s]{3,40}?)\s+(?:is\s+)?(?:deceased|expired|died|இறந்துவிட்டார்)",
        flags=re.IGNORECASE,
    )
    for ext in extractions:
        blobs = list(ext.extracted_fields.handwritten_margin_notes) + list(ext.anomalies_observed)
        joined = " | ".join(blobs)
        joined_low = joined.lower()
        doc_has_death = ext.document_type == DocumentType.DEATH_CERTIFICATE or any(
            kw in joined_low for kw in ("expired", "deceased", "died", "death", "இறந்து")
        )
        for p in ext.extracted_fields.parties:
            role_low = (p.role or "").lower()
            note_low = (p.status_note or "").lower()
            if any(k in f"{role_low} {note_low}" for k in ("deceased", "died", "expired")):
                doc_has_death = True
                deceased_names.append(p.name)
                yr = _extract_year(note_low)
                if yr:
                    death_years.append(yr)
        for m in death_name_re.finditer(joined):
            deceased_names.append(m.group(1).strip())
        if doc_has_death:
            death_sources.append(ext.source_file)
            for blob in blobs:
                if any(k in blob.lower() for k in ("deceased", "expired", "died", "death", "இறந்து")):
                    yr = _extract_year(blob)
                    if yr:
                        death_years.append(yr)
        if any(
            kw in joined_low
            for kw in (
                "no legal heir mutation",
                "not been transferred to legal heirs",
                "has not been legally mutated",
                "patta.*not mutated",
                "unmutated",
                "வாரிசு மாற்றம் செய்யப்படவில்லை",
            )
        ):
            explicit_unmutated_note = True

    ec_docs = [e for e in extractions if e.document_type == DocumentType.ENCUMBRANCE_CERTIFICATE]
    earliest_death_year = min(death_years) if death_years else None
    post_death_registered_transfer = False
    if earliest_death_year is not None:
        for ec in ec_docs:
            for enc in ec.extracted_fields.encumbrance_entries:
                enc_yr = _extract_year(enc.doc_no_year)
                if enc_yr and enc_yr > earliest_death_year:
                    if any(t in enc.nature.lower() for t in ("sale", "partition", "settlement", "release")):
                        post_death_registered_transfer = True

    patta_docs = [e for e in extractions if e.document_type == DocumentType.PATTA_CHITTA]
    if (deceased_names or death_sources) and patta_docs:
        patta_party_matches_deceased = any(
            _names_fuzzy_match(party.name, dname)
            for p in patta_docs
            for party in p.extracted_fields.parties
            for dname in deceased_names
        )
        patta_unmutated = (
            (lineage_graph is not None and lineage_graph.patta_mutated is False)
            or (patta_party_matches_deceased and not post_death_registered_transfer)
            or (explicit_unmutated_note and not (lineage_graph is not None and lineage_graph.patta_mutated is True))
            or any(
                "unmutated" in " ".join(p.anomalies_observed + p.extracted_fields.handwritten_margin_notes).lower()
                or "deceased" in " ".join(p.anomalies_observed + p.extracted_fields.handwritten_margin_notes).lower()
                or any(
                    party.status_note and "deceased" in party.status_note.lower()
                    for party in p.extracted_fields.parties
                )
                for p in patta_docs
            )
        )
        if patta_unmutated:
            yrs_val = (
                lineage_graph.years_unmutated
                if lineage_graph and lineage_graph.years_unmutated is not None
                else ((2026 - earliest_death_year) if earliest_death_year else None)
            )
            yrs = f" ({yrs_val} years unmutated)" if yrs_val is not None else ""
            src_docs = sorted({*(p.source_file for p in patta_docs), *death_sources})
            discrepancies.append(
                DiscrepancyItem(
                    discrepancy_id="DET-DECEASED-PATTADAR",
                    category=DiscrepancyCategory.UNMUTATED_DECEASED_PATTADAR,
                    severity=DiscrepancySeverity.CRITICAL,
                    resolution_track=(
                        ResolutionTrack.REVENUE_AUTHORITY_DECISION
                        if (yrs_val or 0) >= 10
                        else ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL
                    ),
                    summary=f"Patta remains in deceased owner's name without legal-heir mutation{yrs}.",
                    conflicting_sources=src_docs,
                    remediation_action=(
                        "Obtain Legal Heirship (Varisu) Certificate and apply to the Tahsildar for Patta mutation."
                    ),
                    legal_pattern_ref="pattern_01_oral_partition_unmutated_patta_heirs.md",
                )
            )

    # 6. Informal transfer / Koorchit / Absent or omitted co-heir vs EC
    koorchit_docs = [e for e in extractions if e.document_type == DocumentType.FAMILY_KOORCHIT]
    sale_memo_docs = [e for e in extractions if e.document_type == DocumentType.PRIVATE_SALE_MEMO]
    informal_docs = koorchit_docs + sale_memo_docs

    ec_has_partition = any(
        any(tok in enc.nature.lower() for tok in ("partition", "release", "settlement"))
        for ec in ec_docs
        for enc in ec.extracted_fields.encumbrance_entries
    )
    absent_clue_sources: List[str] = []
    absent_keywords = (
        "absent",
        "overseas",
        "singapore",
        "dubai",
        "did not give consent",
        "without consent",
        "not signed",
        "non-signatory",
        "omitted",
        "பிற வாரிசுகள் சம்மதம்",
        "சம்மதம் / பதிவு",
    )
    for ext in extractions:
        doc_blob = " ".join(
            list(ext.extracted_fields.handwritten_margin_notes)
            + list(ext.anomalies_observed)
            + [f"{p.role or ''} {p.status_note or ''}" for p in ext.extracted_fields.parties]
        ).lower()
        if any(kw in doc_blob for kw in absent_keywords):
            absent_clue_sources.append(ext.source_file)

    if ((koorchit_docs and not ec_has_partition) or absent_clue_sources):
        src_docs = sorted({*(d.source_file for d in koorchit_docs), *absent_clue_sources, *(ec.source_file for ec in ec_docs)})
        discrepancies.append(
            DiscrepancyItem(
                discrepancy_id="DET-ABSENT-COHEIR",
                category=DiscrepancyCategory.ABSENT_CO_HEIR_UNPARTITIONED,
                severity=DiscrepancySeverity.HIGH,
                resolution_track=ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL,
                summary=(
                    "Unregistered oral/koorchit family arrangement without registered partition or verified consent "
                    "from all absent/overseas co-heirs."
                ),
                conflicting_sources=src_docs,
                remediation_action=(
                    "Share bilingual co-heir brief, obtain verified consent or consular POA from absent co-heirs, "
                    "and execute a registered Partition or Release Deed at the SRO."
                ),
                legal_pattern_ref="pattern_01_oral_partition_unmutated_patta_heirs.md",
            )
        )

    if informal_docs and ec_docs and not ec_has_partition:
        has_sale_memo = any(
            e.document_type == DocumentType.PRIVATE_SALE_MEMO
            or any(
                kw in note.lower()
                for note in (
                    list(e.extracted_fields.handwritten_margin_notes)
                    + list(e.anomalies_observed)
                    + [enc.nature for enc in e.extracted_fields.encumbrance_entries]
                )
                for kw in ("sale memo", "private sale", "sale agreement", "cash receipt")
            )
            for e in informal_docs
        )
        if has_sale_memo:
            discrepancies.append(
                DiscrepancyItem(
                    discrepancy_id="DET-UNREG-TRANSFER",
                    category=DiscrepancyCategory.UNREGISTERED_CHAIN_TRANSFER,
                    severity=DiscrepancySeverity.CRITICAL,
                    resolution_track=ResolutionTrack.CIVIL_COURT_MATTER,
                    summary=(
                        "Unregistered hand-to-hand private sale memo exists outside "
                        "the Sub-Registrar Encumbrance Certificate."
                    ),
                    conflicting_sources=[d.source_file for d in informal_docs + ec_docs],
                    remediation_action=(
                        "Resolve unregistered transfer claims through formal settlement or Civil Court adjudication."
                    ),
                )
            )

    findings.discrepancies = discrepancies
    return findings


class AuditSynthesisOutput(BaseModel):
    """Structured LLM output for Agent 3."""

    register_rows: List[RegisterComparisonRow] = Field(default_factory=list)
    consistent_fields: List[str] = Field(default_factory=list)
    conflicting_fields: List[str] = Field(default_factory=list)
    summary_note: Optional[str] = None
    discrepancies: List[DiscrepancyItem] = Field(default_factory=list)


_AUDITOR_SYSTEM_INSTRUCTION = """You are a senior Tamil Nadu land-record title auditor.
You receive:
1. Neutralized document extractions (identified ONLY by neutral aliases like `document_01.pdf`).
2. The Title Lineage & Co-Heir Graph.
3. Preliminary deterministic Python check findings.

Tasks:
A. Build `register_rows` (the cross-register comparison matrix): one row per document comparing:
   - `source_alias` (e.g. `document_01.pdf`), `display_label`, `silo`, `document_type`
   - `owner_name`, `survey_number`, `extent_acres`, `boundary_north/south/east/west`, `encumbrance_or_mutation_note`
   - `is_consistent` (false if this register conflicts with other registers on owner, survey, extent, boundaries, or encumbrance).
   Also populate `consistent_fields` and `conflicting_fields`.

B. Produce the final deduplicated list of `discrepancies` covering ALL real defects across the 12 categories:
   - UNMUTATED_DECEASED_PATTADAR
   - AREA_EXTENT_DRIFT
   - NAME_SPELLING_MISMATCH
   - ABSENT_CO_HEIR_UNPARTITIONED
   - UNRELEASED_MORTGAGE_ENCUMBRANCE
   - SURVEY_RESURVEY_CORRELATION_GAP
   - BOUNDARY_NEIGHBOR_CONFLICT
   - UNREGISTERED_CHAIN_TRANSFER
   - UNAUTHORIZED_GPA_OR_PARTIAL_SALE
   - INFORMAL_CREDIT_PRESSURE
   - RIVAL_OWNERSHIP_CLAIM_COURT
   - MISSING_HEIR_BRANCH

Rules:
- CLEAN CONTROL RULE: If the registered Sale Deed, mutated Patta (matching the vendee), clean EC (within its search window), and FMB sketch agree on owner, survey number, extent, and all 4 boundaries with no uncancelled encumbrances or family/court disputes, return `discrepancies: []`!
- A prior mother-deed recital referenced inside a registered Sale Deed (e.g., "vendor acquired via Sale Deed 1120/2003" or "Settlement Deed 214/1968" predating the EC search window) is normal historical chain context — NEVER flag it as `UNREGISTERED_CHAIN_TRANSFER` or `SURVEY_RESURVEY_CORRELATION_GAP`!
- Keep EVERY valid deterministic finding (extent drift, survey correlation gaps, boundary conflicts, uncancelled mortgages, unrevoked GPAs, deceased pattadar, unregistered third-party sale memo).
- Category precision rules:
  * Intra-family unregistered Koorchit omitting co-heirs WITHOUT a third-party sale memo -> `ABSENT_CO_HEIR_UNPARTITIONED` (do NOT also add `UNREGISTERED_CHAIN_TRANSFER`).
  * Unregistered hand-to-hand sale memo/agreement conveying land to a third-party buyer outside the EC -> `UNREGISTERED_CHAIN_TRANSFER`.
  * If omitted heirs include a predeceased heir's branch (e.g. granddaughter of a predeceased son) alongside absent heirs -> use `MISSING_HEIR_BRANCH` (rather than duplicating `ABSENT_CO_HEIR_UNPARTITIONED`).
  * Tamil/English spelling mismatches -> `NAME_SPELLING_MISMATCH`.
  * Private moneylender demand / deed custody pledge -> `INFORMAL_CREDIT_PRESSURE`.
  * Active civil suit (O.S. number) / stayed Tahsildar inquiry / rival claimant -> `RIVAL_OWNERSHIP_CLAIM_COURT`.
- Assign accurate `resolution_track` (ADMINISTRATIVE_OR_CONSENSUAL, REVENUE_AUTHORITY_DECISION, or CIVIL_COURT_MATTER) and cite exact `source_alias` names in `conflicting_sources`."""


class CrossRegisterDiscrepancyAuditor:
    """Agent 3 implementation: deterministic Python checks + Gemini/Groq cross-register reasoning."""

    def __init__(
        self,
        router: LLMRouter,
        settings: Optional[Settings] = None,
    ) -> None:
        self.router = router
        self.settings = settings or get_settings()

    async def audit(
        self,
        case_id: str,
        extractions: List[GeminiLandDocumentExtraction],
        lineage_graph: TitleLineageGraph,
        spelling_clusters: Optional[List[SpellingCluster]] = None,
        display_labels: Optional[Dict[str, str]] = None,
    ) -> Tuple[List[SiloCompleteness], RegisterComparisonMatrix, List[DiscrepancyItem]]:
        ordered_extractions = sort_extractions_canonically(extractions)
        det = run_deterministic_audit_checks(ordered_extractions, lineage_graph)

        prompt_payload = {
            "case_id": case_id,
            "extractions": [
                e.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
                for e in ordered_extractions
            ],
            "lineage_graph": lineage_graph.model_dump(
                mode="json", exclude_none=True, exclude_defaults=True
            ),
            "spelling_clusters": [
                c.model_dump(mode="json") for c in (spelling_clusters or [])
            ],
            "deterministic_findings": [
                d.model_dump(mode="json", exclude_none=True)
                for d in det.discrepancies
            ],
            "kist_notes": det.kist_notes,
        }
        prompt = json.dumps(prompt_payload, ensure_ascii=False, separators=(",", ":"))

        llm_out = await self.router.generate_text_structured(
            prompt=prompt,
            model_cls=AuditSynthesisOutput,
            system_instruction=_AUDITOR_SYSTEM_INSTRUCTION,
            gemini_model=self.settings.GEMINI_PRO_MODEL,
            groq_model=self.settings.GROQ_MODEL,
            thinking_level="MEDIUM",
            stage="agent3:discrepancy_auditor",
        )

        # Merge deterministic discrepancies if LLM omitted a critical deterministic category
        merged: List[DiscrepancyItem] = list(llm_out.discrepancies)
        present_categories = {d.category for d in merged}
        for det_item in det.discrepancies:
            if det_item.category not in present_categories:
                merged.append(det_item)
                present_categories.add(det_item.category)

        # Normalize discrepancy IDs cleanly
        for idx, item in enumerate(merged, start=1):
            if not item.discrepancy_id:
                item.discrepancy_id = f"DISC-{idx:02d}"

        # Ensure display labels match privacy-masked labels if provided
        rows = llm_out.register_rows
        if display_labels:
            for row in rows:
                if row.source_alias in display_labels:
                    row.display_label = display_labels[row.source_alias]

        summary_note = llm_out.summary_note
        if det.kist_notes:
            kist_line = "Land Tax / Kist Arrears: " + "; ".join(det.kist_notes)
            if summary_note and "kist" not in summary_note.lower():
                summary_note = f"{summary_note}\n\n{kist_line}"
            elif not summary_note:
                summary_note = kist_line

        matrix = RegisterComparisonMatrix(
            case_id=case_id,
            rows=rows,
            consistent_fields=llm_out.consistent_fields,
            conflicting_fields=llm_out.conflicting_fields,
            summary_note=summary_note,
        )
        return det.silo_completeness, matrix, merged
