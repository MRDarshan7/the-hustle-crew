import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { getCaseStatus } from "../api";
import type { CaseStatusResponse, StageProgressItem } from "../types";
import { formatDurationMs } from "../utils/display";

function sanitizeStageDetail(detail?: string | null): string | null {
  if (!detail) return null;
  const cleaned = detail
    .replace(/\b[a-z0-9_-]+:[a-z0-9_-]*\x23\d+\b/gi, "")
    .replace(/\b[a-z]+\x23\d+\b/gi, "")
    .replace(/\(\d+\s*cached,\s*\d+\s*live\)/gi, "")
    .replace(/\s*·\s*(?=·|$)/g, "")
    .replace(/^\s*·\s*|\s*·\s*$/g, "")
    .replace(/\s{2,}/g, " ")
    .trim();
  return cleaned || null;
}

export interface CompletedOverlaySnapshot {
  caseId: string;
  runMode: string | null;
  stages: StageProgressItem[];
}

interface PipelineProgressOverlayProps {
  visible: boolean;
  caseId: string | null;
  completedSnapshot?: CompletedOverlaySnapshot | null;
  onVisualComplete?: () => void;
  title?: string;
  subtitle?: string;
}

interface StageMeta {
  title: string;
  shortName: string;
  subtitle: string;
}

const STAGE_ORDER = [
  "AGENT_1_EXTRACT",
  "AGENT_2_LINEAGE",
  "AGENT_3_AUDIT",
  "AGENT_4_CURE",
  "AGENT_5_SCORE",
] as const;

const STAGE_META: Record<string, StageMeta> = {
  AGENT_1_EXTRACT: {
    title: "Agent 1 — Document Extractor",
    shortName: "Document Extractor",
    subtitle: "Reads Tamil & English scans and writes family summaries",
  },
  AGENT_2_LINEAGE: {
    title: "Agent 2 — Lineage Mapper",
    shortName: "Lineage Mapper",
    subtitle: "Builds ownership timeline, spelling clusters & co-heir branches",
  },
  AGENT_3_AUDIT: {
    title: "Agent 3 — Discrepancy Auditor",
    shortName: "Discrepancy Auditor",
    subtitle: "Runs math checks & cross-register conflict audit",
  },
  AGENT_4_CURE: {
    title: "Agent 4 — Cure & Petition Drafter",
    shortName: "Cure & Petition Drafter",
    subtitle: "Drafts cure steps, EN/TA brief, petitions & court dossier",
  },
  AGENT_5_SCORE: {
    title: "Agent 5 — Readiness Scorer",
    shortName: "Readiness Scorer",
    subtitle: "Scores Fair Sale, Inheritance & Bank Pledge pillars",
  },
};

const DEFAULT_STAGES: StageProgressItem[] = STAGE_ORDER.map((stage) => ({
  stage,
  status: "PENDING",
  elapsed_ms: null,
  provider_slot: null,
  detail: null,
}));

export const STAGE_PACE_MS = 700;

