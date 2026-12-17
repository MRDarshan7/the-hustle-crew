export type ViewTab = "cases" | "locker" | "lineage" | "readiness";

export type DocumentType =
  | "SALE_DEED"
  | "PATTA_CHITTA"
  | "VAO_ADANGAL"
  | "ENCUMBRANCE_CERTIFICATE"
  | "FMB_SKETCH"
  | "LEGAL_HEIR_CERT"
  | "FAMILY_KOORCHIT"
  | "PRIVATE_SALE_MEMO"
  | "DEATH_CERTIFICATE"
  | "MONEYLENDER_NOTICE"
  | "LAWYER_NOTICE"
  | "CIVIL_SUIT_SUMMONS";

export type SiloType =
  | "VILLAGE_ACCOUNTANT"
  | "TALUK_OFFICE"
  | "DOCUMENT_WRITER_SUBREGISTRAR"
  | "FAMILY_LAWYER";

export type HeirStatus =
  | "LIVING_RESIDENT"
  | "LIVING_ABSENT_DOMESTIC"
  | "LIVING_ABSENT_OVERSEAS"
  | "DECEASED"
  | "SOLE_OWNER";

export type CoHeirDiscussionStatus =
  | "NOT_CONTACTED"
  | "BRIEF_SHARED"
  | "QUESTIONS_RAISED"
  | "CONSENTED"
  | "OBJECTION_RAISED";

export type DiscrepancyCategory =
  | "UNMUTATED_DECEASED_PATTADAR"
  | "AREA_EXTENT_DRIFT"
  | "NAME_SPELLING_MISMATCH"
  | "ABSENT_CO_HEIR_UNPARTITIONED"
  | "UNRELEASED_MORTGAGE_ENCUMBRANCE"
  | "SURVEY_RESURVEY_CORRELATION_GAP"
  | "BOUNDARY_NEIGHBOR_CONFLICT"
  | "UNREGISTERED_CHAIN_TRANSFER"
  | "UNAUTHORIZED_GPA_OR_PARTIAL_SALE"
  | "INFORMAL_CREDIT_PRESSURE"
  | "RIVAL_OWNERSHIP_CLAIM_COURT"
  | "MISSING_HEIR_BRANCH";

export type DiscrepancySeverity = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";

export type ResolutionTrack =
  | "ADMINISTRATIVE_OR_CONSENSUAL"
  | "REVENUE_AUTHORITY_DECISION"
  | "CIVIL_COURT_MATTER";

export type CureStatus = "PENDING" | "IN_PROGRESS" | "COMPLETED" | "WAIVED";

export type CaseStatus =
  | "CREATED"
  | "EXTRACTED"
  | "AUDITED"
  | "CURE_IN_PROGRESS"
  | "READY"
  | "HOLD"
  | "ESCALATED";

export type ReadinessOverallStatus =
  | "READY"
  | "ACTION_NEEDED"
  | "BLOCKED_HOLD"
  | "AUTHORITY_ESCALATION_REQUIRED";

export type TitleLineageEdgeType =
  | "REGISTERED_TRANSFER"
  | "INFORMAL_ORAL_TRANSFER"
  | "INHERITANCE_PENDING_MUTATION"
  | "MORTGAGE_ENCUMBRANCE"
  | "GPA_AUTHORIZATION"
  | "DISPUTED_SPLIT";

export interface HealthResponse {
  status: string;
  app: string;
  version: string;
  db_status: string;
  bundle_count: number;
  gemini_configured: boolean;
  groq_configured: boolean;
  gemini_keys_count: number;
  groq_keys_count: number;
  gemini_flash_model: string;
  gemini_pro_model: string;
  groq_model: string;
  encryption_enabled?: boolean;
  encryption_algorithm?: string;
  encryption_key_version?: string;
  pqc_signing_ready?: boolean;
}

export interface Jurisdiction {
  state: string;
  district: string;
  taluk: string;
  village: string;
  sro: string;
}

export interface BundleDocumentSummary {
  neutral_alias: string;
  display_label: string;
  silo?: SiloType | null;
  doc_type?: string | null;
  static_url: string;
}

export interface BundleSummary {
  bundle_id: string;
  display_name: string;
  jurisdiction?: Jurisdiction | null;
  document_count: number;
  documents: BundleDocumentSummary[];
}

export interface ExtractedExtent {
  raw_text?: string | null;
  acres?: number | null;
  hectares?: number | null;
}

export interface ExtractedParty {
  role: string;
  name: string;
  father_or_spouse_name?: string | null;
  status_note?: string | null;
}

export interface BoundariesNSEW {
  north?: string | null;
  south?: string | null;
  east?: string | null;
  west?: string | null;
}

