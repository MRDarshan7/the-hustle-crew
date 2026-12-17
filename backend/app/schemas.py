"""Native Pydantic v2 models for Landtitle AI (Phase 1.5 — PS1 Alignment).

All Gemini extraction models use native Python typing (`Optional[str]`, `Optional[float]`,
enums, and nested `BaseModel` classes) rather than JSON Schema `"type": ["string", "null"]`
arrays so Phase 2 can pass them directly into `google-genai`'s `response_schema`.
"""

from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Core Enums (Aligned with data/schemas/*.json & Bundles A-D)
# ---------------------------------------------------------------------------


class DocumentType(str, Enum):
    """Extraction document types aligned with gemini_document_extraction.schema.json."""

    SALE_DEED = "SALE_DEED"
    PATTA_CHITTA = "PATTA_CHITTA"
    VAO_ADANGAL = "VAO_ADANGAL"
    ENCUMBRANCE_CERTIFICATE = "ENCUMBRANCE_CERTIFICATE"
    FMB_SKETCH = "FMB_SKETCH"
    LEGAL_HEIR_CERT = "LEGAL_HEIR_CERT"
    FAMILY_KOORCHIT = "FAMILY_KOORCHIT"
    PRIVATE_SALE_MEMO = "PRIVATE_SALE_MEMO"
    DEATH_CERTIFICATE = "DEATH_CERTIFICATE"
    MONEYLENDER_NOTICE = "MONEYLENDER_NOTICE"
    LAWYER_NOTICE = "LAWYER_NOTICE"
    CIVIL_SUIT_SUMMONS = "CIVIL_SUIT_SUMMONS"


class BundleDocType(str, Enum):
    """Bundle/file doc_type enum aligned with all 4 ground_truth.json files."""

    SALE_DEED = "SALE_DEED"
    PATTA_CHITTA = "PATTA_CHITTA"
    VAO_ADANGAL = "VAO_ADANGAL"
    ENCUMBRANCE_CERTIFICATE = "ENCUMBRANCE_CERTIFICATE"
    FMB_SKETCH = "FMB_SKETCH"
    LEGAL_HEIR_CERT = "LEGAL_HEIR_CERT"
    UNREGISTERED_KOORCHIT = "UNREGISTERED_KOORCHIT"
    LAWYER_SCRUTINY_SLIP = "LAWYER_SCRUTINY_SLIP"
    LAWYER_SCRUTINY_NOTE = "LAWYER_SCRUTINY_NOTE"
    UNREGISTERED_CHAIN_MEMO = "UNREGISTERED_CHAIN_MEMO"
    DEATH_AND_MONEYLENDER_NOTICE = "DEATH_AND_MONEYLENDER_NOTICE"
    DEATH_CERT_AND_PRIVATE_NOTICE = "DEATH_CERT_AND_PRIVATE_NOTICE"
    LAWYER_NOTICE_AND_CIVIL_SUIT = "LAWYER_NOTICE_AND_CIVIL_SUIT"


class CaseType(str, Enum):
    UNPARTITIONED_ESTATE = "UNPARTITIONED_ESTATE"
    BOUNDARY_DRIFT = "BOUNDARY_DRIFT"
    CLEAN_CONTROL = "CLEAN_CONTROL"
    HEAVILY_ENTANGLED_DISPUTED = "HEAVILY_ENTANGLED_DISPUTED"


class HeirStatus(str, Enum):
    LIVING_RESIDENT = "LIVING_RESIDENT"
    LIVING_ABSENT_DOMESTIC = "LIVING_ABSENT_DOMESTIC"
    LIVING_ABSENT_OVERSEAS = "LIVING_ABSENT_OVERSEAS"
    DECEASED = "DECEASED"
    SOLE_OWNER = "SOLE_OWNER"


class DiscrepancyCategory(str, Enum):
    UNMUTATED_DECEASED_PATTADAR = "UNMUTATED_DECEASED_PATTADAR"
    AREA_EXTENT_DRIFT = "AREA_EXTENT_DRIFT"
    NAME_SPELLING_MISMATCH = "NAME_SPELLING_MISMATCH"
    ABSENT_CO_HEIR_UNPARTITIONED = "ABSENT_CO_HEIR_UNPARTITIONED"
    UNRELEASED_MORTGAGE_ENCUMBRANCE = "UNRELEASED_MORTGAGE_ENCUMBRANCE"
    SURVEY_RESURVEY_CORRELATION_GAP = "SURVEY_RESURVEY_CORRELATION_GAP"
    BOUNDARY_NEIGHBOR_CONFLICT = "BOUNDARY_NEIGHBOR_CONFLICT"
    UNREGISTERED_CHAIN_TRANSFER = "UNREGISTERED_CHAIN_TRANSFER"
    UNAUTHORIZED_GPA_OR_PARTIAL_SALE = "UNAUTHORIZED_GPA_OR_PARTIAL_SALE"
    INFORMAL_CREDIT_PRESSURE = "INFORMAL_CREDIT_PRESSURE"
    RIVAL_OWNERSHIP_CLAIM_COURT = "RIVAL_OWNERSHIP_CLAIM_COURT"
    MISSING_HEIR_BRANCH = "MISSING_HEIR_BRANCH"


class DiscrepancySeverity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ResolutionTrack(str, Enum):
    ADMINISTRATIVE_OR_CONSENSUAL = "ADMINISTRATIVE_OR_CONSENSUAL"
    REVENUE_AUTHORITY_DECISION = "REVENUE_AUTHORITY_DECISION"
    CIVIL_COURT_MATTER = "CIVIL_COURT_MATTER"


class SiloType(str, Enum):
    VILLAGE_ACCOUNTANT = "VILLAGE_ACCOUNTANT"
    TALUK_OFFICE = "TALUK_OFFICE"
    DOCUMENT_WRITER_SUBREGISTRAR = "DOCUMENT_WRITER_SUBREGISTRAR"
    FAMILY_LAWYER = "FAMILY_LAWYER"


class CollateralStatus(str, Enum):
    COLLATERAL_ELIGIBLE = "COLLATERAL_ELIGIBLE"
    COLLATERAL_HOLD = "COLLATERAL_HOLD"
    COLLATERAL_REJECT = "COLLATERAL_REJECT"


class CaseStatus(str, Enum):
    CREATED = "CREATED"
    EXTRACTED = "EXTRACTED"
    AUDITED = "AUDITED"
    CURE_IN_PROGRESS = "CURE_IN_PROGRESS"
    READY = "READY"
    HOLD = "HOLD"
    ESCALATED = "ESCALATED"


class CureStatus(str, Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    WAIVED = "WAIVED"


class CoHeirDiscussionStatus(str, Enum):
    NOT_CONTACTED = "NOT_CONTACTED"
    BRIEF_SHARED = "BRIEF_SHARED"
    QUESTIONS_RAISED = "QUESTIONS_RAISED"
    CONSENTED = "CONSENTED"
    OBJECTION_RAISED = "OBJECTION_RAISED"


class TitleLineageEdgeType(str, Enum):
    REGISTERED_TRANSFER = "REGISTERED_TRANSFER"
    INFORMAL_ORAL_TRANSFER = "INFORMAL_ORAL_TRANSFER"
    INHERITANCE_PENDING_MUTATION = "INHERITANCE_PENDING_MUTATION"
    MORTGAGE_ENCUMBRANCE = "MORTGAGE_ENCUMBRANCE"
    GPA_AUTHORIZATION = "GPA_AUTHORIZATION"
    DISPUTED_SPLIT = "DISPUTED_SPLIT"


class ReadinessOverallStatus(str, Enum):
    READY = "READY"
    ACTION_NEEDED = "ACTION_NEEDED"
    BLOCKED_HOLD = "BLOCKED_HOLD"
    AUTHORITY_ESCALATION_REQUIRED = "AUTHORITY_ESCALATION_REQUIRED"


# ---------------------------------------------------------------------------
# Agent 1: Gemini Document Extraction & Plain-Language Family Reader Models
# ---------------------------------------------------------------------------


class ExtractedExtent(BaseModel):
    raw_text: Optional[str] = None
    acres: Optional[float] = None
    hectares: Optional[float] = None


class ExtractedParty(BaseModel):
    role: str
    name: str
    father_or_spouse_name: Optional[str] = None
    status_note: Optional[str] = None


class BoundariesNSEW(BaseModel):
    north: Optional[str] = None
    south: Optional[str] = None
    east: Optional[str] = None
    west: Optional[str] = None


class EncumbranceEntry(BaseModel):
    doc_no_year: str
    nature: str
    executant: str
    claimant: str
    amount_inr: Optional[float] = None
    discharge_recorded: bool


class ExtractedFields(BaseModel):
    document_number: Optional[str] = None
    registration_date: Optional[str] = None
    sro_name: Optional[str] = None
    patta_number: Optional[str] = None
    survey_numbers: List[str] = Field(default_factory=list)
    old_survey_numbers: List[str] = Field(default_factory=list)
    resurvey_numbers: List[str] = Field(default_factory=list)
    extent: Optional[ExtractedExtent] = None
    parties: List[ExtractedParty] = Field(default_factory=list)
    boundaries_nsew: Optional[BoundariesNSEW] = None
    encumbrance_entries: List[EncumbranceEntry] = Field(default_factory=list)
    handwritten_margin_notes: List[str] = Field(default_factory=list)


class GeminiLandDocumentExtraction(BaseModel):
    """Structured extraction output contract for Agent 1 (google-genai response_schema ready)."""

    source_file: str
    document_type: DocumentType
    language_detected: List[str] = Field(default_factory=list)
    extracted_fields: ExtractedFields
    anomalies_observed: List[str] = Field(default_factory=list)
    extraction_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class KeyTermExplanation(BaseModel):
    term: str
    explanation_en: str
    explanation_ta: Optional[str] = None


class FamilyDocumentSummary(BaseModel):
    """Plain-language EN/TA reader output for families and co-heirs."""

    document_purpose_en: str
    document_purpose_ta: str
    plain_summary_en: str
    plain_summary_ta: str
    key_terms_explained: List[KeyTermExplanation] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Property Context, 4-Holder Silos, Register Comparison & Title Lineage
# ---------------------------------------------------------------------------


class Jurisdiction(BaseModel):
    state: str
    district: str
    taluk: str
    village: str
    sro: str


class CaseFinancialContext(BaseModel):
    model_config = ConfigDict(extra="ignore")

    applicant_name: str
    requested_loan_inr: Optional[float] = None
    loan_purpose: Optional[str] = None
    product_code: Optional[str] = None


class CanonicalProperty(BaseModel):
    model_config = ConfigDict(extra="ignore")

    old_survey_number: Optional[str] = None
    survey_number: str
    patta_number: Optional[str] = None
    extent_acres: float
    deed_extent_acres: Optional[float] = None
    adangal_extent_acres: Optional[float] = None
    extent_hectares: Optional[float] = None
    boundaries: BoundariesNSEW


class SiloCompleteness(BaseModel):
    """Completeness tracking for one of the 4 land-record holder silos."""

    silo: SiloType
    present_files: List[str] = Field(default_factory=list)
    missing_expected_docs: List[str] = Field(default_factory=list)
    completeness_status: str = "MISSING"


class RegisterComparisonRow(BaseModel):
    """Single document row inside the cross-register comparison matrix."""

    source_alias: str
    display_label: str
    silo: SiloType
    document_type: str
    owner_name: Optional[str] = None
    survey_number: Optional[str] = None
    extent_acres: Optional[float] = None
    boundary_north: Optional[str] = None
    boundary_south: Optional[str] = None
    boundary_east: Optional[str] = None
    boundary_west: Optional[str] = None
    encumbrance_or_mutation_note: Optional[str] = None
    is_consistent: bool = True


class RegisterComparisonMatrix(BaseModel):
    """Side-by-side comparison of names, survey numbers, extents, and boundaries."""

    case_id: str
    rows: List[RegisterComparisonRow] = Field(default_factory=list)
    consistent_fields: List[str] = Field(default_factory=list)
    conflicting_fields: List[str] = Field(default_factory=list)
    summary_note: Optional[str] = None


class LegalHeirRecord(BaseModel):
    heir_id: str
    case_id: Optional[str] = None
    name: str
    relationship: str
    status: HeirStatus
    consent_obtained: bool = False
    discussion_status: CoHeirDiscussionStatus = CoHeirDiscussionStatus.NOT_CONTACTED
    estimated_share_label: Optional[str] = None
    preferred_language: str = "ta"
    discussion_summary_en: Optional[str] = None
    discussion_summary_ta: Optional[str] = None
    notes: Optional[str] = None
    updated_at: Optional[str] = None


class CoHeirDiscussionUpdate(BaseModel):
    consent_obtained: Optional[bool] = None
    discussion_status: Optional[CoHeirDiscussionStatus] = None
    estimated_share_label: Optional[str] = None
    preferred_language: Optional[str] = None
    discussion_summary_en: Optional[str] = None
    discussion_summary_ta: Optional[str] = None
    notes: Optional[str] = None


class CoHeirCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    relationship: str = Field(..., min_length=1)
    status: HeirStatus
    estimated_share_label: Optional[str] = None
    preferred_language: Literal["en", "ta"] = "ta"
    notes: Optional[str] = None


class CoHeirCreateResponse(BaseModel):
    heir: LegalHeirRecord
    readiness: Optional["TitleReadinessAssessment"] = None


class TitleLineageNode(BaseModel):
    node_id: str
    event_date: Optional[str] = None
    event_type: str
    label: str
    source_alias: Optional[str] = None
    parties: List[str] = Field(default_factory=list)
    is_registered: bool = True
    risk_flag: Optional[str] = None


class TitleLineageEdge(BaseModel):
    source_node_id: str
    target_node_id: str
    edge_type: TitleLineageEdgeType
    relation: str
    verified: bool = True
    source_alias: Optional[str] = None


class TitleLineageGraph(BaseModel):
    """Chronological hand-to-hand & deceased-parent lineage and heirship graph."""

    case_id: str
    nodes: List[TitleLineageNode] = Field(default_factory=list)
    edges: List[TitleLineageEdge] = Field(default_factory=list)
    legal_heirs: List[LegalHeirRecord] = Field(default_factory=list)
    patta_mutated: Optional[bool] = None
    years_unmutated: Optional[int] = None
    consent_coverage_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    missing_links: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Discrepancies, Cures, 3-Pillar Title Readiness & Petitions
# ---------------------------------------------------------------------------


class DiscrepancyItem(BaseModel):
    discrepancy_id: str
    category: DiscrepancyCategory
    severity: DiscrepancySeverity
    resolution_track: ResolutionTrack = ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL
    summary: str
    conflicting_sources: List[str] = Field(default_factory=list)
    remediation_action: str
    legal_pattern_ref: Optional[str] = None


class CureAction(BaseModel):
    cure_id: str
    discrepancy_id: Optional[str] = None
    title: str
    action_description: str
    resolution_track: ResolutionTrack = ResolutionTrack.ADMINISTRATIVE_OR_CONSENSUAL
    required_artifact: Optional[str] = None
    status: CureStatus = CureStatus.PENDING
    score_impact: int = 0
    blocking: bool = True


class CureEventCreate(BaseModel):
    cure_id: str
    discrepancy_id: Optional[str] = None
    action: str = Field(..., min_length=1)
    status_after: CureStatus = CureStatus.COMPLETED
    actor: str = "Family / Applicant"
    evidence_note: Optional[str] = None


class CureEventRecord(BaseModel):
    event_id: str
    case_id: str
    cure_id: str
    discrepancy_id: Optional[str] = None
    action: str
    status_after: CureStatus
    actor: str
    evidence_note: Optional[str] = None
    created_at: str


class PillarReadiness(BaseModel):
    score: int = Field(..., ge=0, le=100)
    status: str
    blocking_issues: List[str] = Field(default_factory=list)
    unlock_steps: List[str] = Field(default_factory=list)


class DisputeDelayRisk(BaseModel):
    risk_level: str
    informal_credit_exposure_note: Optional[str] = None
    resolution_path_type: ResolutionTrack
    indicative_timeline_note: Optional[str] = None


class ReadinessFlag(BaseModel):
    code: str
    severity: DiscrepancySeverity
    resolution_track: ResolutionTrack
    detail: str


class TitleReadinessAssessment(BaseModel):
    """3-pillar PS1 title readiness assessment (Fair Sale, Inheritance, Bank Pledge)."""

    case_id: str
    title_readiness_score: int = Field(..., ge=0, le=100)
    overall_status: ReadinessOverallStatus
    collateral_status: CollateralStatus
    fair_sale_readiness: PillarReadiness
    inheritance_readiness: PillarReadiness
    bank_pledge_readiness: PillarReadiness
    dispute_delay_risk: DisputeDelayRisk
    detected_flags: List[ReadinessFlag] = Field(default_factory=list)
    cure_checklist: List[str] = Field(default_factory=list)
    resolution_path: List[str] = Field(default_factory=list)
    authority_dossier_required: bool = False
    legal_disclaimer: str = (
        "Landtitle AI organizes documents and drafts structured briefs/dossiers for "
        "Revenue Authorities and Civil Courts. It does not adjudicate ownership."
    )


class CaseArtifactRecord(BaseModel):
    artifact_id: str
    case_id: str
    artifact_type: str
    title: str
    language: str = "en"
    content_markdown: str
    created_at: str


# ---------------------------------------------------------------------------
# Case Lifecycle, Documents, Bundles & Audit API Models
# ---------------------------------------------------------------------------


class CaseDocumentRecord(BaseModel):
    id: Optional[int] = None
    case_id: str
    filename: str
    neutral_alias: str
    display_label: str
    silo: Optional[SiloType] = None
    file_path: Optional[str] = None
    static_url: Optional[str] = None
    sha256: str
    document_type: Optional[str] = None
    extraction: Optional[GeminiLandDocumentExtraction] = None
    family_summary: Optional[FamilyDocumentSummary] = None
    cache_hit: bool = False
    created_at: str


class AuditResultPayload(BaseModel):
    audit_id: str
    case_id: str
    pipeline_mode: str = "LIVE_5_AGENT"
    discrepancy_count: int = Field(..., ge=0)
    language_detected: List[str] = Field(default_factory=list)
    silo_completeness: List[SiloCompleteness] = Field(default_factory=list)
    register_matrix: Optional[RegisterComparisonMatrix] = None
    lineage_graph: Optional[TitleLineageGraph] = None
    discrepancies: List[DiscrepancyItem] = Field(default_factory=list)
    cure_actions: List[CureAction] = Field(default_factory=list)
    provider_trace: Dict[str, Any] = Field(default_factory=dict)
    created_at: str


class CaseCreateRequest(BaseModel):
    bundle_id: Optional[str] = None
    case_name: Optional[str] = None
    case_type: Optional[CaseType] = None
    jurisdiction: Optional[Jurisdiction] = None
    financial_context: Optional[CaseFinancialContext] = None
    canonical_property: Optional[CanonicalProperty] = None


class CaseSummary(BaseModel):
    case_id: str
    bundle_id: Optional[str] = None
    case_name: str
    case_type: Optional[CaseType] = None
    status: CaseStatus
    document_count: int = 0
    latest_score: Optional[int] = None
    latest_overall_status: Optional[ReadinessOverallStatus] = None
    created_at: str
    updated_at: str


class CaseDetail(BaseModel):
    case_id: str
    bundle_id: Optional[str] = None
    case_name: str
    case_type: Optional[CaseType] = None
    status: CaseStatus
    jurisdiction: Optional[Jurisdiction] = None
    financial_context: Optional[CaseFinancialContext] = None
    canonical_property: Optional[CanonicalProperty] = None
    language_detected: List[str] = Field(default_factory=list)
    documents: List[CaseDocumentRecord] = Field(default_factory=list)
    co_heirs: List[LegalHeirRecord] = Field(default_factory=list)
    latest_audit: Optional[AuditResultPayload] = None
    latest_readiness: Optional[TitleReadinessAssessment] = None
    cure_events: List[CureEventRecord] = Field(default_factory=list)
    created_at: str
    updated_at: str


class BundleDocumentSummary(BaseModel):
    neutral_alias: str
    display_label: str
    silo: Optional[SiloType] = None
    doc_type: Optional[BundleDocType] = None
    static_url: str


class BundleSummary(BaseModel):
    bundle_id: str
    display_name: str
    jurisdiction: Optional[Jurisdiction] = None
    document_count: int = 0
    documents: List[BundleDocumentSummary] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Ground-Truth Contract Validation Models (for test suite verification)
# ---------------------------------------------------------------------------


class GroundTruthDocumentEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    filename: str
    doc_type: BundleDocType
    holder_silo: Optional[SiloType] = None
    issue_date: str
    key_claims: Dict[str, Any] = Field(default_factory=dict)


class GroundTruthHeirEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    relationship: str
    status: HeirStatus
    consent_obtained: bool
    notes: Optional[str] = None


class GroundTruthDiscrepancyEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    discrepancy_id: str
    category: DiscrepancyCategory
    severity: DiscrepancySeverity
    resolution_track: Optional[ResolutionTrack] = None
    summary: str
    conflicting_sources: List[str] = Field(default_factory=list)
    remediation_action: str


class GroundTruthReadinessSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    overall_status: str
    fair_sale_readiness: str
    inheritance_readiness: str
    bank_pledge_readiness: str
    dispute_delay_risk: str
    resolution_path: List[str] = Field(default_factory=list)


class GroundTruthExpectedOutcome(BaseModel):
    model_config = ConfigDict(extra="ignore")

    discrepancy_count: int = Field(..., ge=0)
    collateral_status: CollateralStatus
    bankability_score: int = Field(..., ge=0, le=100)


class BundleGroundTruthValidation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    bundle_id: str
    case_name: str
    case_type: CaseType
    language_detected: List[str] = Field(default_factory=list)
    jurisdiction: Jurisdiction
    canonical_property: CanonicalProperty
    legal_heirs: List[GroundTruthHeirEntry] = Field(default_factory=list)
    documents: List[GroundTruthDocumentEntry] = Field(default_factory=list)
    discrepancies: List[GroundTruthDiscrepancyEntry] = Field(default_factory=list)
    readiness_assessment: Optional[GroundTruthReadinessSummary] = None
    expected_outcome: GroundTruthExpectedOutcome
