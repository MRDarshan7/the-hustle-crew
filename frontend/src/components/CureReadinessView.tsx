import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Copy,
  Download,
  FileCheck2,
  Plus,
  Scale,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ApiError,
  downloadDossierManifest,
  getCase,
  getCasePetition,
  getPetitionDownloadUrl,
  recordCureEvent,
} from "../api";
import type {
  CaseArtifactRecord,
  CaseDetail,
  CureAction,
  DiscrepancyItem,
  PillarReadiness,
  ResolutionTrack,
} from "../types";
import {
  RESOLUTION_TRACK_LABELS,
  formatOverallStatusLabel,
  readinessBadgeClasses,
  severityBadgeClasses,
} from "../utils/display";

interface CureReadinessViewProps {
  activeCase: CaseDetail;
  onCaseUpdated: (updated: CaseDetail) => void;
}

const PETITION_TABS = [
  { id: "tahsildar_mutation_petition", label: "Tahsildar Petition" },
  {
    id: "co_heir_release_or_partition_brief",
    label: "Co-Heir Brief (EN/TA)",
  },
  { id: "affidavit_name_and_survey", label: "Identity & Survey Affidavit" },
  { id: "advocate_court_dossier", label: "Advocate / Court Dossier" },
] as const;

type PetitionTabId = (typeof PETITION_TABS)[number]["id"];

const TRACK_ORDER: ResolutionTrack[] = [
  "ADMINISTRATIVE_OR_CONSENSUAL",
  "REVENUE_AUTHORITY_DECISION",
  "CIVIL_COURT_MATTER",
];

function stripUnmatchedBoldInLine(line: string): string {
  const positions: number[] = [];
  for (let i = 0; i < line.length - 1; i += 1) {
    if (line[i] === "*" && line[i + 1] === "*") {
      positions.push(i);
      i += 1;
    }
  }
  if (positions.length % 2 === 0) return line;
  if (positions.length === 1) {
    const idx = positions[0];
    return line.slice(0, idx) + line.slice(idx + 2);
  }
  const openStack: number[] = [];
  const unmatched: number[] = [];
  for (const pos of positions) {
    const before = pos > 0 ? line[pos - 1] : " ";
    const after = pos + 2 < line.length ? line[pos + 2] : " ";
    const canClose = !/\s/.test(before);
    const canOpen = !/\s/.test(after);
    if (canClose && openStack.length > 0) {
      openStack.pop();
    } else if (canOpen) {
      openStack.push(pos);
    } else {
      unmatched.push(pos);
    }
  }
  const toRemove = [...unmatched, ...openStack].sort((a, b) => b - a);
  let res = line;
  for (const pos of toRemove) {
    res = res.slice(0, pos) + res.slice(pos + 2);
  }
  return res;
}

function sanitizeDisplayMarkdown(raw: string): string {
  const normalized = raw.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  return normalized
    .split("\n\n")
    .map((para) => {
      const markerCount = (para.match(/\*\*/g) ?? []).length;
      if (markerCount % 2 === 1) {
        return para.split("\n").map(stripUnmatchedBoldInLine).join("\n");
      }
      return para;
    })
    .join("\n\n");
}

function pillarBarColor(score: number): string {
  if (score >= 80) return "#1F5132";
  if (score >= 45) return "#D97706";
  return "#DC2626";
}

function ScoreRing({ score }: { score: number }) {
  const clampedScore = Math.max(0, Math.min(100, score));
  const radius = 66;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (clampedScore / 100) * circumference;
  const strokeColor = pillarBarColor(clampedScore);

  return (
    <div className="relative mx-auto flex h-[164px] w-[164px] shrink-0 items-center justify-center">
      <svg className="h-full w-full -rotate-90" viewBox="0 0 160 160">
        <circle
          cx="80"
          cy="80"
          r={radius}
          fill="none"
          stroke="#EFECE6"
          strokeWidth="13"
        />
        <circle
          cx="80"
          cy="80"
          r={radius}
          fill="none"
          stroke={strokeColor}
          strokeWidth="13"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          className="transition-all duration-500"
        />
      </svg>
      <div className="absolute flex flex-col items-center justify-center leading-none">
        <span className="text-5xl font-bold tracking-tight text-[#292524] tabular-nums">
          {score}
        </span>
        <span className="mt-1 text-xs font-medium text-[#78716C] tabular-nums">
          / 100
        </span>
      </div>
    </div>
  );
}

