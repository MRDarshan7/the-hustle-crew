import {
  AlertCircle,
  ExternalLink,
  FileText,
  Image as ImageIcon,
  Plus,
  RotateCcw,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useMemo, useState } from "react";
import { resolvePreviewUrl } from "../api";
import type {
  CaseDetail,
  CaseDocumentRecord,
  ExtractedExtent,
  SiloCompleteness,
  SiloType,
} from "../types";
import {
  SILO_LABELS,
  SILO_ORDER,
  readinessBadgeClasses,
  stripCaseSetPrefix,
} from "../utils/display";

interface DocumentLockerViewProps {
  activeCase: CaseDetail;
}

type ReaderLangMode = "en" | "ta" | "both";

function isPdfUrl(url: string | null, alias: string): boolean {
  if (alias.toLowerCase().endsWith(".pdf")) return true;
  if (url && url.toLowerCase().includes(".pdf")) return true;
  return false;
}

function formatExtentClean(extent?: ExtractedExtent | null): string {
  if (!extent) return "—";
  const raw = extent.raw_text?.trim();
  if (raw) {
    if (extent.acres != null && !raw.toLowerCase().includes("acre")) {
      return `${extent.acres} Acres (${raw})`;
    }
    return raw;
  }
  const parts: string[] = [];
  if (extent.acres != null) parts.push(`${extent.acres} Acres`);
  if (extent.hectares != null) parts.push(`${extent.hectares} Ha`);
  return parts.join(" / ") || "—";
}

function isRoutineSignatureBoilerplate(note: string): boolean {
  const trimmed = note.trim();
  if (!trimmed) return true;
  if (/^sd\/-\s*/i.test(trimmed) && trimmed.length < 45) return true;
  if (/^lti\s+(vendor|executant|buyer|seller)/i.test(trimmed)) return true;
  if (/^vendor\s*\/\s*விற்பனையாளர்:/i.test(trimmed)) return true;
  if (/^இ\.கை\.ரேகை\s*\/\s*lti/i.test(trimmed)) return true;
  return false;
}

