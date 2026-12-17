import type {
  CoHeirDiscussionStatus,
  DiscrepancySeverity,
  HeirStatus,
  ReadinessOverallStatus,
  ResolutionTrack,
  SiloType,
} from "../types";

export const SILO_ORDER: SiloType[] = [
  "VILLAGE_ACCOUNTANT",
  "TALUK_OFFICE",
  "DOCUMENT_WRITER_SUBREGISTRAR",
  "FAMILY_LAWYER",
];

export const SILO_LABELS: Record<SiloType, string> = {
  VILLAGE_ACCOUNTANT: "Village Accountant",
  TALUK_OFFICE: "Taluk Office",
  DOCUMENT_WRITER_SUBREGISTRAR: "Document Writer / Sub-Registrar",
  FAMILY_LAWYER: "Family / Lawyer",
};

export const HEIR_STATUS_LABELS: Record<HeirStatus, string> = {
  LIVING_RESIDENT: "Living Resident",
  LIVING_ABSENT_DOMESTIC: "Absent (Domestic)",
  LIVING_ABSENT_OVERSEAS: "Absent (Overseas)",
  DECEASED: "Deceased",
  SOLE_OWNER: "Sole Owner",
};

export const DISCUSSION_STATUS_LABELS: Record<CoHeirDiscussionStatus, string> = {
  NOT_CONTACTED: "Not Contacted",
  BRIEF_SHARED: "Brief Shared",
  QUESTIONS_RAISED: "Questions Raised",
  CONSENTED: "Consented",
  OBJECTION_RAISED: "Objection Raised",
};

export const RESOLUTION_TRACK_LABELS: Record<ResolutionTrack, string> = {
  ADMINISTRATIVE_OR_CONSENSUAL: "Administrative / Consensual",
  REVENUE_AUTHORITY_DECISION: "Revenue Authority Decision",
  CIVIL_COURT_MATTER: "Civil Court Matter",
};

export function readinessBadgeClasses(status?: ReadinessOverallStatus | string | null): string {
  switch (status) {
    case "READY":
    case "COMPLETE":
    case "CONSENTED":
      return "bg-[#E8EFE8] border-[#C5DAC5] text-[#1F5132]";
    case "ACTION_NEEDED":
    case "BLOCKED_HOLD":
    case "HOLD":
    case "PARTIAL":
    case "BRIEF_SHARED":
    case "QUESTIONS_RAISED":
      return "bg-[#FEF3C7] border-[#FCD34D] text-[#92400E]";
    case "AUTHORITY_ESCALATION_REQUIRED":
    case "REJECTED":
    case "BLOCKED":
    case "OBJECTION_RAISED":
    case "CRITICAL":
      return "bg-[#FEE2E2] border-[#FCA5A5] text-[#991B1B]";
    default:
      return "bg-[#EFEDF4] border-[#D4CEE6] text-[#433878]";
  }
}

export function severityBadgeClasses(severity: DiscrepancySeverity): string {
  switch (severity) {
    case "CRITICAL":
      return "bg-[#FEE2E2] border-[#FCA5A5] text-[#991B1B]";
    case "HIGH":
    case "MEDIUM":
      return "bg-[#FEF3C7] border-[#FCD34D] text-[#92400E]";
    default:
      return "bg-[#EFEDF4] border-[#D4CEE6] text-[#433878]";
  }
}

export function safeNeutralTitle(rawName?: string | null): string {
  if (!rawName) return "Land Record Case";
  const cleaned = rawName.replace(/_/g, " ").trim();
  const forbidden = [
    "unregistered",
    "unmutated",
    "rival claim",
    "conflict",
    "aligned",
    "faded",
    "tamil only",
    "moneylender",
    "unpartitioned estate",
    "boundary drift",
    "clean control",
    "heavily entangled",
  ];
  const low = cleaned.toLowerCase();
  if (forbidden.some((term) => low.includes(term))) {
    return "Land Record Case";
  }
  return cleaned;
}

export function formatOverallStatusLabel(status?: string | null): string {
  if (!status) return "Not Assessed";
  return status.replace(/_/g, " ");
}

export function standardizeDistrictName(name?: string | null): string {
  if (!name) return "";
  return name.replace(/\bTiruvallur\b/g, "Thiruvallur");
}

export function stripCaseSetPrefix(label: string): string {
  return label.replace(/^(?:Case Record Set [A-Z0-9]+|Uploaded Land Record Set)\s+—\s+/i, "");
}

export function formatCaseTimestamp(iso?: string | null): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  return dt.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatDurationMs(ms?: number | null): string {
  if (ms == null) return "";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

