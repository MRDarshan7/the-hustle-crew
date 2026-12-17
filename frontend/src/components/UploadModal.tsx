import { CheckCircle2, FileText, Loader2, UploadCloud, X } from "lucide-react";
import { useState, type DragEvent, type FormEvent } from "react";
import {
  ApiError,
  getCaseStatus,
  runCasePipeline,
  uploadCaseDocuments,
} from "../api";
import type { CaseDetail, StageProgressItem } from "../types";
import { formatDurationMs } from "../utils/display";

interface UploadModalProps {
  open: boolean;
  onClose: () => void;
  onCaseReady: (detail: CaseDetail) => void;
}

const STAGE_TITLES: Record<string, string> = {
  AGENT_1_EXTRACT: "Extracting EN/TA fields & family summaries",
  AGENT_2_LINEAGE: "Mapping lineage & co-heir branches",
  AGENT_3_AUDIT: "Auditing register discrepancies & matrix",
  AGENT_4_CURE: "Drafting cure plan, briefs & petitions",
  AGENT_5_SCORE: "Scoring 3-pillar title readiness",
};

export function UploadModal({ open, onClose, onCaseReady }: UploadModalProps) {
  const [files, setFiles] = useState<File[]>([]);
  const [caseTitle, setCaseTitle] = useState("");
  const [villageTaluk, setVillageTaluk] = useState("");
  const [isDragging, setIsDragging] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [uploadStage, setUploadStage] = useState<string>("Uploading files...");
  const [liveStages, setLiveStages] = useState<StageProgressItem[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (!open) return null;

  const appendFiles = (incoming: FileList | null) => {
    if (!incoming) return;
    const valid = Array.from(incoming).filter((f) =>
      /\.(pdf|png|jpe?g|webp)$/i.test(f.name)
    );
    if (valid.length === 0) {
      setErrorMsg("Only PDF, PNG, JPG, or WEBP land-record files are supported.");
      return;
    }
    setErrorMsg(null);
    setFiles((prev) => [...prev, ...valid]);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    appendFiles(e.dataTransfer.files);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (files.length === 0) {
      setErrorMsg("Please select at least one PDF or image file.");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    setLiveStages([]);
    setUploadStage("Uploading PDFs & scans safely to workspace...");

    const combinedTitle = [caseTitle.trim(), villageTaluk.trim()]
      .filter(Boolean)
      .join(" — ");

    let pollId: number | null = null;
    try {
      const created = await uploadCaseDocuments(
        files,
        combinedTitle || undefined
      );
      setUploadStage("Running live 5-agent analysis...");
      pollId = window.setInterval(() => {
        void getCaseStatus(created.case_id)
          .then((snap) => setLiveStages(snap.stage_progress))
          .catch(() => {});
      }, 700);

      const analyzed = await runCasePipeline(created.case_id, {
        useCache: false,
        forceReextract: false,
      });
      setFiles([]);
      setCaseTitle("");
      setVillageTaluk("");
      onCaseReady(analyzed);
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMsg(
          err.status === 503
            ? `Pipeline unavailable (${err.status}): ${err.detail}`
            : err.detail
        );
      } else {
        setErrorMsg(err instanceof Error ? err.message : "Upload failed.");
      }
    } finally {
      if (pollId !== null) window.clearInterval(pollId);
      setSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Upload Family Land Papers"
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#292524]/30 px-4 backdrop-blur-sm"
    >
      <div className="w-full max-w-xl rounded-3xl border border-[#E7E5E4] bg-[#FDFCF8] p-6 sm:p-8 shadow-nav">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-semibold text-[#292524]">
              Upload Family Land Papers
            </h2>
            <p className="mt-1 text-sm text-[#78716C]">
              Upload Sale Deeds, Patta/Chitta, VAO Adangal notes, EC extracts, FMB sketches, or legal notices (PDF/PNG).
            </p>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            aria-label="Close upload modal"
            className="rounded-full border border-[#E7E5E4] bg-white p-1.5 text-[#78716C] hover:text-[#292524] disabled:opacity-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-[#78716C]">
                Case Title (optional)
              </label>
              <input
                type="text"
                value={caseTitle}
                onChange={(e) => setCaseTitle(e.target.value)}
                disabled={submitting}
                placeholder="e.g., Family Ancestral Plot"
                className="w-full rounded-2xl border border-[#E7E5E4] bg-white px-3.5 py-2 text-sm text-[#292524] outline-none focus:border-[#292524]"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-[#78716C]">
                Village / Taluk (optional)
              </label>
              <input
                type="text"
                value={villageTaluk}
                onChange={(e) => setVillageTaluk(e.target.value)}
                disabled={submitting}
                placeholder="e.g., Madambakkam, Tambaram"
                className="w-full rounded-2xl border border-[#E7E5E4] bg-white px-3.5 py-2 text-sm text-[#292524] outline-none focus:border-[#292524]"
              />
            </div>
          </div>

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            className={`flex flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-7 text-center transition-colors ${
              isDragging
                ? "border-[#FFB7B2] bg-[#FFE4E1]/40"
                : "border-[#D6D3D1] bg-[#F6F4EE]/70"
            }`}
          >
            <UploadCloud className="h-8 w-8 text-[#78716C]" />
            <p className="mt-2 text-sm font-medium text-[#292524]">
              Drag and drop PDFs or scanned images here
            </p>
            <label className="mt-3 cursor-pointer rounded-full border border-[#E7E5E4] bg-white px-4 py-1.5 text-xs font-medium text-[#292524] shadow-sm hover:bg-[#F6F4EE]">
              Browse files
              <input
                type="file"
                multiple
                accept=".pdf,.png,.jpg,.jpeg,.webp"
                disabled={submitting}
                onChange={(e) => appendFiles(e.target.files)}
                className="hidden"
              />
            </label>
          </div>

          {files.length > 0 && (
            <ul className="max-h-36 space-y-1.5 overflow-y-auto rounded-2xl border border-[#E7E5E4] bg-white p-3">
              {files.map((f, idx) => (
                <li
                  key={`${f.name}-${idx}`}
                  className="flex items-center justify-between gap-2 text-xs text-[#292524]"
                >
                  <span className="flex items-center gap-2 truncate">
                    <FileText className="h-3.5 w-3.5 shrink-0 text-[#78716C]" />
                    <span className="truncate">{f.name}</span>
                  </span>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() =>
                      setFiles((prev) => prev.filter((_, i) => i !== idx))
                    }
                    className="text-[#78716C] hover:text-[#991B1B]"
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}

          {submitting && (
            <div className="space-y-2 rounded-2xl border border-[#D4CEE6] bg-[#EFEDF4]/60 p-3.5">
              <div className="flex items-center gap-2 text-xs font-semibold text-[#433878]">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>{uploadStage}</span>
              </div>
              {liveStages.length > 0 && (
                <ul className="space-y-1 pt-1 text-[11px] text-[#292524]">
                  {liveStages.map((s) => (
                    <li
                      key={s.stage}
                      className="flex items-center justify-between gap-2"
                    >
                      <span className="flex items-center gap-1.5 truncate">
                        {s.status === "DONE" || s.status === "CACHED" ? (
                          <CheckCircle2 className="h-3 w-3 shrink-0 text-[#1F5132]" />
                        ) : s.status === "RUNNING" ? (
                          <Loader2 className="h-3 w-3 shrink-0 animate-spin" />
                        ) : (
                          <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-full border border-[#A8A29E]" />
                        )}
                        <span className="truncate">
                          {STAGE_TITLES[s.stage] ?? s.stage}
                        </span>
                      </span>
                      <span className="shrink-0 text-[#78716C] tabular-nums">
                        {s.elapsed_ms != null
                          ? formatDurationMs(s.elapsed_ms)
                          : s.status}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {errorMsg && (
            <div
              role="alert"
              className="rounded-2xl border border-[#FCA5A5] bg-[#FEE2E2] px-4 py-2.5 text-xs font-medium text-[#991B1B]"
            >
              {errorMsg}
            </div>
          )}

          <div className="flex items-center justify-end gap-2.5 pt-2">
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="rounded-full border border-[#E7E5E4] bg-white px-5 py-2 text-sm font-medium text-[#292524] hover:bg-[#F6F4EE] disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting || files.length === 0}
              className="rounded-full bg-[#FFB7B2] px-6 py-2 text-sm font-semibold text-[#292524] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "Analyzing..." : `Upload & Run (${files.length})`}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