export function DocumentLockerView({ activeCase }: DocumentLockerViewProps) {
  const docs = activeCase.documents;
  const [selectedDocId, setSelectedDocId] = useState<string>(
    docs[0]?.neutral_alias ?? ""
  );
  const [langMode, setLangMode] = useState<ReaderLangMode>("both");
  const [zoom, setZoom] = useState<number>(1);
  const [openGlossaryIdx, setOpenGlossaryIdx] = useState<number | null>(0);
  const [activeSiloFilter, setActiveSiloFilter] = useState<SiloType | "ALL">("ALL");

  const selectedDoc: CaseDocumentRecord | undefined = useMemo(
    () =>
      docs.find((d) => d.neutral_alias === selectedDocId) ?? docs[0],
    [docs, selectedDocId]
  );

  const siloCards: SiloCompleteness[] = useMemo(() => {
    const existing = activeCase.latest_audit?.silo_completeness;
    if (existing && existing.length > 0) return existing;
    return SILO_ORDER.map((silo) => {
      const matching = docs.filter((d) => d.silo === silo);
      return {
        silo,
        present_files: matching.map((d) => d.neutral_alias),
        missing_expected_docs: [],
        completeness_status: matching.length > 0 ? "COMPLETE" : "MISSING",
      };
    });
  }, [activeCase.latest_audit?.silo_completeness, docs]);

  const groupedDocs = useMemo(() => {
    const silosToShow =
      activeSiloFilter === "ALL" ? SILO_ORDER : [activeSiloFilter];
    return silosToShow.map((silo) => ({
      silo,
      label: SILO_LABELS[silo],
      items: docs.filter((d) => (d.silo ?? "FAMILY_LAWYER") === silo),
    }));
  }, [activeSiloFilter, docs]);

  const previewUrl = selectedDoc
    ? resolvePreviewUrl(selectedDoc.static_url)
    : null;
  const isPdf = selectedDoc
    ? isPdfUrl(previewUrl, selectedDoc.neutral_alias)
    : false;
  const ext = selectedDoc?.extraction;
  const fields = ext?.extracted_fields;
  const summary = selectedDoc?.family_summary;
  const isInformalNote =
    ext?.document_type === "FAMILY_KOORCHIT" ||
    ext?.document_type === "PRIVATE_SALE_MEMO" ||
    ext?.document_type === "VAO_ADANGAL";

  const meaningfulMarginNotes = useMemo(() => {
    const raw = fields?.handwritten_margin_notes ?? [];
    const filtered = raw.filter((n) => !isRoutineSignatureBoilerplate(n));
    return filtered.length > 0 ? filtered : raw;
  }, [fields?.handwritten_margin_notes]);

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 pb-20 pt-6 sm:px-6">
      {/* 4-Holder Completeness Strip */}
      <section aria-label="4-Holder Completeness">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-[22px] font-medium tracking-tight text-[#292524]">
              4-Holder Document Locker
            </h2>
            <p className="text-xs text-[#78716C]">
              Click any holder card to filter records, or pick a neutral document below to inspect its scan and EN/TA summary.
            </p>
          </div>
          {activeSiloFilter !== "ALL" && (
            <button
              type="button"
              onClick={() => setActiveSiloFilter("ALL")}
              className="rounded-full border border-[#E7E5E4] bg-white px-3 py-1 text-xs font-medium text-[#292524] hover:bg-[#F6F4EE]"
            >
              Show all 4 holders
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {siloCards.map((card) => {
            const isSelected = activeSiloFilter === card.silo;
            const badgeStyle =
              card.completeness_status === "COMPLETE" ||
              card.completeness_status === "OPTIONAL_NONE_PRESENT"
                ? readinessBadgeClasses("COMPLETE")
                : readinessBadgeClasses("PARTIAL");
            return (
              <button
                key={card.silo}
                type="button"
                onClick={() =>
                  setActiveSiloFilter(isSelected ? "ALL" : card.silo)
                }
                className={`rounded-2xl border bg-white p-4 text-left shadow-soft transition-all ${
                  isSelected
                    ? "border-[#292524] ring-1 ring-[#292524]"
                    : "border-[#E7E5E4] hover:border-[#FFB7B2]"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="text-sm font-semibold text-[#292524]">
                    {SILO_LABELS[card.silo]}
                  </span>
                  <span
                    className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${badgeStyle}`}
                  >
                    {card.completeness_status === "OPTIONAL_NONE_PRESENT"
                      ? "OPTIONAL"
                      : card.completeness_status}
                  </span>
                </div>
                <p className="mt-2 text-xs font-medium text-[#78716C] tabular-nums">
                  {card.present_files.length} document
                  {card.present_files.length === 1 ? "" : "s"} present
                </p>
                {card.missing_expected_docs.length > 0 && (
                  <p className="mt-1.5 text-[11px] text-[#92400E]">
                    Missing: {card.missing_expected_docs.join(", ")}
                  </p>
                )}
              </button>
            );
          })}
        </div>
      </section>

      {/* Split-Pane Workspace (5 Left Sticky / 7 Right Reader) */}
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-12">
        {/* Left Pane: Sticky Silo List + Viewer + Glossary */}
        <section className="space-y-4 lg:sticky lg:top-24 lg:col-span-5">
          <div className="rounded-2xl border border-[#E7E5E4] bg-white p-4 shadow-soft">
            <h3 className="text-sm font-semibold text-[#292524]">
              Case Documents
            </h3>
            <div className="mt-3 space-y-3">
              {groupedDocs.map((group) =>
                group.items.length === 0 ? null : (
                  <div key={group.silo}>
                    <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#78716C]">
                      {group.label}
                    </p>
                    <div className="space-y-1.5">
                      {group.items.map((doc) => {
                        const isActive =
                          selectedDoc?.neutral_alias === doc.neutral_alias;
                        const pdfFlag = isPdfUrl(null, doc.neutral_alias);
                        const cleanTitle = stripCaseSetPrefix(doc.display_label);
                        return (
                          <button
                            key={doc.neutral_alias}
                            type="button"
                            onClick={() => {
                              setSelectedDocId(doc.neutral_alias);
                              setZoom(1);
                              setOpenGlossaryIdx(0);
                            }}
                            className={`flex w-full items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left text-xs transition-colors ${
                              isActive
                                ? "border-[#292524] bg-[#F6F4EE] font-semibold text-[#292524]"
                                : "border-[#E7E5E4] bg-white text-[#292524] hover:bg-[#F6F4EE]/60"
                            }`}
                          >
                            <span className="flex min-w-0 items-center gap-2">
                              {pdfFlag ? (
                                <FileText className="h-3.5 w-3.5 shrink-0 text-[#433878]" />
                              ) : (
                                <ImageIcon className="h-3.5 w-3.5 shrink-0 text-[#1F5132]" />
                              )}
                              <span className="leading-snug">{cleanTitle}</span>
                            </span>
                            <span className="shrink-0 rounded-full border border-[#E7E5E4] bg-white px-2 py-0.5 text-[10px] font-medium text-[#78716C] tabular-nums">
                              {doc.neutral_alias}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )
              )}
            </div>
          </div>

          {/* Inline Document Viewer */}
          <div className="rounded-2xl border border-[#E7E5E4] bg-white p-4 shadow-soft">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E7E5E4] pb-3">
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-[#292524]">
                  {selectedDoc
                    ? stripCaseSetPrefix(selectedDoc.display_label)
                    : "Document Preview"}
                </p>
                <p className="text-xs text-[#78716C] tabular-nums">
                  {selectedDoc?.neutral_alias}
                  {selectedDoc?.cache_hit ? " · SHA-256 cached" : ""}
                </p>
              </div>

              <div className="flex items-center gap-1.5">
                {!isPdf && previewUrl && (
                  <>
                    <button
                      type="button"
                      aria-label="Zoom out"
                      onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.2).toFixed(1)))}
                      className="rounded-full border border-[#E7E5E4] bg-white p-1.5 text-[#292524] hover:bg-[#F6F4EE]"
                    >
                      <ZoomOut className="h-3.5 w-3.5" />
                    </button>
                    <span className="min-w-[44px] text-center text-xs font-medium text-[#78716C] tabular-nums">
                      {Math.round(zoom * 100)}%
                    </span>
                    <button
                      type="button"
                      aria-label="Zoom in"
                      onClick={() => setZoom((z) => Math.min(2.4, +(z + 0.2).toFixed(1)))}
                      className="rounded-full border border-[#E7E5E4] bg-white p-1.5 text-[#292524] hover:bg-[#F6F4EE]"
                    >
                      <ZoomIn className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      aria-label="Reset zoom"
                      onClick={() => setZoom(1)}
                      className="rounded-full border border-[#E7E5E4] bg-white p-1.5 text-[#292524] hover:bg-[#F6F4EE]"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                    </button>
                  </>
                )}

                {previewUrl && (
                  <a
                    href={previewUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-full border border-[#E7E5E4] bg-[#F6F4EE] px-3 py-1 text-xs font-medium text-[#292524] hover:bg-[#FFB7B2]/50"
                  >
                    <span>Open</span>
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
            </div>

            <div className="mt-3 overflow-auto rounded-xl border border-[#E7E5E4] bg-[#F6F4EE] p-2">
              {!previewUrl ? (
                <div className="flex h-[560px] items-center justify-center text-sm text-[#78716C]">
                  No preview URL available for this document.
                </div>
              ) : isPdf ? (
                <object
                  data={previewUrl}
                  type="application/pdf"
                  className="h-[580px] w-full rounded-lg bg-white"
                >
                  <iframe
                    src={previewUrl}
                    title={selectedDoc?.display_label ?? "PDF Preview"}
                    className="h-[580px] w-full rounded-lg bg-white"
                  />
                </object>
              ) : (
                <div className="flex min-h-[560px] items-start justify-center overflow-auto">
                  <img
                    src={previewUrl}
                    alt={selectedDoc?.display_label ?? "Land record scan"}
                    style={{ width: `${Math.round(zoom * 100)}%` }}
                    className="max-w-none rounded-lg border border-[#E7E5E4] bg-white object-contain shadow-sm transition-all duration-150"
                  />
                </div>
              )}
            </div>
          </div>

          {/* Revenue & Legal Term Glossary moved neatly under the viewer */}
          {summary && summary.key_terms_explained.length > 0 && (
            <div className="rounded-2xl border border-[#E7E5E4] bg-white p-4 shadow-soft">
              <h3 className="text-sm font-semibold text-[#292524]">
                Revenue & Legal Term Glossary
              </h3>
              <div className="mt-3 space-y-2">
                {summary.key_terms_explained.map((item, idx) => {
                  const isOpen = openGlossaryIdx === idx;
                  return (
                    <div
                      key={`${item.term}-${idx}`}
                      className="rounded-2xl border border-[#E7E5E4] bg-[#FDFCF8]"
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setOpenGlossaryIdx(isOpen ? null : idx)
                        }
                        aria-expanded={isOpen}
                        className="flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left text-xs font-semibold text-[#292524]"
                      >
                        <span>{item.term}</span>
                        <Plus
                          className={`h-3.5 w-3.5 shrink-0 text-[#78716C] transition-transform duration-300 ${
                            isOpen ? "rotate-45 text-[#292524]" : ""
                          }`}
                        />
                      </button>
                      <div className="accordion-content" data-open={isOpen}>
                        <div className="accordion-inner">
                          <div className="border-t border-[#E7E5E4] px-4 pb-3 pt-2.5 text-xs text-[#78716C]">
                            <p className="leading-relaxed">{item.explanation_en}</p>
                            {item.explanation_ta && (
                              <p className="font-tamil mt-2 text-[#292524]">
                                {item.explanation_ta}
                              </p>
                            )}
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </section>

        {/* Right Pane: Wider EN/TA Family Reader + Structured Fields Table */}
        <section className="space-y-4 lg:col-span-7">
          <div className="rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-soft">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E7E5E4] pb-3.5">
              <div>
                <h3 className="text-base font-semibold text-[#292524]">
                  Plain-Language Family Reader
                </h3>
                <p className="text-xs text-[#78716C]">
                  {ext
                    ? `Detected: ${ext.document_type.replace(/_/g, " ")} · Languages: ${ext.language_detected.join(", ").toUpperCase() || "EN"}`
                    : "Run analysis to view extracted plain-language reading"}
                </p>
              </div>

              <div className="inline-flex rounded-full border border-[#E7E5E4] bg-[#F6F4EE] p-0.5">
                {(
                  [
                    { id: "en", label: "English" },
                    { id: "ta", label: "தமிழ்" },
                    { id: "both", label: "Side-by-Side" },
                  ] as Array<{ id: ReaderLangMode; label: string }>
                ).map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => setLangMode(m.id)}
                    className={`rounded-full px-3 py-1 text-xs font-medium transition-colors ${
                      langMode === m.id
                        ? "bg-[#292524] text-white"
                        : "text-[#78716C] hover:text-[#292524]"
                    }`}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            </div>

            {!summary ? (
              <div className="mt-4 rounded-2xl bg-[#F6F4EE] p-5 text-sm text-[#78716C]">
                Plain-language EN/TA family summary is not available yet for this document.
              </div>
            ) : (
              <div
                className={`mt-4 rounded-2xl border border-[#E7E5E4] bg-[#FDFCF8] p-5 ${
                  isInformalNote ? "-rotate-[0.6deg] shadow-soft" : ""
                }`}
              >
                <div
                  className={`grid gap-5 ${
                    langMode === "both" ? "grid-cols-1 md:grid-cols-2" : "grid-cols-1"
                  }`}
                >
                  {(langMode === "en" || langMode === "both") && (
                    <div>
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-[#78716C]">
                        Purpose (English)
                      </p>
                      <p className="mt-1 text-sm font-semibold text-[#292524]">
                        {summary.document_purpose_en}
                      </p>

                      <div className="mt-3 border-t border-[#E7E5E4] pt-2.5">
                        <p className="text-[11px] font-semibold uppercase tracking-wider text-[#78716C]">
                          Plain Summary
                        </p>
                        <p className="mt-1 text-[14px] leading-[1.6] text-[#292524]">
                          {summary.plain_summary_en}
                        </p>
                      </div>
                    </div>
                  )}

                  {(langMode === "ta" || langMode === "both") && (
                    <div>
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-[#78716C]">
                        நோக்கம் (தமிழ்)
                      </p>
                      <p className="font-tamil mt-1 text-sm font-semibold text-[#292524]">
                        {summary.document_purpose_ta}
                      </p>

                      <div className="mt-3 border-t border-[#E7E5E4] pt-2.5">
                        <p className="font-tamil text-[11px] font-semibold uppercase tracking-wider text-[#78716C]">
                          எளிய சுருக்கம்
                        </p>
                        <p className="font-tamil mt-1 text-[14px] text-[#292524]">
                          {summary.plain_summary_ta}
                        </p>
                      </div>
                    </div>
                  )}
                </div>

                {isInformalNote && (
                  <div className="mt-4 flex items-center gap-2.5 pt-1">
                    <span className="h-[1px] w-8 bg-[#D6D3D1]" />
                    <span className="font-hand text-[24px] leading-none text-[#78716C]">
                      informal family / village paper
                    </span>
                  </div>
                )}
              </div>
            )}

            {/* Anomalies Observed */}
            {ext && ext.anomalies_observed.length > 0 && (
              <div className="mt-4 rounded-2xl border border-[#FCD34D] bg-[#FEF3C7]/60 p-3.5">
                <p className="flex items-center gap-1.5 text-xs font-semibold text-[#92400E]">
                  <AlertCircle className="h-3.5 w-3.5" />
                  <span>Document Observations</span>
                </p>
                <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-[#92400E]">
                  {ext.anomalies_observed.map((note, idx) => (
                    <li key={idx}>{note}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {/* Structured Extracted Fields Table (Always Level) */}
          {fields && (
            <div className="rounded-2xl border border-[#E7E5E4] bg-white p-5 shadow-soft">
              <h3 className="text-sm font-semibold text-[#292524]">
                Structured Extracted Fields
              </h3>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <tbody className="divide-y divide-[#E7E5E4]">
                    <tr>
                      <th className="w-40 py-2.5 pr-3 font-medium text-[#78716C]">
                        Document No.
                      </th>
                      <td className="py-2.5 font-medium text-[#292524] tabular-nums">
                        {fields.document_number || "—"}
                      </td>
                    </tr>
                    <tr>
                      <th className="py-2.5 pr-3 font-medium text-[#78716C]">
                        Date / SRO
                      </th>
                      <td className="py-2.5 text-[#292524] tabular-nums">
                        {[fields.registration_date, fields.sro_name]
                          .filter(Boolean)
                          .join(" · ") || "—"}
                      </td>
                    </tr>
                    <tr>
                      <th className="py-2.5 pr-3 font-medium text-[#78716C]">
                        Patta / Survey Nos.
                      </th>
                      <td className="py-2.5 text-[#292524] tabular-nums">
                        {[
                          fields.patta_number
                            ? `Patta ${fields.patta_number}`
                            : null,
                          fields.survey_numbers.length
                            ? `Survey: ${fields.survey_numbers.join(", ")}`
                            : null,
                          fields.old_survey_numbers.length
                            ? `Old: ${fields.old_survey_numbers.join(", ")}`
                            : null,
                          fields.resurvey_numbers.length
                            ? `Resurvey: ${fields.resurvey_numbers.join(", ")}`
                            : null,
                        ]
                          .filter(Boolean)
                          .join(" | ") || "—"}
                      </td>
                    </tr>
                    <tr>
                      <th className="py-2.5 pr-3 font-medium text-[#78716C]">
                        Extent
                      </th>
                      <td className="py-2.5 text-[#292524] tabular-nums">
                        {formatExtentClean(fields.extent)}
                      </td>
                    </tr>
                    <tr>
                      <th className="py-2.5 pr-3 align-top font-medium text-[#78716C]">
                        Parties
                      </th>
                      <td className="py-2.5 text-[#292524]">
                        {fields.parties.length === 0 ? (
                          "—"
                        ) : (
                          <ul className="space-y-1">
                            {fields.parties.map((p, idx) => (
                              <li key={idx}>
                                <span className="font-semibold">{p.name}</span>{" "}
                                <span className="text-[#78716C]">
                                  ({p.role}
                                  {p.status_note ? ` · ${p.status_note}` : ""})
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </td>
                    </tr>
                    <tr>
                      <th className="py-2.5 pr-3 align-top font-medium text-[#78716C]">
                        Boundaries (N/S/E/W)
                      </th>
                      <td className="py-2.5 text-[#292524]">
                        {fields.boundaries_nsew ? (
                          <div className="grid grid-cols-1 gap-1 sm:grid-cols-2">
                            <span>N: {fields.boundaries_nsew.north || "—"}</span>
                            <span>S: {fields.boundaries_nsew.south || "—"}</span>
                            <span>E: {fields.boundaries_nsew.east || "—"}</span>
                            <span>W: {fields.boundaries_nsew.west || "—"}</span>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                    </tr>
                    {fields.encumbrance_entries.length > 0 && (
                      <tr>
                        <th className="py-2.5 pr-3 align-top font-medium text-[#78716C]">
                          Encumbrance Entries
                        </th>
                        <td className="py-2.5 text-[#292524]">
                          <ul className="space-y-1">
                            {fields.encumbrance_entries.map((enc, idx) => (
                              <li key={idx} className="tabular-nums">
                                <span className="font-semibold">
                                  {enc.doc_no_year}
                                </span>{" "}
                                — {enc.nature} ({enc.executant} → {enc.claimant})
                                {enc.amount_inr != null
                                  ? ` · Rs. ${enc.amount_inr.toLocaleString("en-IN")}`
                                  : ""}{" "}
                                <span
                                  className={`ml-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                    enc.discharge_recorded
                                      ? "bg-[#E8EFE8] text-[#1F5132]"
                                      : "bg-[#FEE2E2] text-[#991B1B]"
                                  }`}
                                >
                                  {enc.discharge_recorded
                                    ? "Discharged"
                                    : "Active / Uncancelled"}
                                </span>
                              </li>
                            ))}
                          </ul>
                        </td>
                      </tr>
                    )}
                    {meaningfulMarginNotes.length > 0 && (
                      <tr>
                        <th className="py-2.5 pr-3 align-top font-medium text-[#78716C]">
                          Margin / Tamil Notes
                        </th>
                        <td className="font-tamil py-2.5 text-[#292524]">
                          <ul className="list-disc space-y-1 pl-4">
                            {meaningfulMarginNotes.map((n, idx) => (
                              <li key={idx}>{n}</li>
                            ))}
                          </ul>
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