export function PipelineProgressOverlay({
  visible,
  caseId,
  completedSnapshot = null,
  onVisualComplete,
  title = "Analyzing Land Record Bundle",
  subtitle = "Polling live backend pipeline progress...",
}: PipelineProgressOverlayProps) {
  const [statusSnap, setStatusSnap] = useState<CaseStatusResponse | null>(null);
  const [visualStep, setVisualStep] = useState<number>(1);
  const completedCallbackFiredRef = useRef(false);
  const onCompleteRef = useRef(onVisualComplete);
  onCompleteRef.current = onVisualComplete;

  // Poll backend /status while pipeline is still executing
  useEffect(() => {
    if (!visible || !caseId) {
      setStatusSnap(null);
      setVisualStep(1);
      completedCallbackFiredRef.current = false;
      return;
    }

    if (completedSnapshot && completedSnapshot.caseId === caseId) {
      return;
    }

    let cancelled = false;
    const poll = async () => {
      try {
        const snap = await getCaseStatus(caseId);
        if (!cancelled) {
          setStatusSnap(snap);
        }
      } catch {
        // Transient poll errors ignored while pipeline runs
      }
    };

    void poll();
    const id = window.setInterval(() => {
      void poll();
    }, 700);

    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [visible, caseId, completedSnapshot]);

  // Smooth sequential visual pacing (~700 ms per stage, ~3.5 s min on fast runs)
  const effectiveStages =
    completedSnapshot && completedSnapshot.caseId === caseId && completedSnapshot.stages.length > 0
      ? completedSnapshot.stages
      : statusSnap && statusSnap.stage_progress.length > 0
      ? statusSnap.stage_progress
      : DEFAULT_STAGES;

  const isBackendDone = Boolean(
    completedSnapshot && completedSnapshot.caseId === caseId
  );

  let backendProgressStep = 1;
  if (isBackendDone) {
    backendProgressStep = 6;
  } else if (statusSnap) {
    if (statusSnap.current_stage === "DONE") {
      backendProgressStep = 6;
    } else {
      const idx = STAGE_ORDER.indexOf(
        statusSnap.current_stage as (typeof STAGE_ORDER)[number]
      );
      if (idx >= 0) {
        backendProgressStep = idx + 1;
      } else {
        const doneOrRunning = effectiveStages.filter(
          (s) => s.status !== "PENDING"
        ).length;
        backendProgressStep = Math.max(1, doneOrRunning);
      }
    }
  }

  useEffect(() => {
    if (!visible || !caseId) return;

    if (visualStep < backendProgressStep) {
      const timer = window.setTimeout(() => {
        setVisualStep((prev) => Math.min(backendProgressStep, prev + 1));
      }, STAGE_PACE_MS);
      return () => window.clearTimeout(timer);
    }

    if (
      isBackendDone &&
      visualStep >= 6 &&
      !completedCallbackFiredRef.current
    ) {
      const doneHoldTimer = window.setTimeout(() => {
        if (!completedCallbackFiredRef.current) {
          completedCallbackFiredRef.current = true;
          onCompleteRef.current?.();
        }
      }, 220);
      return () => window.clearTimeout(doneHoldTimer);
    }
    return undefined;
  }, [visible, caseId, visualStep, backendProgressStep, isBackendDone]);

  if (!visible) return null;

  const displayStages: StageProgressItem[] = effectiveStages.map((item, idx) => {
    const stepNum = idx + 1;
    if (item.status === "FAILED") {
      return item;
    }
    if (stepNum < visualStep) {
      return item.status === "PENDING" || item.status === "RUNNING"
        ? { ...item, status: "DONE" }
        : item;
    }
    if (stepNum === visualStep) {
      return {
        stage: item.stage,
        status: "RUNNING",
        elapsed_ms: null,
        provider_slot: null,
        detail: STAGE_META[item.stage]?.subtitle ?? item.detail,
      };
    }
    return {
      stage: item.stage,
      status: "PENDING",
      elapsed_ms: null,
      provider_slot: null,
      detail: null,
    };
  });

  const hasLiveStatus = Boolean(statusSnap || isBackendDone);
  const activeStageKey =
    visualStep <= STAGE_ORDER.length ? STAGE_ORDER[visualStep - 1] : "DONE";
  const activeFriendlyName =
    activeStageKey === "DONE"
      ? "Complete"
      : STAGE_META[activeStageKey]?.shortName ?? activeStageKey;
  const headerSubtitle = !hasLiveStatus
    ? "Preparing analysis..."
    : activeStageKey === "DONE"
    ? "Finalizing results..."
    : `Active: ${activeFriendlyName}`;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={title}
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#292524]/30 px-4 backdrop-blur-sm"
    >
      <div className="w-full max-w-xl rounded-3xl border border-[#E7E5E4] bg-[#FDFCF8] p-7 shadow-nav">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-full bg-[#FFB7B2]/60 text-[#292524]">
              <Loader2 className="h-5 w-5 animate-spin" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-[#292524]">{title}</h2>
              <p className="text-xs text-[#78716C]">{headerSubtitle || subtitle}</p>
            </div>
          </div>
          {caseId && (
            <span className="rounded-full border border-[#E7E5E4] bg-white px-2.5 py-0.5 text-[11px] font-medium text-[#78716C] tabular-nums">
              #{caseId.slice(-6).toLowerCase()}
            </span>
          )}
        </div>

        <ol className="mt-5 space-y-2.5">
          {displayStages.map((item) => {
            const meta = STAGE_META[item.stage];
            const label = meta?.title ?? item.stage;
            const stageSubtitle = meta?.subtitle;
            const isDone = item.status === "DONE" || item.status === "CACHED";
            const isRunning = item.status === "RUNNING";
            const isFailed = item.status === "FAILED";
            const displayStatus =
              item.status === "CACHED" ? "DONE" : item.status;
            const cleanedDetail = sanitizeStageDetail(item.detail);

            return (
              <li
                key={item.stage}
                className={`rounded-2xl border px-3.5 py-2.5 text-sm transition-colors duration-200 ${
                  isFailed
                    ? "border-[#FCA5A5] bg-[#FEE2E2] text-[#991B1B]"
                    : isRunning
                    ? "border-[#FFB7B2] bg-[#FFE4E1]/40 text-[#292524]"
                    : isDone
                    ? "border-[#C5DAC5] bg-[#E8EFE8]/70 text-[#1F5132]"
                    : "border-[#E7E5E4] bg-white text-[#78716C]"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-start gap-2.5">
                    <span className="mt-0.5 shrink-0">
                      {isFailed ? (
                        <AlertCircle className="h-4 w-4 text-[#991B1B]" />
                      ) : isDone ? (
                        <CheckCircle2 className="h-4 w-4 text-[#1F5132]" />
                      ) : isRunning ? (
                        <Loader2 className="h-4 w-4 animate-spin text-[#292524]" />
                      ) : (
                        <span className="inline-block h-4 w-4 rounded-full border border-[#D6D3D1]" />
                      )}
                    </span>
                    <div>
                      <p className="text-xs font-semibold leading-snug">{label}</p>
                      {stageSubtitle && (
                        <p className="mt-0.5 text-[11px] opacity-75">{stageSubtitle}</p>
                      )}
                      {cleanedDetail && cleanedDetail !== stageSubtitle && (
                        <p className="mt-0.5 text-[11px] font-medium opacity-90">
                          {cleanedDetail}
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5 text-[11px] font-semibold tabular-nums">
                    {item.elapsed_ms != null && (
                      <span>{formatDurationMs(item.elapsed_ms)}</span>
                    )}
                    <span className="rounded-full border border-current/20 bg-white/70 px-2 py-0.5 text-[10px]">
                      {displayStatus}
                    </span>
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      </div>
    </div>
  );
}
