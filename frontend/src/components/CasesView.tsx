import {
  ArrowRight,
  FolderOpen,
  Languages,
  Layers,
  Plus,
  Scale,
  Trash2,
  Upload,
} from "lucide-react";
import { useState } from "react";
import type { BundleSummary, CaseSummary } from "../types";
import {
  formatCaseTimestamp,
  formatOverallStatusLabel,
  readinessBadgeClasses,
  safeNeutralTitle,
  standardizeDistrictName,
} from "../utils/display";

interface CasesViewProps {
  bundles: BundleSummary[];
  savedCases: CaseSummary[];
  useCachedRun: boolean;
  onToggleCachedRun: (val: boolean) => void;
  onOpenBundle: (bundleId: string) => void;
  onOpenSavedCase: (caseId: string) => void;
  onDeleteSavedCase: (caseId: string) => void;
  onOpenUpload: () => void;
  errorBanner: string | null;
}

const HOW_IT_WORKS = [
  {
    title: "4-Holder Document Unification",
    body: "Brings together scattered records held by the Village Accountant (VAO Adangal), Taluk Office (Patta/Chitta & FMB), Document Writer / Sub-Registrar (Mother Deeds & EC), and Family / Lawyer (Koorchits, notices, and memos).",
  },
  {
    title: "Plain-Language Tamil + English Family Reader",
    body: "Translates faded, handwritten, and bilingual land papers into clear English and Tamil summaries so elderly owners and out-of-station family members understand every claim without legal jargon.",
  },
  {
    title: "Co-Heir Inclusion & Participation Tracking",
    body: "Identifies resident, domestic-absent, overseas, and omitted branch heirs, generates EN/TA consensus briefs, and lets families add missing co-heirs or record discussion progress live.",
  },
  {
    title: "Clear Revenue Authority & Civil Court Boundary",
    body: "Landtitle AI organizes facts, scores readiness across Fair Sale, Proper Inheritance, and Bank Pledge, and drafts petitions and dossiers—while final title and boundary decisions always rest with Revenue Authorities and Civil Courts.",
  },
];

const HERO_HOLDERS = [
  "Village Accountant (VAO Adangal)",
  "Taluk Office (Patta, Chitta & FMB)",
  "Document Writer / Sub-Registrar (Deeds & EC)",
  "Family / Lawyer (Koorchits & Notices)",
];

