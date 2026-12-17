"""Native Pydantic v2 models for Landtitle AI.

All Gemini extraction models use native Python typing (`Optional[str]`, `Optional[float]`,
enums, and nested `BaseModel` classes) rather than JSON Schema `"type": ["string", "null"]`
arrays so Phase 2 can pass them directly into `google-genai`'s `response_schema`.

Temenos Collateral Bridge models use camelCase field names matching
`data/schemas/temenos_collateral_bridge.example.json`.
"""

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Core Enums (Aligned with data/schemas/*.json)
# ---------------------------------------------------------------------------


class DocumentType(str, Enum):
    SALE_DEED = "SALE_DEED"
    PATTA_CHITTA = "PATTA_CHITTA"
    VAO_ADANGAL = "VAO_ADANGAL"
    ENCUMBRANCE_CERTIFICATE = "ENCUMBRANCE_CERTIFICATE"
    FMB_SKETCH = "FMB_SKETCH"
    LEGAL_HEIR_CERT = "LEGAL_HEIR_CERT"


class CaseType(str, Enum):
    UNPARTITIONED_ESTATE = "UNPARTITIONED_ESTATE"
    BOUNDARY_DRIFT = "BOUNDARY_DRIFT"
    CLEAN_CONTROL = "CLEAN_CONTROL"


class LegalHeirStatus(str, Enum):
    LIVING_RESIDENT = "LIVING_RESIDENT"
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


class DiscrepancySeverity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class CollateralStatus(str, Enum):
    COLLATERAL_ELIGIBLE = "COLLATERAL_ELIGIBLE"
    COLLATERAL_HOLD = "COLLATERAL_HOLD"
    COLLATERAL_REJECT = "COLLATERAL_REJECT"


class TemenosCollateralDecision(str, Enum):
    ELIGIBLE = "ELIGIBLE"
    HOLD = "HOLD"
    REJECT = "REJECT"


class SiloSource(str, Enum):
    SRO_REGISTRATION = "SRO_REGISTRATION"
    TALUK_REVENUE = "TALUK_REVENUE"
    VAO_VILLAGE = "VAO_VILLAGE"
    SURVEY_FMB = "SURVEY_FMB"
    LEGAL_HEIRSHIP = "LEGAL_HEIRSHIP"


class CaseStatus(str, Enum):
    CREATED = "CREATED"
    EXTRACTED = "EXTRACTED"
    AUDITED = "AUDITED"
    CURE_IN_PROGRESS = "CURE_IN_PROGRESS"
    ELIGIBLE = "ELIGIBLE"
    HOLD = "HOLD"
    REJECT = "REJECT"


class CureStatus(str, Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    WAIVED = "WAIVED"


# ---------------------------------------------------------------------------
# Agent 1: Gemini Document Extraction Models (google-genai response_schema ready)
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
    """Structured extraction output contract for Agent 1."""

    source_file: str
    document_type: DocumentType
    language_detected: List[str] = Field(default_factory=list)
    extracted_fields: ExtractedFields
    anomalies_observed: List[str] = Field(default_factory=list)
    extraction_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


# ---------------------------------------------------------------------------
# Case Context, Silos & Title Lineage Models
# ---------------------------------------------------------------------------


class Jurisdiction(BaseModel):
    state: str
    district: str
    taluk: str
    village: str
    sro: str


class LoanApplicationContext(BaseModel):
    applicant_name: str
    requested_loan_inr: float
    loan_purpose: str
    temenos_product_code: str


class CanonicalProperty(BaseModel):
    old_survey_number: Optional[str] = None
    survey_number: str
    patta_number: Optional[str] = None
    extent_acres: float
    deed_extent_acres: Optional[float] = None
    extent_hectares: Optional[float] = None
    boundaries: BoundariesNSEW


class LegalHeir(BaseModel):
    name: str
    relationship: str
    status: LegalHeirStatus
    consent_obtained: bool
    notes: Optional[str] = None


class SiloRecord(BaseModel):
    """Normalized view of a single document within its institutional silo."""

    silo: SiloSource
    source_file: str
    document_type: DocumentType
    issue_date: Optional[str] = None
    document_number: Optional[str] = None
    patta_number: Optional[str] = None
    survey_numbers: List[str] = Field(default_factory=list)
    old_survey_numbers: List[str] = Field(default_factory=list)
    resurvey_numbers: List[str] = Field(default_factory=list)
    extent_acres: Optional[float] = None
    extent_hectares: Optional[float] = None
    recorded_owners: List[str] = Field(default_factory=list)
    boundaries: Optional[BoundariesNSEW] = None
    encumbrances: List[EncumbranceEntry] = Field(default_factory=list)
    margin_notes: List[str] = Field(default_factory=list)
    anomalies: List[str] = Field(default_factory=list)


class NormalizedSiloBundle(BaseModel):
    """Output of Agent 2: normalized multi-silo records & entity name mappings."""

    case_id: str
    silo_records: List[SiloRecord] = Field(default_factory=list)
    canonical_name_clusters: Dict[str, List[str]] = Field(default_factory=dict)
    survey_number_links: Dict[str, List[str]] = Field(default_factory=dict)


class TitleLineageNode(BaseModel):
    node_id: str
    event_date: Optional[str] = None
    event_type: str
    label: str
    source_file: Optional[str] = None
    parties: List[str] = Field(default_factory=list)
    is_registered: bool = True
    risk_flag: Optional[str] = None


class TitleLineageEdge(BaseModel):
    source_node_id: str
    target_node_id: str
    relation: str
    verified: bool = True


class TitleLineageGraph(BaseModel):
    """Output of Agent 3: chronological chain of title & heirship status."""

    case_id: str
    nodes: List[TitleLineageNode] = Field(default_factory=list)
    edges: List[TitleLineageEdge] = Field(default_factory=list)
    legal_heirs: List[LegalHeir] = Field(default_factory=list)
    patta_mutated: Optional[bool] = None
    consent_coverage_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    missing_links: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Discrepancy & Cure Models
# ---------------------------------------------------------------------------


class DiscrepancyItem(BaseModel):
    discrepancy_id: str
    category: DiscrepancyCategory
    severity: DiscrepancySeverity
    summary: str
    conflicting_sources: List[str] = Field(default_factory=list)
    remediation_action: str
    legal_pattern_ref: Optional[str] = None


class CureAction(BaseModel):
    cure_id: str
    discrepancy_id: Optional[str] = None
    title: str
    action_description: str
    required_artifact: Optional[str] = None
    status: CureStatus = CureStatus.PENDING
    score_impact: int = 0
    blocking: bool = True


class CureEventCreate(BaseModel):
    cure_id: str
    discrepancy_id: Optional[str] = None
    action: str = Field(..., min_length=1)
    status_after: CureStatus = CureStatus.COMPLETED
    actor: str = "Underwriter"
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


# ---------------------------------------------------------------------------
# Temenos Collateral Bridge Models (camelCase matching example JSON)
# ---------------------------------------------------------------------------


class TemenosCollateralAssessment(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    collateralId: str
    collateralType: str
    collateralStatus: CollateralStatus
    bankabilityScore: int = Field(..., ge=0, le=100)
    riskTier: str
    eligibleLtvPercent: float = Field(..., ge=0.0, le=100.0)
    evaluatedExtentAcres: float
    deedExtentAcres: Optional[float] = None
    valuationHoldReason: Optional[str] = None


class TemenosDiscrepancyFlag(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    code: str
    severity: DiscrepancySeverity
    detail: str


class TemenosCollateralBridgePayload(BaseModel):
    """camelCase payload exported to Temenos Transact / Origination Collateral Management."""

    model_config = ConfigDict(populate_by_name=True)

    bridgeVersion: str = "1.0.0"
    targetSystem: str = "Temenos Transact / Origination Collateral Management"
    caseReference: str
    loanApplicationId: str
    collateralAssessment: TemenosCollateralAssessment
    detectedDiscrepancyFlags: List[TemenosDiscrepancyFlag] = Field(default_factory=list)
    collateralCureChecklist: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Case Lifecycle, Documents & Audit API Models
# ---------------------------------------------------------------------------


class CaseDocumentRecord(BaseModel):
    id: Optional[int] = None
    case_id: str
    filename: str
    file_path: Optional[str] = None
    static_url: Optional[str] = None
    file_sha256: str
    document_type: Optional[DocumentType] = None
    extraction: Optional[GeminiLandDocumentExtraction] = None
    cache_hit: bool = False
    created_at: str


class AuditResultPayload(BaseModel):
    audit_id: str
    case_id: str
    pipeline_mode: str = "PHASE_1_STUB"
    collateral_status: CollateralStatus
    bankability_score: int = Field(..., ge=0, le=100)
    discrepancy_count: int = Field(..., ge=0)
    language_detected: List[str] = Field(default_factory=list)
    silo_records: List[SiloRecord] = Field(default_factory=list)
    lineage_graph: Optional[TitleLineageGraph] = None
    discrepancies: List[DiscrepancyItem] = Field(default_factory=list)
    cure_actions: List[CureAction] = Field(default_factory=list)
    temenos_bridge: TemenosCollateralBridgePayload
    created_at: str


class CaseCreateRequest(BaseModel):
    bundle_id: Optional[str] = None
    case_name: Optional[str] = None
    case_type: Optional[CaseType] = None
    jurisdiction: Optional[Jurisdiction] = None
    loan_application_context: Optional[LoanApplicationContext] = None
    canonical_property: Optional[CanonicalProperty] = None


class CaseSummary(BaseModel):
    case_id: str
    bundle_id: Optional[str] = None
    case_name: str
    case_type: Optional[CaseType] = None
    status: CaseStatus
    document_count: int = 0
    latest_score: Optional[int] = None
    latest_collateral_status: Optional[CollateralStatus] = None
    created_at: str
    updated_at: str


class CaseDetail(BaseModel):
    case_id: str
    bundle_id: Optional[str] = None
    case_name: str
    case_type: Optional[CaseType] = None
    status: CaseStatus
    jurisdiction: Optional[Jurisdiction] = None
    loan_application_context: Optional[LoanApplicationContext] = None
    canonical_property: Optional[CanonicalProperty] = None
    language_detected: List[str] = Field(default_factory=list)
    documents: List[CaseDocumentRecord] = Field(default_factory=list)
    latest_audit: Optional[AuditResultPayload] = None
    cure_events: List[CureEventRecord] = Field(default_factory=list)
    created_at: str
    updated_at: str


class BundleSummary(BaseModel):
    bundle_id: str
    case_name: str
    case_type: Optional[CaseType] = None
    jurisdiction: Optional[Jurisdiction] = None
    document_files: List[str] = Field(default_factory=list)
    has_ground_truth: bool = False
    ground_truth_summary: Optional[Dict[str, Any]] = None