function riskCalloutStyles(riskLevel: string): {
  box: string;
  heading: string;
  badge: string;
  timeline: string;
  isHigh: boolean;
} {
  const upper = (riskLevel || "").toUpperCase();
  if (upper === "HIGH") {
    return {
      box: "border-[#F6C7C3] bg-[#FFF2F1]",
      heading: "text-[#8F2D27]",
      badge: "border-[#F6C7C3] bg-white/85 text-[#8F2D27]",
      timeline: "text-[#7A2E2A]",
      isHigh: true,
    };
  }
  if (upper === "MEDIUM") {
    return {
      box: "border-[#F3D8A8] bg-[#FFF8EC]",
      heading: "text-[#8A530B]",
      badge: "border-[#F3D8A8] bg-white/85 text-[#8A530B]",
      timeline: "text-[#7C4D12]",
      isHigh: false,
    };
  }
  return {
    box: "border-[#C9E5D8] bg-[#F1F8F5]",
    heading: "text-[#1F5E43]",
    badge: "border-[#C9E5D8] bg-white/85 text-[#1F5E43]",
    timeline: "text-[#1F4535]",
    isHigh: false,
  };
}

function PillarCard({
  title,
  pillar,
}: {
  title: string;
  pillar: PillarReadiness;
}) {
  return (
    <div className="flex h-full flex-col rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-soft">
      <div>
        <div className="flex items-start justify-between gap-2">
          <h3 className="text-sm font-semibold text-[#292524]">{title}</h3>
          <span
            className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${readinessBadgeClasses(
              pillar.status
            )}`}
          >
            {formatOverallStatusLabel(pillar.status)}
          </span>
        </div>

        <div className="mt-3 flex items-baseline gap-2">
          <span className="text-2xl font-bold text-[#292524] tabular-nums">
            {pillar.score}
          </span>
          <span className="text-xs text-[#78716C]">/ 100</span>
        </div>

        <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-[#F6F4EE]">
          <div
            className="h-full rounded-full transition-all duration-500"
            style={{
              width: `${pillar.score}%`,
              backgroundColor:
                pillar.score >= 80
                  ? "#1F5132"
                  : pillar.score >= 45
                  ? "#D97706"
                  : "#DC2626",
            }}
          />
        </div>

        {pillar.blocking_issues.length > 0 && (
          <div className="mt-3.5">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-[#78716C]">
              Blocking Issues
            </p>
            <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs leading-snug text-[#292524]">
              {pillar.blocking_issues.slice(0, 3).map((issue, idx) => (
                <li key={idx}>{issue}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {pillar.unlock_steps.length > 0 && (
        <div className="mt-auto pt-4">
          <div className="rounded-xl border border-[#C9E5D8] bg-[#F1F8F5] p-3">
            <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#1F4535]">
              <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-[#1F5E43]" />
              <span>Unlock Steps</span>
            </p>
            <ul className="mt-1.5 space-y-1.5 text-xs leading-snug text-[#1F4535]">
              {pillar.unlock_steps.slice(0, 2).map((step, idx) => (
                <li key={idx} className="flex items-start gap-2">
                  <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#C9E5D8]/80 text-[10px] font-bold text-[#1F4535] tabular-nums">
                    {idx + 1}
                  </span>
                  <span>{step}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}

export function CureReadinessView({
  activeCase,
  onCaseUpdated,
}: CureReadinessViewProps) {
  const readiness = activeCase.latest_readiness;
  const audit = activeCase.latest_audit;
  const discrepancies = audit?.discrepancies ?? [];
  const cureActions = audit?.cure_actions ?? [];

  const [openDiscId, setOpenDiscId] = useState<string | null>(null);
  const [evidenceInputs, setEvidenceInputs] = useState<Record<string, string>>(
    {}
  );
  const [applyingId, setApplyingId] = useState<string | null>(null);
  const [cureError, setCureError] = useState<string | null>(null);
  const [scoreDelta, setScoreDelta] = useState<{
    from: number;
    to: number;
  } | null>(null);

  const [activePetitionTab, setActivePetitionTab] = useState<PetitionTabId>(
    "tahsildar_mutation_petition"
  );
  const [petitionCache, setPetitionCache] = useState<
    Record<string, CaseArtifactRecord>
  >({});
  const [petitionLoading, setPetitionLoading] = useState(false);
  const [petitionError, setPetitionError] = useState<string | null>(null);
  const [copiedTab, setCopiedTab] = useState<string | null>(null);

  const petitionSectionRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    setPetitionCache({});
    setOpenDiscId(null);
  }, [activeCase.case_id, audit?.audit_id]);

  useEffect(() => {
    if (!audit) return;
    if (petitionCache[activePetitionTab]) return;
    let cancelled = false;
    setPetitionLoading(true);
    setPetitionError(null);
    getCasePetition(activeCase.case_id, activePetitionTab)
      .then((art) => {
        if (!cancelled) {
          setPetitionCache((prev) => ({
            ...prev,
            [activePetitionTab]: art,
          }));
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setPetitionError(
            err instanceof Error
              ? err.message
              : "Petition draft is not available yet."
          );
        }
      })
      .finally(() => {
        if (!cancelled) setPetitionLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeCase.case_id, activePetitionTab, audit, petitionCache]);

  const completedDiscIds = useMemo(() => {
    const cureToDisc = new Map<string, string>();
    for (const c of cureActions) {
      if (c.discrepancy_id) cureToDisc.set(c.cure_id, c.discrepancy_id);
    }
    const done = new Set<string>();
    for (const ev of activeCase.cure_events) {
      if (ev.status_after === "COMPLETED" || ev.status_after === "WAIVED") {
        const dId = ev.discrepancy_id || cureToDisc.get(ev.cure_id);
        if (dId) done.add(dId);
      }
    }
    return done;
  }, [activeCase.cure_events, cureActions]);

  const groupedByTrack = useMemo(() => {
    return TRACK_ORDER.map((track) => ({
      track,
      label: RESOLUTION_TRACK_LABELS[track],
      items: discrepancies.filter((d) => d.resolution_track === track),
    })).filter((g) => g.items.length > 0);
  }, [discrepancies]);

  const findMatchingCure = (disc: DiscrepancyItem): CureAction | undefined =>
    cureActions.find((c) => c.discrepancy_id === disc.discrepancy_id);

  const handleApplyCure = async (disc: DiscrepancyItem) => {
    const matchedCure = findMatchingCure(disc);
    const cureId = matchedCure?.cure_id ?? `CURE-${disc.discrepancy_id}`;
    const note = (evidenceInputs[disc.discrepancy_id] ?? "").trim();
    const prevScore = readiness?.title_readiness_score ?? 0;

    setApplyingId(disc.discrepancy_id);
    setCureError(null);
    try {
      await recordCureEvent(activeCase.case_id, {
        cure_id: cureId,
        discrepancy_id: disc.discrepancy_id,
        action: matchedCure?.title ?? disc.remediation_action,
        status_after: "COMPLETED",
        actor: "Family / Case Applicant",
        evidence_note: note || "Curative step recorded",
      });
      const updated = await getCase(activeCase.case_id);
      onCaseUpdated(updated);
      const nextScore = updated.latest_readiness?.title_readiness_score ?? prevScore;
      setScoreDelta({ from: prevScore, to: nextScore });
    } catch (err) {
      setCureError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
          ? err.message
          : "Could not apply cure."
      );
    } finally {
      setApplyingId(null);
    }
  };

  const jumpToAdvocateDossier = () => {
    setActivePetitionTab("advocate_court_dossier");
    petitionSectionRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  const currentArtifact = petitionCache[activePetitionTab];

  const handleCopyMarkdown = async () => {
    if (!currentArtifact) return;
    try {
      await navigator.clipboard.writeText(currentArtifact.content_markdown);
      setCopiedTab(activePetitionTab);
      window.setTimeout(() => setCopiedTab(null), 2000);
    } catch {
      // Clipboard fallback not critical
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-8 px-4 pb-20 pt-6 sm:px-6">
      {/* Top 3-Pillar Readiness Grid + Overall Score */}
      {!readiness ? (
        <section className="rounded-3xl border border-[#E7E5E4] bg-white p-8 text-center shadow-soft">
          <p className="text-sm text-[#78716C]">
            Readiness assessment is not available yet. Run the pipeline from Cases or Re-run Live above.
          </p>
        </section>
      ) : (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-[22px] font-medium tracking-tight text-[#292524]">
                3-Pillar Title Readiness & Cure Engine
              </h2>
              <p className="text-xs text-[#78716C]">
                Independent readiness across Fair Sale, Proper Inheritance, and Bank Pledge.
              </p>
            </div>

            {scoreDelta && scoreDelta.to !== scoreDelta.from && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#C5DAC5] bg-[#E8EFE8] px-3.5 py-1 text-xs font-semibold text-[#1F5132] tabular-nums">
                <ArrowUpRight className="h-3.5 w-3.5" />
                <span>
                  Score updated: {scoreDelta.from} → {scoreDelta.to}
                </span>
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-4">
            {/* Overall Readiness Card */}
            <div className="flex h-full flex-col justify-between gap-4 rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-soft">
              <div className="flex flex-col items-center gap-2 text-center">
                <p className="text-sm font-semibold text-[#292524]">
                  Overall Title Readiness
                </p>
                <span
                  className={`inline-block rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${readinessBadgeClasses(
                    readiness.overall_status
                  )}`}
                >
                  {formatOverallStatusLabel(readiness.overall_status)}
                </span>
              </div>

              <div className="flex justify-center py-1">
                <ScoreRing score={readiness.title_readiness_score} />
              </div>

              <div className="space-y-2.5 rounded-xl bg-[#FAF9F6] p-3">
                {[
                  {
                    label: "Fair Sale",
                    score: readiness.fair_sale_readiness.score,
                  },
                  {
                    label: "Inheritance",
                    score: readiness.inheritance_readiness.score,
                  },
                  {
                    label: "Bank Pledge",
                    score: readiness.bank_pledge_readiness.score,
                  },
                ].map((item) => (
                  <div key={item.label} className="space-y-1 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-[#57534E]">
                        {item.label}
                      </span>
                      <span className="font-semibold text-[#292524] tabular-nums">
                        {item.score}/100
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#EFECE6]">
                      <div
                        className="h-full rounded-full transition-all duration-500"
                        style={{
                          width: `${Math.max(0, Math.min(100, item.score))}%`,
                          backgroundColor: pillarBarColor(item.score),
                        }}
                      />
                    </div>
                  </div>
                ))}
              </div>

              {/* Dispute & Delay Risk */}
              {(() => {
                const riskStyle = riskCalloutStyles(
                  readiness.dispute_delay_risk.risk_level
                );
                return (
                  <div
                    className={`mt-auto rounded-xl border p-3.5 text-xs ${riskStyle.box}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1.5 font-bold ${riskStyle.heading}`}
                      >
                        {riskStyle.isHigh ? (
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                        ) : (
                          <Clock className="h-3.5 w-3.5 shrink-0" />
                        )}
                        <span>Dispute / Delay Risk</span>
                      </span>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${riskStyle.badge}`}
                      >
                        {readiness.dispute_delay_risk.risk_level}
                      </span>
                    </div>
                    {readiness.dispute_delay_risk.indicative_timeline_note && (
                      <p
                        className={`mt-2 text-[11px] leading-relaxed ${riskStyle.timeline}`}
                      >
                        Indicative timeline:{" "}
                        {readiness.dispute_delay_risk.indicative_timeline_note}
                      </p>
                    )}
                    {readiness.dispute_delay_risk.informal_credit_exposure_note && (
                      <p className="mt-2 rounded-lg border border-[#FCA5A5] bg-[#FEE2E2] px-2.5 py-1.5 text-[11px] font-medium text-[#991B1B]">
                        Informal credit exposure:{" "}
                        {
                          readiness.dispute_delay_risk
                            .informal_credit_exposure_note
                        }
                      </p>
                    )}
                  </div>
                );
              })()}
            </div>

            <PillarCard
              title="Fair Sale Readiness"
              pillar={readiness.fair_sale_readiness}
            />
            <PillarCard
              title="Proper Inheritance"
              pillar={readiness.inheritance_readiness}
            />
            <PillarCard
              title="Bank Pledge Readiness"
              pillar={readiness.bank_pledge_readiness}
            />
          </div>
        </section>
      )}

      {/* Title-Cure Accordions Grouped by ResolutionTrack */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-lg font-semibold text-[#292524]">
              Title-Cure Roadmap ({discrepancies.length} findings)
            </h3>
            <p className="text-xs text-[#78716C]">
              Administrative cures lift readiness live; Revenue Authority & Civil Court matters require official orders.
            </p>
          </div>
        </div>

        {cureError && (
          <div
            role="alert"
            className="rounded-2xl border border-[#FCA5A5] bg-[#FEE2E2] px-4 py-3 text-xs font-medium text-[#991B1B]"
          >
            {cureError}
          </div>
        )}

        {discrepancies.length === 0 ? (
          <div className="rounded-2xl border border-[#C5DAC5] bg-[#E8EFE8]/60 p-6 text-sm font-medium text-[#1F5132]">
            No cross-register discrepancies detected. All inspected records appear aligned.
          </div>
        ) : (
          <div className="space-y-6">
            {groupedByTrack.map((group) => {
              const isAuthorityOrCourt =
                group.track === "CIVIL_COURT_MATTER" ||
                group.track === "REVENUE_AUTHORITY_DECISION";
              const isCivilCourt = group.track === "CIVIL_COURT_MATTER";

              return (
                <div key={group.track} className="space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${
                        isCivilCourt
                          ? "border-[#FCA5A5] bg-[#FEE2E2] text-[#991B1B]"
                          : group.track === "REVENUE_AUTHORITY_DECISION"
                          ? "border-[#D4CEE6] bg-[#EFEDF4] text-[#433878]"
                          : "border-[#FCD34D] bg-[#FEF3C7] text-[#92400E]"
                      }`}
                    >
                      {isAuthorityOrCourt && <Scale className="h-3.5 w-3.5" />}
                      <span>{group.label}</span>
                    </span>

                    {isAuthorityOrCourt && (
                      <span className="text-xs font-medium text-[#78716C]">
                        Cannot be resolved by AI or checkbox alone — formal authority / court order required.
                      </span>
                    )}
                  </div>

                  <div className="space-y-2.5">
                    {group.items.map((disc) => {
                      const isOpen = openDiscId === disc.discrepancy_id;
                      const isCured = completedDiscIds.has(disc.discrepancy_id);
                      const noteVal = evidenceInputs[disc.discrepancy_id] ?? "";
                      const isApplying = applyingId === disc.discrepancy_id;
                      const courtOrderValid =
                        !isCivilCourt ||
                        /(decree|order|judgment|dismissed|withdrawn|compromise|settled|o\.?s\.?|na\.?ka\.?|\b\d+\/\d{4}\b)/i.test(
                          noteVal
                        );

                      return (
                        <div
                          key={disc.discrepancy_id}
                          className={`rounded-2xl border bg-white shadow-soft ${
                            isCured
                              ? "border-[#C5DAC5]"
                              : isCivilCourt
                              ? "border-[#FCA5A5]"
                              : "border-[#E7E5E4]"
                          }`}
                        >
                          <button
                            type="button"
                            onClick={() =>
                              setOpenDiscId(isOpen ? null : disc.discrepancy_id)
                            }
                            aria-expanded={isOpen}
                            className="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-left"
                          >
                            <div className="flex min-w-0 flex-wrap items-center gap-2">
                              <span
                                className={`rounded-full border px-2.5 py-0.5 text-[10px] font-semibold ${severityBadgeClasses(
                                  disc.severity
                                )}`}
                              >
                                {disc.severity}
                              </span>
                              <span className="text-xs font-semibold text-[#292524]">
                                {disc.category.replace(/_/g, " ")}
                              </span>
                              {isCured && (
                                <span className="inline-flex items-center gap-1 rounded-full border border-[#C5DAC5] bg-[#E8EFE8] px-2 py-0.5 text-[10px] font-semibold text-[#1F5132]">
                                  <CheckCircle2 className="h-3 w-3" />
                                  <span>Cured</span>
                                </span>
                              )}
                            </div>
                            <Plus
                              className={`h-4 w-4 shrink-0 text-[#78716C] transition-transform duration-300 ${
                                isOpen ? "rotate-45 text-[#292524]" : ""
                              }`}
                            />
                          </button>

                          <div className="accordion-content" data-open={isOpen}>
                            <div className="accordion-inner">
                              <div className="space-y-3 border-t border-[#E7E5E4] px-5 pb-4 pt-3 text-xs">
                                <p className="leading-relaxed text-[#292524]">
                                  {disc.summary}
                                </p>

                                {disc.conflicting_sources.length > 0 && (
                                  <div className="flex flex-wrap items-center gap-1.5">
                                    <span className="font-medium text-[#78716C]">
                                      Sources:
                                    </span>
                                    {disc.conflicting_sources.map((src) => (
                                      <span
                                        key={src}
                                        className="rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-2.5 py-0.5 text-[11px] text-[#292524] tabular-nums"
                                      >
                                        {src}
                                      </span>
                                    ))}
                                  </div>
                                )}

                                <div className="rounded-xl bg-[#F6F4EE] p-3 text-[#292524]">
                                  <span className="font-semibold">
                                    Recommended Cure Step:{" "}
                                  </span>
                                  <span>{disc.remediation_action}</span>
                                </div>

                                {!isCured && (
                                  <div className="space-y-2 pt-1">
                                    {isAuthorityOrCourt && (
                                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#D4CEE6] bg-[#EFEDF4]/60 px-3 py-2 text-[11px] text-[#433878]">
                                        <span className="flex items-center gap-1.5 font-medium">
                                          <ShieldAlert className="h-3.5 w-3.5" />
                                          <span>
                                            Cannot be resolved by AI or checkbox alone — enter official order / decree reference below.
                                          </span>
                                        </span>
                                        <button
                                          type="button"
                                          onClick={jumpToAdvocateDossier}
                                          className="rounded-full bg-white px-3 py-1 font-semibold text-[#433878] shadow-sm hover:bg-[#FDFCF8]"
                                        >
                                          Open Advocate / Court Dossier
                                        </button>
                                      </div>
                                    )}

                                    <div className="flex flex-wrap items-center gap-2">
                                      <input
                                        type="text"
                                        value={noteVal}
                                        onChange={(e) =>
                                          setEvidenceInputs((prev) => ({
                                            ...prev,
                                            [disc.discrepancy_id]: e.target.value,
                                          }))
                                        }
                                        placeholder={
                                          isCivilCourt
                                            ? "Enter court decree / order ref (e.g., Decree in O.S. 184/2025)..."
                                            : "Enter proof / receipt / mutation reference note..."
                                        }
                                        className="min-w-[240px] flex-1 rounded-xl border border-[#E7E5E4] bg-white px-3 py-1.5 text-xs text-[#292524] outline-none focus:border-[#292524]"
                                      />
                                      <button
                                        type="button"
                                        disabled={isApplying || !courtOrderValid}
                                        onClick={() => void handleApplyCure(disc)}
                                        className="inline-flex items-center gap-1.5 rounded-full bg-[#FFB7B2] px-4 py-1.5 text-xs font-semibold text-[#292524] hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
                                      >
                                        <FileCheck2 className="h-3.5 w-3.5" />
                                        <span>
                                          {isApplying
                                            ? "Applying..."
                                            : "Apply Cure"}
                                        </span>
                                      </button>
                                    </div>
                                  </div>
                                )}
                              </div>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Draft Petitions, Briefs & Court Dossier Viewer */}
      <section
        ref={petitionSectionRef}
        className="rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-soft"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E7E5E4] pb-4">
          <div>
            <h3 className="text-base font-semibold text-[#292524]">
              Draft Petitions, Family Briefs & Court Dossier
            </h3>
            <p className="text-xs text-[#78716C]">
              Grounded in Tamil Nadu revenue & civil patterns. Review with an advocate before filing.
            </p>
          </div>

          {currentArtifact && (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void handleCopyMarkdown()}
                className="inline-flex items-center gap-1.5 rounded-full border border-[#E7E5E4] bg-white px-3.5 py-1.5 text-xs font-medium text-[#292524] hover:bg-[#F6F4EE]"
              >
                <Copy className="h-3.5 w-3.5" />
                <span>
                  {copiedTab === activePetitionTab ? "Copied!" : "Copy Text"}
                </span>
              </button>
              <a
                href={getPetitionDownloadUrl(
                  activeCase.case_id,
                  activePetitionTab
                )}
                download={`${activePetitionTab}.md`}
                className="inline-flex items-center gap-1.5 rounded-full bg-[#292524] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#1c1917]"
              >
                <Download className="h-3.5 w-3.5" />
                <span>Download .md</span>
              </a>
              <button
                type="button"
                title="Detached ML-DSA-65 tamper-evidence manifest"
                onClick={() => void downloadDossierManifest(activeCase.case_id)}
                className="inline-flex items-center gap-1.5 rounded-full border border-[#D4CEE6] bg-[#EFEDF4] px-3.5 py-1.5 text-xs font-medium text-[#433878] hover:bg-[#E4E0EE]"
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                <span>Signed Manifest (.pqc.json)</span>
              </button>
            </div>
          )}
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          {PETITION_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActivePetitionTab(tab.id)}
              className={`rounded-full border px-3.5 py-1.5 text-xs font-medium transition-colors ${
                activePetitionTab === tab.id
                  ? "border-[#292524] bg-[#292524] text-white"
                  : "border-[#E7E5E4] bg-[#F6F4EE] text-[#78716C] hover:text-[#292524]"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="mt-4 rounded-2xl border border-[#E7E5E4] bg-[#FDFCF8] p-5">
          {petitionLoading ? (
            <p className="text-xs text-[#78716C]">Loading drafted artifact...</p>
          ) : petitionError ? (
            <p className="text-xs text-[#78716C]">{petitionError}</p>
          ) : currentArtifact ? (
            <article className="font-tamil prose prose-sm max-w-none text-[#292524] [&_h1]:text-lg [&_h1]:font-semibold [&_h2]:mt-4 [&_h2]:text-base [&_h2]:font-semibold [&_h3]:mt-3 [&_h3]:text-sm [&_h3]:font-semibold [&_p]:my-2 [&_p]:text-[13.5px] [&_table]:my-3 [&_table]:w-full [&_table]:border-collapse [&_td]:border [&_td]:border-[#E7E5E4] [&_td]:px-2.5 [&_td]:py-1.5 [&_td]:text-xs [&_th]:border [&_th]:border-[#E7E5E4] [&_th]:bg-[#F6F4EE] [&_th]:px-2.5 [&_th]:py-1.5 [&_th]:text-left [&_th]:text-xs [&_ul]:my-2 [&_ul]:list-disc [&_ul]:pl-5">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {sanitizeDisplayMarkdown(currentArtifact.content_markdown)}
              </ReactMarkdown>
            </article>
          ) : (
            <p className="text-xs text-[#78716C]">
              No drafted petition found for this case yet.
            </p>
          )}
        </div>
      </section>

      {/* Persistent Legal Boundary Footer */}
      <footer className="rounded-2xl border border-[#E7E5E4] bg-[#F6F4EE]/80 px-5 py-4 text-xs text-[#78716C]">
        <div className="flex items-start gap-2.5">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#92400E]" />
          <p className="leading-relaxed">
            <strong className="text-[#292524]">Legal Boundary Notice:</strong>{" "}
            Revenue records (Patta, Chitta, Adangal) alone do not establish final proprietary title.{" "}
            {readiness?.legal_disclaimer ||
              "Landtitle AI organizes documents and drafts structured briefs and dossiers; ownership and boundary decisions remain strictly with Revenue Authorities and Civil Courts."}
          </p>
        </div>
      </footer>
    </div>
  );
}
