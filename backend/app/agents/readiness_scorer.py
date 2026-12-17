"""Agent 5: Deterministic 3-Pillar Title Readiness Scorer (Zero LLM Calls)."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Set, Tuple

from ..schemas import (
    AuditResultPayload,
    CanonicalProperty,
    CaseFinancialContext,
    CoHeirDiscussionStatus,
    CollateralStatus,
    CureEventRecord,
    CureStatus,
    DiscrepancyCategory,
    DiscrepancyItem,
    DiscrepancySeverity,
    DisputeDelayRisk,
    HeirStatus,
    LegalHeirRecord,
    PillarReadiness,
    ReadinessFlag,
    ReadinessOverallStatus,
    ResolutionTrack,
    TitleReadinessAssessment,
)

# Rule-based weights per discrepancy category (no bundle IDs hardcoded)
_CATEGORY_PENALTIES: Dict[DiscrepancyCategory, int] = {
    DiscrepancyCategory.RIVAL_OWNERSHIP_CLAIM_COURT: 24,
    DiscrepancyCategory.UNREGISTERED_CHAIN_TRANSFER: 14,
    DiscrepancyCategory.UNAUTHORIZED_GPA_OR_PARTIAL_SALE: 12,
    DiscrepancyCategory.MISSING_HEIR_BRANCH: 12,
    DiscrepancyCategory.INFORMAL_CREDIT_PRESSURE: 10,
    DiscrepancyCategory.UNMUTATED_DECEASED_PATTADAR: 15,
    DiscrepancyCategory.ABSENT_CO_HEIR_UNPARTITIONED: 15,
    DiscrepancyCategory.UNRELEASED_MORTGAGE_ENCUMBRANCE: 16,
    DiscrepancyCategory.BOUNDARY_NEIGHBOR_CONFLICT: 26,
    DiscrepancyCategory.SURVEY_RESURVEY_CORRELATION_GAP: 17,
    DiscrepancyCategory.AREA_EXTENT_DRIFT: 10,
    DiscrepancyCategory.NAME_SPELLING_MISMATCH: 6,
}

# Which categories primarily impact each of the 3 readiness pillars
_FAIR_SALE_CATEGORIES: Set[DiscrepancyCategory] = {
    DiscrepancyCategory.UNMUTATED_DECEASED_PATTADAR,
    DiscrepancyCategory.ABSENT_CO_HEIR_UNPARTITIONED,
    DiscrepancyCategory.MISSING_HEIR_BRANCH,
    DiscrepancyCategory.AREA_EXTENT_DRIFT,
    DiscrepancyCategory.SURVEY_RESURVEY_CORRELATION_GAP,
    DiscrepancyCategory.BOUNDARY_NEIGHBOR_CONFLICT,
    DiscrepancyCategory.UNRELEASED_MORTGAGE_ENCUMBRANCE,
    DiscrepancyCategory.UNREGISTERED_CHAIN_TRANSFER,
    DiscrepancyCategory.UNAUTHORIZED_GPA_OR_PARTIAL_SALE,
    DiscrepancyCategory.RIVAL_OWNERSHIP_CLAIM_COURT,
    DiscrepancyCategory.NAME_SPELLING_MISMATCH,
}

_INHERITANCE_CATEGORIES: Set[DiscrepancyCategory] = {
    DiscrepancyCategory.UNMUTATED_DECEASED_PATTADAR,
    DiscrepancyCategory.ABSENT_CO_HEIR_UNPARTITIONED,
    DiscrepancyCategory.MISSING_HEIR_BRANCH,
    DiscrepancyCategory.NAME_SPELLING_MISMATCH,
    DiscrepancyCategory.UNREGISTERED_CHAIN_TRANSFER,
    DiscrepancyCategory.UNAUTHORIZED_GPA_OR_PARTIAL_SALE,
    DiscrepancyCategory.RIVAL_OWNERSHIP_CLAIM_COURT,
}

_BANK_PLEDGE_CATEGORIES: Set[DiscrepancyCategory] = set(DiscrepancyCategory)

_AUTHORITY_RESOLUTION_PATTERN = re.compile(
    r"(?:decree|order|judgment|dismissed|withdrawn|compromise|settled|tahsildar|sub-court|"
    r"civil\s*court|na\.?\s*ka\.?|o\.?\s*s\.?|r\.?\s*c\.?\s*o\.?\s*p\.?|\b\d+/\d{4}\b)",
    flags=re.IGNORECASE,
)


def is_authority_resolution_evidence(evidence_note: Optional[str]) -> bool:
    """Return True if evidence_note cites a formal court or revenue authority resolution."""
    if not evidence_note or len(evidence_note.strip()) < 6:
        return False
    return bool(_AUTHORITY_RESOLUTION_PATTERN.search(evidence_note))


def _apply_smooth_penalty(raw_penalty: int) -> int:
    if raw_penalty <= 68:
        return raw_penalty
    # Smoothly saturate multi-defect stacking so heavily entangled cases land in ~10-25
    return min(84, int(round(68 + (raw_penalty - 68) * 0.22)))


def _pillar_status(score: int, has_blocker: bool, has_court: bool) -> str:
    if has_court and score < 30:
        return "BLOCKED"
    if score >= 80 and not has_blocker:
        return "READY"
    if score >= 60 and not has_blocker:
        return "ACTION_NEEDED"
    if score < 25:
        return "REJECTED" if has_court else "BLOCKED"
    return "HOLD" if has_blocker else "ACTION_NEEDED"


class DeterministicReadinessScorer:
    """Agent 5: Pure Python 3-pillar Title Readiness Scorer (zero LLM calls)."""

    async def score_readiness(
        self,
        case_id: str,
        financial_context: Optional[CaseFinancialContext],
        canonical_property: Optional[CanonicalProperty],
        audit_payload: AuditResultPayload,
        co_heirs: List[LegalHeirRecord],
        cure_events: Optional[List[CureEventRecord]] = None,
    ) -> TitleReadinessAssessment:
        return self.score_sync(
            case_id=case_id,
            financial_context=financial_context,
            canonical_property=canonical_property,
            audit_payload=audit_payload,
            co_heirs=co_heirs,
            cure_events=cure_events,
        )

    def score_sync(
        self,
        *,
        case_id: str,
        financial_context: Optional[CaseFinancialContext],
        canonical_property: Optional[CanonicalProperty],
        audit_payload: AuditResultPayload,
        co_heirs: List[LegalHeirRecord],
        cure_events: Optional[List[CureEventRecord]] = None,
    ) -> TitleReadinessAssessment:
        del financial_context, canonical_property  # Purely driven by defects, cures & heir consensus

        discrepancy_by_id: Dict[str, DiscrepancyItem] = {
            d.discrepancy_id: d for d in audit_payload.discrepancies
        }
        cure_to_disc: Dict[str, Optional[str]] = {
            c.cure_id: c.discrepancy_id for c in audit_payload.cure_actions
        }

        cured_disc_ids: Set[str] = set()
        cured_cure_ids: Set[str] = set()
        for ev in cure_events or []:
            if ev.status_after not in (CureStatus.COMPLETED, CureStatus.WAIVED):
                continue
            target_disc_id = ev.discrepancy_id or cure_to_disc.get(ev.cure_id)
            target_disc = discrepancy_by_id.get(target_disc_id) if target_disc_id else None
            if (
                target_disc is not None
                and target_disc.resolution_track == ResolutionTrack.CIVIL_COURT_MATTER
                and not is_authority_resolution_evidence(ev.evidence_note)
            ):
                # Never allow checkbox auto-clearing of Civil Court matters without resolution evidence
                continue
            cured_cure_ids.add(ev.cure_id)
            if target_disc_id:
                cured_disc_ids.add(target_disc_id)

        active_discrepancies = [
            d for d in audit_payload.discrepancies if d.discrepancy_id not in cured_disc_ids
        ]

        # Co-heir consensus calculation
        living_heirs = [h for h in co_heirs if h.status != HeirStatus.DECEASED]
        unconsented_heirs = [h for h in living_heirs if not h.consent_obtained]
        objecting_heirs = [
            h
            for h in living_heirs
            if h.discussion_status == CoHeirDiscussionStatus.OBJECTION_RAISED
        ]

        heir_penalty = 0
        if living_heirs and unconsented_heirs:
            unconsented_ratio = len(unconsented_heirs) / len(living_heirs)
            heir_penalty = min(10, max(3, int(round(unconsented_ratio * 12))))
        if objecting_heirs:
            heir_penalty += 8

        # Compute overall and per-pillar penalties
        base_score = 96
        overall_raw = heir_penalty
        sale_raw = heir_penalty
        inherit_raw = heir_penalty
        pledge_raw = heir_penalty

        for d in active_discrepancies:
            w = _CATEGORY_PENALTIES.get(d.category, 10)
            overall_raw += w
            if d.category in _FAIR_SALE_CATEGORIES:
                sale_raw += w
            if d.category in _INHERITANCE_CATEGORIES:
                inherit_raw += w
            if d.category in _BANK_PLEDGE_CATEGORIES:
                pledge_raw += w

        overall_score = max(10, min(98, base_score - _apply_smooth_penalty(overall_raw)))
        sale_score = max(10, min(98, base_score - _apply_smooth_penalty(sale_raw)))
        inherit_score = max(10, min(98, base_score - _apply_smooth_penalty(inherit_raw)))
        pledge_score = max(10, min(98, base_score - _apply_smooth_penalty(pledge_raw)))

        has_court_suit = any(
            d.category == DiscrepancyCategory.RIVAL_OWNERSHIP_CLAIM_COURT
            or d.resolution_track == ResolutionTrack.CIVIL_COURT_MATTER
            for d in active_discrepancies
        )
        court_count = sum(
            1
            for d in active_discrepancies
            if d.resolution_track == ResolutionTrack.CIVIL_COURT_MATTER
        )
        has_rival_suit = any(
            d.category == DiscrepancyCategory.RIVAL_OWNERSHIP_CLAIM_COURT
            for d in active_discrepancies
        )
        has_critical_or_high = any(
            d.severity in (DiscrepancySeverity.CRITICAL, DiscrepancySeverity.HIGH)
            for d in active_discrepancies
        )
        has_authority_track = any(
            d.resolution_track
            in (
                ResolutionTrack.REVENUE_AUTHORITY_DECISION,
                ResolutionTrack.CIVIL_COURT_MATTER,
            )
            for d in active_discrepancies
        )

        if has_rival_suit or court_count >= 2:
            overall_status = ReadinessOverallStatus.AUTHORITY_ESCALATION_REQUIRED
            collateral_status = CollateralStatus.COLLATERAL_REJECT
        elif has_critical_or_high or unconsented_heirs or objecting_heirs:
            overall_status = ReadinessOverallStatus.BLOCKED_HOLD
            collateral_status = CollateralStatus.COLLATERAL_HOLD
        elif active_discrepancies:
            overall_status = ReadinessOverallStatus.ACTION_NEEDED
            collateral_status = (
                CollateralStatus.COLLATERAL_ELIGIBLE
                if overall_score >= 75
                else CollateralStatus.COLLATERAL_HOLD
            )
        else:
            overall_status = ReadinessOverallStatus.READY
            collateral_status = CollateralStatus.COLLATERAL_ELIGIBLE

        def _collect_pillar_details(
            cats: Set[DiscrepancyCategory],
        ) -> Tuple[List[str], List[str]]:
            blockers = [d.summary for d in active_discrepancies if d.category in cats]
            steps = [d.remediation_action for d in active_discrepancies if d.category in cats]
            if unconsented_heirs and cats.intersection(_INHERITANCE_CATEGORIES):
                names = ", ".join(h.name for h in unconsented_heirs)
                blockers.append(f"Pending formal consent from co-heir(s): {names}.")
                steps.append(
                    "Share EN/TA summary and obtain registered Partition/Release Deed or POA consent."
                )
            return blockers, steps

        sale_blockers, sale_steps = _collect_pillar_details(_FAIR_SALE_CATEGORIES)
        inherit_blockers, inherit_steps = _collect_pillar_details(_INHERITANCE_CATEGORIES)
        pledge_blockers, pledge_steps = _collect_pillar_details(_BANK_PLEDGE_CATEGORIES)

        # Dispute/delay risk & informal credit exposure
        credit_items = [
            d
            for d in active_discrepancies
            if d.category == DiscrepancyCategory.INFORMAL_CREDIT_PRESSURE
        ]
        informal_credit_note = (
            "; ".join(c.summary for c in credit_items) if credit_items else None
        )
        if has_rival_suit or court_count >= 2:
            risk_level = "CRITICAL_HIGH"
            top_track = ResolutionTrack.CIVIL_COURT_MATTER
            timeline_note = "Civil Court & Revenue proceedings typically span 12–36+ months; avoid transactions until decree/order."
        elif has_authority_track or len(active_discrepancies) >= 3:
            risk_level = "HIGH"
            top_track = (
                ResolutionTrack.CIVIL_COURT_MATTER
                if has_court_suit
                else ResolutionTrack.REVENUE_AUTHORITY_DECISION
                if has_authority_track
                else ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL
            )
            timeline_note = "Taluk survey, patta mutation, and multi-heir registration typically require 4–16 weeks."
        elif active_discrepancies:
            risk_level = "MEDIUM"
            top_track = ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL
            timeline_note = "Administrative/SRO cleanup typically takes 2–6 weeks."
        else:
            risk_level = "LOW"
            top_track = ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL
            timeline_note = "Title appears aligned across registers with no blocking delays detected."

        flags = [
            ReadinessFlag(
                code=d.category.value,
                severity=d.severity,
                resolution_track=d.resolution_track,
                detail=d.summary,
            )
            for d in active_discrepancies
        ]

        cure_checklist = [
            f"[{c.resolution_track.value}] {c.title}: {c.action_description}"
            for c in audit_payload.cure_actions
            if c.cure_id not in cured_cure_ids
        ] or [d.remediation_action for d in active_discrepancies]

        resolution_path = [d.remediation_action for d in active_discrepancies]

        return TitleReadinessAssessment(
            case_id=case_id,
            title_readiness_score=overall_score,
            overall_status=overall_status,
            collateral_status=collateral_status,
            fair_sale_readiness=PillarReadiness(
                score=sale_score,
                status=_pillar_status(sale_score, bool(sale_blockers), has_rival_suit),
                blocking_issues=sale_blockers,
                unlock_steps=sale_steps,
            ),
            inheritance_readiness=PillarReadiness(
                score=inherit_score,
                status=_pillar_status(inherit_score, bool(inherit_blockers), has_rival_suit),
                blocking_issues=inherit_blockers,
                unlock_steps=inherit_steps,
            ),
            bank_pledge_readiness=PillarReadiness(
                score=pledge_score,
                status=_pillar_status(pledge_score, bool(pledge_blockers), has_rival_suit),
                blocking_issues=pledge_blockers,
                unlock_steps=pledge_steps,
            ),
            dispute_delay_risk=DisputeDelayRisk(
                risk_level=risk_level,
                informal_credit_exposure_note=informal_credit_note,
                resolution_path_type=top_track,
                indicative_timeline_note=timeline_note,
            ),
            detected_flags=flags,
            cure_checklist=cure_checklist,
            resolution_path=resolution_path,
            authority_dossier_required=has_authority_track,
        )