export function CasesView({
  bundles,
  savedCases,
  useCachedRun,
  onToggleCachedRun,
  onOpenBundle,
  onOpenSavedCase,
  onDeleteSavedCase,
  onOpenUpload,
  errorBanner,
}: CasesViewProps) {
  const [openAccordion, setOpenAccordion] = useState<number | null>(0);
  const firstBundleId = bundles[0]?.bundle_id;

  return (
    <div className="mx-auto max-w-6xl px-4 pb-20 pt-8 sm:px-6">
      {/* Balanced 2-Column Hero with 2 Blurred Ambient Blobs */}
      <section className="relative overflow-hidden rounded-3xl border border-[#E7E5E4]/80 bg-white/60 px-6 py-12 sm:px-10 sm:py-14 shadow-soft">
        <div
          aria-hidden="true"
          className="animate-float-slow pointer-events-none absolute -left-16 -top-16 h-64 w-64 rounded-full bg-[#FFE4E1] opacity-60 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="animate-float-slow-reverse pointer-events-none absolute -bottom-20 -right-12 h-72 w-72 rounded-full bg-[#E6E6FA] opacity-60 blur-3xl"
        />

        <div className="relative z-10 grid grid-cols-1 items-center gap-8 lg:grid-cols-12">
          <div className="lg:col-span-7">
            <span className="inline-flex items-center gap-2 rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-3.5 py-1 text-xs font-medium text-[#78716C]">
              Tamil Nadu Land Record Workbench · EN / தமிழ்
            </span>

            <h1 className="mt-5 font-display text-[40px] font-semibold leading-[1.08] tracking-tight text-[#292524] sm:text-[54px]">
              Turn entangled land papers into{" "}
              <span className="font-hand text-[1.22em] font-normal text-[#292524]">
                readable
              </span>{" "}
              family clarity.
            </h1>

            <p className="mt-4 max-w-[540px] text-[15px] leading-relaxed text-[#78716C]">
              Unify scattered revenue, registration, survey, and family papers side-by-side, surface hidden co-heir or boundary gaps, and prepare structured petitions and dossiers.
            </p>

            <div className="mt-7 flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={!firstBundleId}
                onClick={() => firstBundleId && onOpenBundle(firstBundleId)}
                className="inline-flex items-center gap-2 rounded-full bg-[#FFB7B2] px-6 py-3 text-sm font-semibold text-[#292524] transition-transform duration-150 hover:scale-[1.02] disabled:cursor-not-allowed disabled:opacity-50"
              >
                <span>Open Sample Case</span>
                <ArrowRight className="h-4 w-4" />
              </button>

              <button
                type="button"
                onClick={onOpenUpload}
                className="inline-flex items-center gap-2 rounded-full border border-[#E7E5E4] bg-white px-6 py-3 text-sm font-medium text-[#292524] transition-colors hover:bg-[#F6F4EE]"
              >
                <Upload className="h-4 w-4" />
                <span>Upload Family Papers</span>
              </button>
            </div>
          </div>

          {/* Right: Subtle Translucent Summary Card */}
          <div className="lg:col-span-5">
            <div className="rounded-3xl border border-[#E7E5E4] bg-white/85 p-6 backdrop-blur-md shadow-soft">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-[#C5DAC5] bg-[#E8EFE8] px-3 py-1 text-xs font-semibold text-[#1F5132]">
                  <Layers className="h-3.5 w-3.5" />
                  <span>4 Record Holders</span>
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-3 py-1 text-xs font-medium text-[#292524] whitespace-nowrap">
                  <Languages className="h-3.5 w-3.5 text-[#78716C]" />
                  <span>EN / தமிழ் Clarity</span>
                </span>
              </div>

              <ul className="mt-4 space-y-2 text-xs text-[#292524]">
                {HERO_HOLDERS.map((holder, idx) => (
                  <li
                    key={holder}
                    className="flex items-center gap-2.5 rounded-xl border border-[#E7E5E4]/80 bg-[#FDFCF8] px-3 py-2"
                  >
                    <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#FFB7B2]/50 text-[11px] font-semibold text-[#292524] tabular-nums">
                      {idx + 1}
                    </span>
                    <span className="font-medium">{holder}</span>
                  </li>
                ))}
              </ul>

              <div className="mt-4 flex items-center gap-2 rounded-2xl border border-[#D4CEE6] bg-[#EFEDF4]/70 px-3.5 py-2.5 text-xs text-[#433878]">
                <Scale className="h-4 w-4 shrink-0" />
                <span>
                  <strong>Revenue / Court Boundary:</strong> AI prepares briefs & dossiers; authorities decide title.
                </span>
              </div>
            </div>
          </div>
        </div>
      </section>

      {errorBanner && (
        <div
          role="alert"
          className="mt-6 rounded-2xl border border-[#FCA5A5] bg-[#FEE2E2] px-5 py-3 text-sm font-medium text-[#991B1B]"
        >
          {errorBanner}
        </div>
      )}

      {/* Responsive 4-Card Case Record Sets Grid (Zero Horizontal Clipping) */}
      <section className="mt-12">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-[24px] font-medium tracking-tight text-[#292524]">
              Case Record Sets
            </h2>
            <p className="text-sm text-[#78716C]">
              Select a multi-document Tamil Nadu bundle to run blindly through all 5 agents.
            </p>
          </div>

          <label className="inline-flex cursor-pointer items-center gap-2 rounded-full border border-[#E7E5E4] bg-white px-3.5 py-1.5 text-xs font-medium text-[#78716C] shadow-sm">
            <input
              type="checkbox"
              checked={useCachedRun}
              onChange={(e) => onToggleCachedRun(e.target.checked)}
              className="h-3.5 w-3.5 accent-[#292524]"
            />
            <span>Use cached run (fast demo)</span>
          </label>
        </div>

        <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {bundles.map((bundle) => {
            const loc = bundle.jurisdiction
              ? standardizeDistrictName(
                  `${bundle.jurisdiction.taluk}, ${bundle.jurisdiction.district}`
                )
              : "Tamil Nadu";
            return (
              <button
                key={bundle.bundle_id}
                type="button"
                onClick={() => onOpenBundle(bundle.bundle_id)}
                className="group flex h-[160px] flex-col justify-between rounded-3xl border border-[#E7E5E4] bg-white p-5 text-left shadow-soft transition-all duration-150 hover:-translate-y-0.5 hover:border-[#FFB7B2]"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-[13px] font-medium text-[#78716C]">
                      {loc}
                    </p>
                    <p className="text-[12px] text-[#78716C] tabular-nums whitespace-nowrap">
                      {bundle.document_count} documents
                    </p>
                  </div>
                  <span className="shrink-0 whitespace-nowrap rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-2.5 py-0.5 text-[11px] font-medium text-[#292524]">
                    EN / TA
                  </span>
                </div>

                <div className="flex items-end justify-between gap-2">
                  <span className="text-[18px] font-semibold leading-snug text-[#292524] transition-colors group-hover:text-[#92400E]">
                    {bundle.display_name}
                  </span>
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#F6F4EE] text-[#292524] transition-colors group-hover:bg-[#FFB7B2]">
                    <ArrowRight className="h-4 w-4" />
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Saved Cases List */}
      <section className="mt-12">
        <h2 className="text-[24px] font-medium tracking-tight text-[#292524]">
          Saved Workspace Cases
        </h2>
        <p className="text-sm text-[#78716C]">
          Reopen previously analyzed cases or custom family uploads persisted in SQLite.
        </p>

        {savedCases.length === 0 ? (
          <div className="mt-4 rounded-2xl border border-dashed border-[#D6D3D1] bg-[#F6F4EE]/50 px-6 py-8 text-center text-sm text-[#78716C]">
            No saved cases yet. Open a Case Record Set above or click <strong>Upload Family Papers</strong>.
          </div>
        ) : (
          <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
            {savedCases.map((c) => {
              const shortId = c.case_id.slice(-4).toLowerCase();
              const modeLabel = c.bundle_id ? "Record Set" : "Upload";
              const tsLabel = formatCaseTimestamp(c.created_at);
              return (
                <div
                  key={c.case_id}
                  className="flex items-center justify-between gap-3 rounded-2xl border border-[#E7E5E4] bg-white px-5 py-4 shadow-soft"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="truncate text-[15px] font-semibold text-[#292524]">
                        {safeNeutralTitle(c.case_name)}
                      </p>
                      <span className="shrink-0 rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-2 py-0.5 text-[10px] font-semibold text-[#78716C] tabular-nums">
                        #{shortId}
                      </span>
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-[#78716C]">
                      <span className="rounded-full border border-[#E7E5E4] bg-[#FDFCF8] px-2 py-0.5 text-[10px] font-medium text-[#292524]">
                        {modeLabel}
                      </span>
                      <span className="tabular-nums">{c.document_count} docs</span>
                      {tsLabel && (
                        <>
                          <span>·</span>
                          <span className="tabular-nums">{tsLabel}</span>
                        </>
                      )}
                      <span
                        className={`rounded-full border px-2 py-0.5 font-medium ${readinessBadgeClasses(
                          c.latest_overall_status || c.status
                        )}`}
                      >
                        {c.latest_score != null
                          ? `${c.latest_score}/100 · ${formatOverallStatusLabel(
                              c.latest_overall_status
                            )}`
                          : c.status}
                      </span>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => onOpenSavedCase(c.case_id)}
                      className="inline-flex items-center gap-1.5 rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-3.5 py-1.5 text-xs font-medium text-[#292524] hover:bg-[#FFB7B2]/60"
                    >
                      <FolderOpen className="h-3.5 w-3.5" />
                      <span>Open</span>
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete ${safeNeutralTitle(c.case_name)}`}
                      onClick={() => onDeleteSavedCase(c.case_id)}
                      className="rounded-full border border-[#E7E5E4] bg-white p-1.5 text-[#78716C] hover:border-[#FCA5A5] hover:bg-[#FEE2E2] hover:text-[#991B1B]"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* How It Works Accordion */}
      <section className="mt-12">
        <h2 className="text-[24px] font-medium tracking-tight text-[#292524]">
          How It Works
        </h2>
        <div className="mt-4 space-y-3">
          {HOW_IT_WORKS.map((item, idx) => {
            const isOpen = openAccordion === idx;
            return (
              <div
                key={item.title}
                className="rounded-2xl border border-[#E7E5E4] bg-white shadow-soft"
              >
                <button
                  type="button"
                  onClick={() => setOpenAccordion(isOpen ? null : idx)}
                  aria-expanded={isOpen}
                  className="flex w-full items-center justify-between gap-4 px-5 py-4 text-left"
                >
                  <span className="text-[15px] font-semibold text-[#292524]">
                    {item.title}
                  </span>
                  <Plus
                    className={`h-4 w-4 shrink-0 text-[#78716C] transition-transform duration-300 ${
                      isOpen ? "rotate-45 text-[#292524]" : ""
                    }`}
                  />
                </button>
                <div className="accordion-content" data-open={isOpen}>
                  <div className="accordion-inner">
                    <p className="border-t border-[#E7E5E4]/80 px-5 pb-4 pt-3 text-sm leading-relaxed text-[#78716C]">
                      {item.body}
                    </p>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
