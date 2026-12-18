"""Strict Pydantic v2 request/response contracts for the versioned /api/v1 Partner API."""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class AssessmentPurpose(str, Enum):
    ALL = "all"
    BANK_PLEDGE = "bank_pledge"
    FAIR_SALE = "fair_sale"
    PROPER_INHERITANCE = "proper_inheritance"


class AssessmentStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class WorkflowHint(str, Enum):
    PROCEED_TO_LEGAL_OPINION = "PROCEED_TO_LEGAL_OPINION"
    HOLD_FOR_CURES = "HOLD_FOR_CURES"
    REFER_TO_COUNSEL = "REFER_TO_COUNSEL"


class ErrorResponse(BaseModel):
    detail: str


class AssessmentSubmitResponse(BaseModel):
    assessment_id: str
    case_id: str
    reference_id: Optional[str] = None
    purpose: AssessmentPurpose
    status: AssessmentStatus
    replayed: bool = False
    status_url: str
    report_url: str
    manifest_url: str
    created_at: str


class AssessmentStatusResponse(BaseModel):
    assessment_id: str
    case_id: str
    reference_id: Optional[str] = None
    purpose: AssessmentPurpose
    status: AssessmentStatus
    progress_stage: Optional[str] = None
    cache_hit: bool = False
    error_message: Optional[str] = None
    created_at: str
    updated_at: str


class AssessmentListItem(BaseModel):
    assessment_id: str
    case_id: str
    reference_id: Optional[str] = None
    purpose: AssessmentPurpose
    status: AssessmentStatus
    progress_stage: Optional[str] = None
    cache_hit: bool = False
    created_at: str
    updated_at: str


class AssessmentListResponse(BaseModel):
    items: List[AssessmentListItem] = Field(default_factory=list)
    count: int = Field(..., ge=0)


class PillarSummary(BaseModel):
    score: int = Field(..., ge=0, le=100)
    status: str
    blocking_issues: List[str] = Field(default_factory=list)
    unlock_steps: List[str] = Field(default_factory=list)


class DisputeDelaySummary(BaseModel):
    risk_level: str
    resolution_path_type: str
    indicative_timeline_note: Optional[str] = None
    informal_credit_exposure_note: Optional[str] = None


class FindingSummary(BaseModel):
    discrepancy_id: str
    category: str
    severity: str
    resolution_track: str
    summary: str
    conflicting_sources: List[str] = Field(default_factory=list)
    remediation_action: str


class LineageSummary(BaseModel):
    node_count: int = Field(..., ge=0)
    edge_count: int = Field(..., ge=0)
    co_heir_count: int = Field(..., ge=0)
    patta_mutated: Optional[bool] = None
    years_unmutated: Optional[int] = None
    consent_coverage_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    missing_links: List[str] = Field(default_factory=list)


class SecuritySummary(BaseModel):
    storage_encryption: str
    all_files_encrypted: bool
    pqc_signing_ready: bool
    document_sha256s: List[str] = Field(default_factory=list)


class AssessmentReportResponse(BaseModel):
    assessment_id: str
    case_id: str
    reference_id: Optional[str] = None
    purpose: AssessmentPurpose
    overall_score: int = Field(..., ge=0, le=100)
    overall_status: str
    collateral_status: str
    workflow_hint: WorkflowHint
    focus_pillar: PillarSummary
    fair_sale: PillarSummary
    inheritance: PillarSummary
    bank_pledge: PillarSummary
    dispute_delay_risk: DisputeDelaySummary
    findings: List[FindingSummary] = Field(default_factory=list)
    lineage: LineageSummary
    cure_checklist: List[str] = Field(default_factory=list)
    resolution_path: List[str] = Field(default_factory=list)
    authority_dossier_required: bool
    language_detected: List[str] = Field(default_factory=list)
    document_count: int = Field(..., ge=0)
    security: SecuritySummary
    cache_hit: bool = False
    advisory_notice: str = (
        "Evidence-preparation and advisory readiness output only; does not certify or "
        "adjudicate legal title. Formal decisions rest with Revenue Authorities and Civil Courts."
    )
    generated_at: str


class SigningKeyResponse(BaseModel):
    algorithm: str
    context: str
    key_id: str
    public_key_b64: str
    enabled: bool