export interface EncumbranceEntry {
  doc_no_year: string;
  nature: string;
  executant: string;
  claimant: string;
  amount_inr?: number | null;
  discharge_recorded: boolean;
}

export interface ExtractedFields {
  document_number?: string | null;
  registration_date?: string | null;
  sro_name?: string | null;
  patta_number?: string | null;
  survey_numbers: string[];
  old_survey_numbers: string[];
  resurvey_numbers: string[];
  extent?: ExtractedExtent | null;
  parties: ExtractedParty[];
  boundaries_nsew?: BoundariesNSEW | null;
  encumbrance_entries: EncumbranceEntry[];
  handwritten_margin_notes: string[];
}

export interface GeminiLandDocumentExtraction {
  source_file: string;
  document_type: DocumentType;
  language_detected: string[];
  extracted_fields: ExtractedFields;
  anomalies_observed: string[];
  extraction_confidence?: number | null;
}

export interface KeyTermExplanation {
  term: string;
  explanation_en: string;
  explanation_ta?: string | null;
}

export interface FamilyDocumentSummary {
  document_purpose_en: string;
  document_purpose_ta: string;
  plain_summary_en: string;
  plain_summary_ta: string;
  key_terms_explained: KeyTermExplanation[];
}

export interface CaseDocumentRecord {
  id?: number | null;
  case_id: string;
  filename: string;
  neutral_alias: string;
  display_label: string;
  silo?: SiloType | null;
  file_path?: string | null;
  static_url?: string | null;
  sha256: string;
  document_type?: string | null;
  extraction?: GeminiLandDocumentExtraction | null;
  family_summary?: FamilyDocumentSummary | null;
  cache_hit: boolean;
  is_encrypted?: boolean;
  enc_key_version?: string | null;
  cipher_size_bytes?: number | null;
  created_at: string;
}

export interface EncryptedFileEntry {
  neutral_alias: string;
  mime_type: string;
  size_bytes: number;
  cipher_size_bytes: number;
  nonce_fingerprint: string;
  key_version: string;
  encrypt_ms: number;
}

export interface EncryptionSummary {
  enabled: boolean;
  algorithm: string;
  key_version: string;
  aad_binding: string;
  transit_mode: string;
  pqc_tls_proxy: string;
  pqc_signing_ready: boolean;
  total_encrypt_ms: number;
  plaintext_bytes_total: number;
  ciphertext_bytes_total: number;
  files: EncryptedFileEntry[];
}

export interface SiloCompleteness {
  silo: SiloType;
  present_files: string[];
  missing_expected_docs: string[];
  completeness_status: string;
}

export interface RegisterComparisonRow {
  source_alias: string;
  display_label: string;
  silo: SiloType;
  document_type: string;
  owner_name?: string | null;
  survey_number?: string | null;
  extent_acres?: number | null;
  boundary_north?: string | null;
  boundary_south?: string | null;
  boundary_east?: string | null;
  boundary_west?: string | null;
  encumbrance_or_mutation_note?: string | null;
  is_consistent: boolean;
}

export interface RegisterComparisonMatrix {
  case_id: string;
  rows: RegisterComparisonRow[];
  consistent_fields: string[];
  conflicting_fields: string[];
  summary_note?: string | null;
}

export interface LegalHeirRecord {
  heir_id: string;
  case_id?: string | null;
  name: string;
  relationship: string;
  status: HeirStatus;
  consent_obtained: boolean;
  discussion_status: CoHeirDiscussionStatus;
  estimated_share_label?: string | null;
  preferred_language: string;
  discussion_summary_en?: string | null;
  discussion_summary_ta?: string | null;
  notes?: string | null;
  updated_at?: string | null;
}

export interface CoHeirCreateRequest {
  name: string;
  relationship: string;
  status: HeirStatus;
  estimated_share_label?: string | null;
  preferred_language: "en" | "ta";
  notes?: string | null;
}

export interface CoHeirDiscussionUpdate {
  consent_obtained?: boolean;
  discussion_status?: CoHeirDiscussionStatus;
  estimated_share_label?: string | null;
  preferred_language?: string;
  discussion_summary_en?: string;
  discussion_summary_ta?: string;
  notes?: string;
}

export interface TitleLineageNode {
  node_id: string;
  event_date?: string | null;
  event_type: string;
  label: string;
  source_alias?: string | null;
  parties: string[];
  is_registered: boolean;
  risk_flag?: string | null;
}

export interface TitleLineageEdge {
  source_node_id: string;
  target_node_id: string;
  edge_type: TitleLineageEdgeType;
  relation: string;
  verified: boolean;
  source_alias?: string | null;
}

