import { RefreshCw, Upload } from "lucide-react";
import type { CaseDetail, ViewTab } from "../types";
import {
  formatOverallStatusLabel,
  readinessBadgeClasses,
  safeNeutralTitle,
} from "../utils/display";

interface FloatingNavProps {
  activeTab: ViewTab;
  onNavigate: (tab: ViewTab) => void;
  onOpenUpload: () => void;
  activeCase: CaseDetail | null;
  isRunningPipeline: boolean;
  onRerunLive: () => void;
}

const NAV_TABS: Array<{ id: ViewTab; label: string }> = [
  { id: "cases", label: "Cases" },
  { id: "locker", label: "Document Locker" },
  { id: "lineage", label: "Lineage & Matrix" },
  { id: "readiness", label: "Cure & Readiness" },
];

export function FloatingNav({
  activeTab,
  onNavigate,
  onOpenUpload,
  activeCase,
  isRunningPipeline,
  onRerunLive,
}: FloatingNavProps) {
  const holdersPresent = activeCase
    ? activeCase.latest_audit?.silo_completeness?.length
      ? activeCase.latest_audit.silo_completeness.filter(
          (s) => s.present_files.length > 0
        ).length
      : new Set(
          activeCase.documents.map((d) => d.silo).filter(Boolean)
        ).size
    : 0;

  const anyCacheHit = Boolean(activeCase?.documents.some((d) => d.cache_hit));
  const readiness = activeCase?.latest_readiness;

  return (
    <header className="sticky top-4 z-40 mx-auto w-full max-w-6xl px-4 sm:px-6">
      <nav
        aria-label="Primary"
        className="mx-auto flex max-w-5xl items-center justify-between gap-3 rounded-full border border-[#E7E5E4]/90 bg-white/75 px-3 py-2 backdrop-blur-[20px] shadow-nav"
      >
        <button
          type="button"
          onClick={() => onNavigate("cases")}
          className="flex items-center gap-2.5 rounded-full px-2 py-1 text-left transition-opacity hover:opacity-80"
        >
          <span
            aria-hidden="true"
            className="flex h-7 w-7 items-center justify-center rounded-full bg-[#FFB7B2]"
          >
            <span className="h-2.5 w-2.5 rounded-full bg-white" />
          </span>
          <span className="font-display text-[15px] font-semibold tracking-tight text-[#292524]">
            Landtitle AI
          </span>
        </button>

        <div className="hidden items-center gap-1 md:flex">
          {NAV_TABS.map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onNavigate(tab.id)}
                className={`rounded-full px-4 py-1.5 text-[14px] font-medium transition-all duration-150 ${
                  isActive
                    ? "bg-[#292524] text-white shadow-sm"
                    : "text-[#78716C] hover:bg-[#F6F4EE] hover:text-[#292524]"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        <button
          type="button"
          onClick={onOpenUpload}
          className="inline-flex items-center gap-2 rounded-full bg-[#292524] px-4 py-2 text-[13px] font-medium text-white transition-transform duration-150 hover:scale-[1.02] hover:bg-[#1c1917]"
        >
          <Upload className="h-3.5 w-3.5" />
          <span>Upload Docs</span>
        </button>
      </nav>

      {/* Mobile tab strip */}
      <div className="mt-2 flex flex-wrap justify-center gap-1.5 md:hidden">
        {NAV_TABS.map((tab) => {
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => onNavigate(tab.id)}
              className={`rounded-full border px-3 py-1 text-xs font-medium ${
                isActive
                  ? "border-[#292524] bg-[#292524] text-white"
                  : "border-[#E7E5E4] bg-white/80 text-[#78716C]"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* Compact Case Context Bar */}
      {activeCase && (
        <div className="mx-auto mt-3 flex max-w-5xl flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E7E5E4] bg-white/90 px-4 py-2.5 backdrop-blur-md shadow-soft">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-[14px] font-semibold text-[#292524]">
              {safeNeutralTitle(activeCase.case_name)}
            </span>
            <span className="rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-2.5 py-0.5 text-xs font-medium text-[#78716C] tabular-nums">
              {activeCase.documents.length} docs
            </span>
            <span className="rounded-full border border-[#D4CEE6] bg-[#EFEDF4] px-2.5 py-0.5 text-xs font-medium text-[#433878] tabular-nums">
              {holdersPresent}/4 holders
            </span>
            {activeCase.latest_audit && (
              <span className="rounded-full border border-[#E7E5E4] bg-white px-2.5 py-0.5 text-xs text-[#78716C]">
                {anyCacheHit ? "Fast cached" : "Live run"}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {readiness ? (
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold tabular-nums ${readinessBadgeClasses(
                  readiness.overall_status
                )}`}
              >
                <span>{readiness.title_readiness_score}/100</span>
                <span>·</span>
                <span>{formatOverallStatusLabel(readiness.overall_status)}</span>
              </span>
            ) : (
              <span className="rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-3 py-1 text-xs font-medium text-[#78716C]">
                Pending analysis
              </span>
            )}

            <button
              type="button"
              disabled={isRunningPipeline}
              onClick={onRerunLive}
              className="inline-flex items-center gap-1.5 rounded-full border border-[#E7E5E4] bg-white px-3 py-1 text-xs font-medium text-[#292524] transition-colors hover:bg-[#F6F4EE] disabled:cursor-not-allowed disabled:opacity-60"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isRunningPipeline ? "animate-spin" : ""}`}
              />
              <span>{isRunningPipeline ? "Running..." : "Re-run Live"}</span>
            </button>
          </div>
        </div>
      )}
    </header>
  );
}
