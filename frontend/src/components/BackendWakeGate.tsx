import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { checkHealth } from "../api";
import type { HealthResponse } from "../types";

interface BackendWakeGateProps {
  children: ReactNode;
  onReady?: () => void;
}

const OVERLAY_DELAY_MS = 400;
const REQUEST_TIMEOUT_MS = 10_000;
const RETRY_DELAY_MS = 2_500;
const MAX_WAIT_MS = 95_000;
const VERIFIED_HOLD_MS = 350;

export function BackendWakeGate({ children, onReady }: BackendWakeGateProps) {
  const [gateOpen, setGateOpen] = useState(false);
  const [showOverlay, setShowOverlay] = useState(false);
  const [attempt, setAttempt] = useState(1);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [timedOut, setTimedOut] = useState(false);
  const [verifiedHealth, setVerifiedHealth] = useState<HealthResponse | null>(
    null
  );
  const [cycleId, setCycleId] = useState(0);

  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;
  const overlayShownRef = useRef(false);
  overlayShownRef.current = showOverlay;

  const openGate = useCallback(() => {
    setGateOpen(true);
    onReadyRef.current?.();
  }, []);

  useEffect(() => {
    if (gateOpen) return undefined;

    let cancelled = false;
    const startTime = Date.now();
    let activeController: AbortController | null = null;
    let overlayTimer: number | null = null;
    let retryTimer: number | null = null;
    let timeoutTimer: number | null = null;
    let holdTimer: number | null = null;
    let elapsedInterval: number | null = null;

    setShowOverlay(false);
    setAttempt(1);
    setElapsedSec(0);
    setTimedOut(false);
    setVerifiedHealth(null);

    overlayTimer = window.setTimeout(() => {
      if (!cancelled) {
        setShowOverlay(true);
      }
    }, OVERLAY_DELAY_MS);

    elapsedInterval = window.setInterval(() => {
      if (cancelled) return;
      const secs = Math.floor((Date.now() - startTime) / 1000);
      setElapsedSec(secs);
    }, 1000);

    const runAttempt = async (currentAttempt: number) => {
      if (cancelled) return;
      setAttempt(currentAttempt);

      const controller = new AbortController();
      activeController = controller;
      timeoutTimer = window.setTimeout(() => {
        controller.abort();
      }, REQUEST_TIMEOUT_MS);

      try {
        const health = await checkHealth(controller.signal);
        if (timeoutTimer !== null) {
          window.clearTimeout(timeoutTimer);
          timeoutTimer = null;
        }
        if (cancelled) return;

        if (overlayTimer !== null) {
          window.clearTimeout(overlayTimer);
          overlayTimer = null;
        }
        if (elapsedInterval !== null) {
          window.clearInterval(elapsedInterval);
          elapsedInterval = null;
        }

        if (!overlayShownRef.current) {
          openGate();
          return;
        }

        setVerifiedHealth(health);
        holdTimer = window.setTimeout(() => {
          if (!cancelled) {
            openGate();
          }
        }, VERIFIED_HOLD_MS);
      } catch {
        if (timeoutTimer !== null) {
          window.clearTimeout(timeoutTimer);
          timeoutTimer = null;
        }
        if (cancelled) return;

        const elapsedMs = Date.now() - startTime;
        if (elapsedMs >= MAX_WAIT_MS) {
          if (elapsedInterval !== null) {
            window.clearInterval(elapsedInterval);
            elapsedInterval = null;
          }
          setShowOverlay(true);
          setTimedOut(true);
          return;
        }

        retryTimer = window.setTimeout(() => {
          if (!cancelled) {
            void runAttempt(currentAttempt + 1);
          }
        }, RETRY_DELAY_MS);
      }
    };

    void runAttempt(1);

    return () => {
      cancelled = true;
      activeController?.abort();
      if (overlayTimer !== null) window.clearTimeout(overlayTimer);
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      if (timeoutTimer !== null) window.clearTimeout(timeoutTimer);
      if (holdTimer !== null) window.clearTimeout(holdTimer);
      if (elapsedInterval !== null) window.clearInterval(elapsedInterval);
    };
  }, [cycleId, gateOpen, openGate]);

  if (gateOpen) {
    return <>{children}</>;
  }

  // Wait silently up to 400 ms so fast local dev boots with zero flash
  if (!showOverlay) {
    return <div className="min-h-screen bg-[#FDFCF8]" />;
  }

  const statusText = verifiedHealth
    ? "API Ready — Entering Landtitle AI..."
    : timedOut
    ? "Backend startup is taking longer than expected."
    : elapsedSec >= 25
    ? "Initializing crypto & SQLite..."
    : elapsedSec >= 8
    ? "Container booting..."
    : "Connecting to API...";

  const encChipVerified = Boolean(
    verifiedHealth && verifiedHealth.encryption_enabled !== false
  );
  const pqcChipVerified = Boolean(verifiedHealth?.pqc_signing_ready);

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#FDFCF8] px-4 text-[#292524]">
      <div className="w-full max-w-md rounded-3xl border border-[#E7E5E4] bg-white p-7 shadow-nav">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div
              className={`flex h-10 w-10 items-center justify-center rounded-full ${
                timedOut
                  ? "bg-[#FEF3C7] text-[#92400E]"
                  : verifiedHealth
                  ? "bg-[#E8EFE8] text-[#166534]"
                  : "bg-[#FFB7B2]/70 text-[#292524]"
              }`}
            >
              {timedOut ? (
                <AlertCircle className="h-5 w-5" />
              ) : verifiedHealth ? (
                <CheckCircle2 className="h-5 w-5" />
              ) : (
                <Loader2 className="h-5 w-5 animate-spin" />
              )}
            </div>
            <div>
              <h1 className="text-lg font-semibold text-[#292524]">
                Waking Landtitle AI Engine...
              </h1>
              <p className="text-xs text-[#78716C]">
                Free-tier API hosting sleeps after ~15 min idle; first wake-up usually takes ~30–60 s.
              </p>
            </div>
          </div>
        </div>

        <div className="mt-5 space-y-3">
          <div className="flex items-center justify-between text-xs text-[#78716C] tabular-nums">
            <span className="font-medium text-[#292524]">{statusText}</span>
            <span>
              Attempt {attempt} · {elapsedSec}s
            </span>
          </div>

          <div className="h-2 w-full overflow-hidden rounded-full bg-[#F6F4EE]">
            {verifiedHealth ? (
              <div className="h-full w-full rounded-full bg-[#166534] transition-all duration-300" />
            ) : timedOut ? (
              <div className="h-full w-full rounded-full bg-[#F59E0B]/60" />
            ) : (
              <div className="animate-wake-bar h-full w-2/5 rounded-full bg-[#FFB7B2]" />
            )}
          </div>

          <div className="flex flex-wrap gap-2 pt-1">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                encChipVerified
                  ? "border-[#C6DEC6] bg-[#E8EFE8] text-[#166534]"
                  : "border-[#E7E5E4] bg-[#F6F4EE] text-[#78716C]"
              }`}
            >
              {encChipVerified ? (
                <CheckCircle2 className="h-3 w-3" />
              ) : (
                <ShieldCheck className="h-3 w-3" />
              )}
              <span>AES-256-GCM Storage</span>
            </span>

            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                pqcChipVerified
                  ? "border-[#C6DEC6] bg-[#E8EFE8] text-[#166534]"
                  : "border-[#E7E5E4] bg-[#F6F4EE] text-[#78716C]"
              }`}
            >
              {pqcChipVerified ? (
                <CheckCircle2 className="h-3 w-3" />
              ) : (
                <ShieldCheck className="h-3 w-3" />
              )}
              <span>ML-DSA-65 Signing</span>
            </span>
          </div>
        </div>

        {timedOut && (
          <div className="mt-5 space-y-3">
            <div className="rounded-2xl border border-[#FCD34D] bg-[#FEF3C7]/70 px-4 py-3 text-xs text-[#92400E]">
              The API did not respond within 95 seconds. You can retry the wake check or enter the interface directly.
            </div>
            <div className="flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                onClick={openGate}
                className="rounded-full border border-[#E7E5E4] bg-white px-4 py-1.5 text-xs font-medium text-[#292524] hover:bg-[#F6F4EE]"
              >
                Continue Anyway
              </button>
              <button
                type="button"
                onClick={() => setCycleId((c) => c + 1)}
                className="inline-flex items-center gap-1.5 rounded-full bg-[#FFB7B2] px-4 py-1.5 text-xs font-semibold text-[#292524] hover:opacity-90"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                <span>Retry Now</span>
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