export interface TitleLineageGraph {
  case_id: string;
  nodes: TitleLineageNode[];
  edges: TitleLineageEdge[];
  legal_heirs: LegalHeirRecord[];
  patta_mutated?: boolean | null;
  years_unmutated?: number | null;
  consent_coverage_ratio: number;
  missing_links: string[];
}

export interface DiscrepancyItem {
  discrepancy_id: string;
  category: DiscrepancyCategory;
  severity: DiscrepancySeverity;
  resolution_track: ResolutionTrack;
  summary: string;
  conflicting_sources: string[];
  remediation_action: string;
  legal_pattern_ref?: string | null;
}

export interface CureAction {
  cure_id: string;
  discrepancy_id?: string | null;
  title: string;
  action_description: string;
  resolution_track: ResolutionTrack;
  required_artifact?: string | null;
  status: CureStatus;
  score_impact: number;
  blocking: boolean;
}

export interface CureEventCreate {
  cure_id: string;
  discrepancy_id?: string | null;
  action: string;
  status_after: CureStatus;
  actor: string;
  evidence_note?: string | null;
}

export interface CureEventRecord {
  event_id: string;
  case_id: string;
  cure_id: string;
  discrepancy_id?: string | null;
  action: string;
  status_after: CureStatus;
  actor: string;
  evidence_note?: string | null;
  created_at: string;
}

export interface PillarReadiness {
  score: number;
  status: string;
  blocking_issues: string[];
  unlock_steps: string[];
}

export interface DisputeDelayRisk {
  risk_level: string;
  informal_credit_exposure_note?: string | null;
  resolution_path_type: ResolutionTrack;
  indicative_timeline_note?: string | null;
}

export interface ReadinessFlag {
  code: string;
  severity: DiscrepancySeverity;
  resolution_track: ResolutionTrack;
  detail: string;
}

export interface TitleReadinessAssessment {
  case_id: string;
  title_readiness_score: number;
  overall_status: ReadinessOverallStatus;
  collateral_status: string;
  fair_sale_readiness: PillarReadiness;
  inheritance_readiness: PillarReadiness;
  bank_pledge_readiness: PillarReadiness;
  dispute_delay_risk: DisputeDelayRisk;
  detected_flags: ReadinessFlag[];
  cure_checklist: string[];
  resolution_path: string[];
  authority_dossier_required: boolean;
  legal_disclaimer: string;
}

export interface CaseArtifactRecord {
  artifact_id: string;
  case_id: string;
  artifact_type: string;
  title: string;
  language: string;
  content_markdown: string;
  created_at: string;
}

export interface StageProgressItem {
  stage: string;
  status: string;
  elapsed_ms?: number | null;
  provider_slot?: string | null;
  detail?: string | null;
}

export interface CaseStatusResponse {
  case_id: string;
  status: CaseStatus;
  current_stage: string;
  stage_progress: StageProgressItem[];
  run_mode?: string | null;
  error_message?: string | null;
  updated_at: string;
}

export interface AuditResultPayload {
  audit_id: string;
  case_id: string;
  pipeline_mode: string;
  discrepancy_count: number;
  language_detected: string[];
  silo_completeness: SiloCompleteness[];
  register_matrix?: RegisterComparisonMatrix | null;
  lineage_graph?: TitleLineageGraph | null;
  discrepancies: DiscrepancyItem[];
  cure_actions: CureAction[];
  provider_trace: Record<string, Record<string, unknown>>;
  timings_ms?: Record<string, number>;
  created_at: string;
}

export interface CaseSummary {
  case_id: string;
  bundle_id?: string | null;
  case_name: string;
  case_type?: string | null;
  status: CaseStatus;
  document_count: number;
  latest_score?: number | null;
  latest_overall_status?: ReadinessOverallStatus | null;
  created_at: string;
  updated_at: string;
}

export interface CaseDetail {
  case_id: string;
  bundle_id?: string | null;
  case_name: string;
  case_type?: string | null;
  status: CaseStatus;
  current_stage?: string;
  stage_progress?: StageProgressItem[];
  run_mode?: string | null;
  error_message?: string | null;
  jurisdiction?: Jurisdiction | null;
  canonical_property?: Record<string, unknown> | null;
  language_detected: string[];
  documents: CaseDocumentRecord[];
  co_heirs: LegalHeirRecord[];
  latest_audit?: AuditResultPayload | null;
  latest_readiness?: TitleReadinessAssessment | null;
  cure_events: CureEventRecord[];
  encryption_summary?: EncryptionSummary | null;
  created_at: string;
  updated_at: string;
}

export interface CoHeirCreateResponse {
  heir: LegalHeirRecord;
  readiness?: TitleReadinessAssessment | null;
}
