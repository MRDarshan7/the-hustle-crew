import { AlertCircle, CheckCircle2, Lock, ShieldCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { UploadProgressInfo } from "../api";
import type { EncryptionSummary } from "../types";

interface EncryptingOverlayProps {
  visible: boolean;
  fileCount: number;
  uploadProgress: UploadProgressInfo | null;
  summary: EncryptionSummary | null;
  error: string | null;
  onComplete: () => void;
  onCloseError: () => void;
}

const COMPLETE_TRANSITION_MS = 120;

const SECURITY_STEPS = [
  {
    id: 1,
    title: "Validating Bytes & Stripping Paths",
    subtitle:
      "Magic-byte signature verification, folder paths removed, neutral aliases assigned",
  },
  {
    id: 2,
    title: "Per-File AES-256-GCM Envelope",
    subtitle:
      "Fresh 256-bit DEK & 96-bit nonce per document, bound to AAD = case_id|doc_id",
  },
  {
    id: 3,
    title: "Wrapping DEKs & Writing .enc Vault",
    subtitle: "DEKs wrapped with master KEK, writing encrypted .enc blobs to vault",
  },
  {
    id: 4,
    title: "In-Memory Decrypt Ready",
    subtitle: "Ready for RAM-only PDF rendering & 5-agent analysis",
  },
] as const;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function EncryptingOverlay({
  visible,
  fileCount,
  uploadProgress,
  summary,
  error,
  onComplete,
  onCloseError,
}: EncryptingOverlayProps) {
  const [, setDoneTick] = useState(false);
  const completedRef = useRef(false);
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;

  useEffect(() => {
    if (!visible || !summary || error) {
      completedRef.current = false;
      setDoneTick(false);
      return;
    }

    setDoneTick(true);
    if (!completedRef.current) {
      const finishTimer = window.setTimeout(() => {
        if (!completedRef.current) {
          completedRef.current = true;
          onCompleteRef.current();
        }
      }, COMPLETE_TRANSITION_MS);
      return () => window.clearTimeout(finishTimer);
    }
    return undefined;
  }, [visible, summary, error]);

  if (!visible) return null;

  const isInFlight = !summary && !error;
  const isUploadingBytes = isInFlight && uploadProgress?.phase === "uploading";
  const pct = uploadProgress?.percent ?? 0;

  const headerTitle = error
    ? "Upload Validation Failed"
    : !isInFlight
    ? "Vault Sealed · Starting Analysis"
    : isUploadingBytes
    ? "Uploading documents..."
    : "Sealing documents with AES-256-GCM...";

  const headerSubtitle = error
    ? "No unverified or unencrypted files were stored."
    : !isInFlight
    ? `${summary?.algorithm ?? "AES-256-GCM"} · AAD = ${
        summary?.aad_binding ?? "case_id|doc_id"
      }`
    : isUploadingBytes
    ? `${fileCount} ${fileCount === 1 ? "file" : "files"} · ${pct}%${
        uploadProgress && uploadProgress.totalBytes > 0
          ? ` (${formatBytes(uploadProgress.loadedBytes)} / ${formatBytes(
              uploadProgress.totalBytes
            )})`
          : ""
      }`
    : `Magic-byte check & per-file AES-256-GCM envelope (${fileCount} ${
        fileCount === 1 ? "file" : "files"
      })`;

  const transitChip =
    summary?.transit_mode === "https"
      ? "Transit: HTTPS"
      : "Transit: Local Dev HTTP (X25519MLKEM768 proxy ready)";

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Securing & Encrypting Uploaded Documents"
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#292524]/30 px-4 backdrop-blur-sm"
    >
      <div className="w-full max-w-xl rounded-3xl border border-[#E7E5E4] bg-[#FDFCF8] p-7 shadow-nav">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div
              className={`flex h-10 w-10 items-center justify-center rounded-full ${
                error
                  ? "bg-[#FEE2E2] text-[#991B1B]"
                  : "bg-[#FFB7B2]/70 text-[#292524]"
              }`}
            >
              {error ? (
                <AlertCircle className="h-5 w-5" />
              ) : (
                <Lock className={`h-5 w-5 ${isInFlight ? "animate-pulse" : ""}`} />
              )}
            </div>
            <div>
              <h2 className="text-lg font-semibold text-[#292524]">
                {headerTitle}
              </h2>
              <p className="text-xs text-[#78716C] tabular-nums">
                {headerSubtitle}
              </p>
            </div>
          </div>

          {summary && !error ? (
            <span className="shrink-0 rounded-full border border-[#C6DEC6] bg-[#E8EFE8] px-3 py-1 text-[11px] font-semibold text-[#166534] tabular-nums">
              {summary.total_encrypt_ms.toFixed(1)} ms
            </span>
          ) : isUploadingBytes ? (
            <span className="shrink-0 rounded-full border border-[#E7E5E4] bg-white px-3 py-1 text-[11px] font-semibold text-[#292524] tabular-nums">
              {pct}%
            </span>
          ) : null}
        </div>

        {isInFlight && (
          <div className="mt-4 h-2 w-full overflow-hidden rounded-full bg-[#F6F4EE]">
            {isUploadingBytes ? (
              <div
                className="h-full rounded-full bg-[#FFB7B2] transition-all duration-150"
                style={{ width: `${Math.max(4, pct)}%` }}
              />
            ) : (
              <div className="animate-wake-bar h-full w-2/5 rounded-full bg-[#FFB7B2]" />
            )}
          </div>
        )}

        {error ? (
          <div className="mt-5 space-y-4">
            <div
              role="alert"
              className="rounded-2xl border border-[#FCA5A5] bg-[#FEE2E2] px-4 py-3 text-xs font-medium text-[#991B1B]"
            >
              {error}
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={onCloseError}
                className="rounded-full bg-[#292524] px-5 py-2 text-xs font-semibold text-white hover:bg-[#1c1917]"
              >
                Close &amp; Return
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="mt-5 space-y-2.5">
              {SECURITY_STEPS.map((step) => {
                const isDone = Boolean(summary);
                const isRunning =
                  isInFlight &&
                  ((isUploadingBytes && step.id === 1) ||
                    (!isUploadingBytes && step.id >= 1 && step.id <= 3));

                let subtitle: string = step.subtitle;
                if (step.id === 3 && summary) {
                  subtitle = `Wrapped with master KEK (${summary.key_version}) · ${formatBytes(
                    summary.plaintext_bytes_total
                  )} → ${formatBytes(summary.ciphertext_bytes_total)} (.enc) in ${summary.total_encrypt_ms.toFixed(
                    1
                  )} ms`;
                }

                return (
                  <div
                    key={step.id}
                    className={`flex items-start justify-between gap-3 rounded-2xl border px-4 py-2.5 transition-colors ${
                      isDone
                        ? "border-[#C6DEC6] bg-[#E8EFE8]/60"
                        : isRunning
                        ? "border-[#FFB7B2] bg-[#FFE4E1]/40"
                        : "border-[#E7E5E4] bg-white"
                    }`}
                  >
                    <div className="flex items-start gap-3">
                      <div className="mt-0.5">
                        {isDone ? (
                          <CheckCircle2 className="h-4 w-4 text-[#166534]" />
                        ) : isRunning ? (
                          <Lock className="h-4 w-4 animate-pulse text-[#292524]" />
                        ) : (
                          <ShieldCheck className="h-4 w-4 text-[#A8A29E]" />
                        )}
                      </div>
                      <div>
                        <p className="text-xs font-semibold text-[#292524]">
                          {step.title}
                        </p>
                        <p className="mt-0.5 text-[11px] text-[#78716C]">
                          {subtitle}
                        </p>
                      </div>
                    </div>
                    <span className="shrink-0 text-[11px] font-medium text-[#78716C]">
                      {isDone ? "Done" : isRunning ? "Active" : "Queued"}
                    </span>
                  </div>
                );
              })}
            </div>

            {summary && (
              <>
                <div className="mt-4 flex flex-wrap gap-1.5">
                  <span className="rounded-full border border-[#C6DEC6] bg-[#E8EFE8] px-2.5 py-0.5 text-[11px] font-medium text-[#166534]">
                    {summary.enabled
                      ? "Storage: AES-256-GCM (.enc)"
                      : "Storage: Plaintext (Disabled)"}
                  </span>
                  <span className="rounded-full border border-[#E7E5E4] bg-white px-2.5 py-0.5 text-[11px] font-medium text-[#292524]">
                    {transitChip}
                  </span>
                  {summary.pqc_signing_ready && (
                    <span className="rounded-full border border-[#D4CEE6] bg-[#EFEDF4] px-2.5 py-0.5 text-[11px] font-medium text-[#433878]">
                      Signing: ML-DSA-65 Ready
                    </span>
                  )}
                </div>

                {summary.files.length > 0 && (
                  <div className="mt-4">
                    <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-[#78716C]">
                      Encrypted Files ({summary.files.length})
                    </p>
                    <ul className="max-h-36 space-y-1.5 overflow-y-auto rounded-2xl border border-[#E7E5E4] bg-white p-2.5">
                      {summary.files.map((f) => (
                        <li
                          key={f.neutral_alias}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-[#FDFCF8] px-2.5 py-1.5 text-[11px] text-[#292524]"
                        >
                          <div className="flex items-center gap-2">
                            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#166534]" />
                            <span className="font-medium">{f.neutral_alias}</span>
                            <span className="text-[#78716C] tabular-nums">
                              {formatBytes(f.size_bytes)} → {formatBytes(f.cipher_size_bytes)}
                            </span>
                          </div>
                          <div className="flex items-center gap-2 text-[#78716C] tabular-nums">
                            <span className="rounded bg-[#F6F4EE] px-1.5 py-0.5 font-mono text-[10px]">
                              nonce:{f.nonce_fingerprint}
                            </span>
                            <span>{f.encrypt_ms.toFixed(1)} ms</span>
                          </div>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            )}

            <p className="mt-4 text-[11px] leading-relaxed text-[#78716C]">
              Decrypted strictly in RAM for OCR; no plaintext temp files written to disk. Cloud OCR requires readable page pixels.
            </p>
          </>
        )}
      </div>
    </div>
  );
}
