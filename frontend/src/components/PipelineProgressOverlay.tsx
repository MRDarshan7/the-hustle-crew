import { CheckCircle2, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";

interface PipelineProgressOverlayProps {
  visible: boolean;
  title?: string;
  subtitle?: string;
}

const STAGES = [
  "Agent 1 — Reading Tamil & English papers and building family summaries",
  "Agent 2 — Reconstructing hand-to-hand title lineage & co-heir branches",
  "Agent 3 — Checking survey extents, boundaries, EC entries & kist math",
  "Agent 4 — Drafting EN/TA co-heir brief, petitions & court dossier",
  "Agent 5 — Computing 3-pillar Fair Sale, Inheritance & Bank Pledge readiness",
];

export function PipelineProgressOverlay({
  visible,
  title = "Analyzing Land Record Bundle",
  subtitle = "Running the live 5-agent backend pipeline. Please wait...",
}: PipelineProgressOverlayProps) {
  const [stageIdx, setStageIdx] = useState(0);

  useEffect(() => {
    if (!visible) {
      setStageIdx(0);
      return;
    }
    const id = window.setInterval(() => {
      setStageIdx((prev) => (prev < STAGES.length - 1 ? prev + 1 : prev));
    }, 3500);
    return () => window.clearInterval(id);
  }, [visible]);

  if (!visible) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={title}
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#292524]/30 px-4 backdrop-blur-sm"
    >
      <div className="w-full max-w-lg rounded-3xl border border-[#E7E5E4] bg-[#FDFCF8] p-7 shadow-nav">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-full bg-[#FFB7B2]/60 text-[#292524]">
            <Loader2 className="h-5 w-5 animate-spin" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-[#292524]">{title}</h2>
            <p className="text-sm text-[#78716C]">{subtitle}</p>
          </div>
        </div>

        <ol className="mt-6 space-y-2.5">
          {STAGES.map((label, idx) => {
            const isDone = idx < stageIdx;
            const isCurrent = idx === stageIdx;
            return (
              <li
                key={label}
                className={`flex items-start gap-3 rounded-2xl border px-3.5 py-2.5 text-sm transition-colors ${
                  isCurrent
                    ? "border-[#FFB7B2] bg-[#FFE4E1]/40 text-[#292524]"
                    : isDone
                    ? "border-[#C5DAC5] bg-[#E8EFE8]/70 text-[#1F5132]"
                    : "border-[#E7E5E4] bg-white text-[#78716C]"
                }`}
              >
                <span className="mt-0.5 shrink-0">
                  {isDone ? (
                    <CheckCircle2 className="h-4 w-4 text-[#1F5132]" />
                  ) : isCurrent ? (
                    <Loader2 className="h-4 w-4 animate-spin text-[#292524]" />
                  ) : (
                    <span className="inline-block h-4 w-4 rounded-full border border-[#D6D3D1]" />
                  )}
                </span>
                <span className="leading-snug">{label}</span>
              </li>
            );
          })}
        </ol>
      </div>
    </div>
  );
}
