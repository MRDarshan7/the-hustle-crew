import { AlertCircle, Loader2, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { checkHealth } from "../api";

interface BackendWakeGateProps {
  children: ReactNode;
  onReady?: () => void;
}

const OVERLAY_DELAY_MS = 400;
const REQUEST_TIMEOUT_MS = 10_000;
const RETRY_DELAY_MS = 2_500;
const MAX_WAIT_MS = 95_000;

export function BackendWakeGate({ children, onReady }: BackendWakeGateProps) {
  const [gateOpen, setGateOpen] = useState(false);
  const [showOverlay, setShowOverlay] = useState(false);
  const [timedOut, setTimedOut] = useState(false);
  const [cycleId, setCycleId] = useState(0);

  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;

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

    setShowOverlay(false);
    setTimedOut(false);

    overlayTimer = window.setTimeout(() => {
      if (!cancelled) {
        setShowOverlay(true);
      }
    }, OVERLAY_DELAY_MS);

    const runAttempt = async () => {
      if (cancelled) return;

      const controller = new AbortController();
      activeController = controller;
      timeoutTimer = window.setTimeout(() => {
        controller.abort();
      }, REQUEST_TIMEOUT_MS);

      try {
        await checkHealth(controller.signal);
        if (timeoutTimer !== null) {
          window.clearTimeout(timeoutTimer);
          timeoutTimer = null;
        }
        if (cancelled) return;

        if (overlayTimer !== null) {
          window.clearTimeout(overlayTimer);
          overlayTimer = null;
        }

        openGate();
      } catch {
        if (timeoutTimer !== null) {
          window.clearTimeout(timeoutTimer);
          timeoutTimer = null;
        }
        if (cancelled) return;

        const elapsedMs = Date.now() - startTime;
        if (elapsedMs >= MAX_WAIT_MS) {
          setShowOverlay(true);
          setTimedOut(true);
          return;
        }

        retryTimer = window.setTimeout(() => {
          if (!cancelled) {
            void runAttempt();
          }
        }, RETRY_DELAY_MS);
      }
    };

    void runAttempt();

    return () => {
      cancelled = true;
      activeController?.abort();
      if (overlayTimer !== null) window.clearTimeout(overlayTimer);
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      if (timeoutTimer !== null) window.clearTimeout(timeoutTimer);
    };
  }, [cycleId, gateOpen, openGate]);

  if (gateOpen) {
    return <>{children}</>;
  }

  // Wait up to 400 ms so fast local dev boots without any flicker
  if (!showOverlay) {
    return <div className="min-h-screen bg-[#FDFCF8]" />;
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#FDFCF8] px-4 text-[#292524]">
      <div className="w-full max-w-md rounded-3xl border border-[#E7E5E4] bg-white p-7 shadow-nav">
        <div className="flex items-center gap-3.5">
          <div
            className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full ${
              timedOut
                ? "bg-[#FEF3C7] text-[#92400E]"
                : "bg-[#FFB7B2]/70 text-[#292524]"
            }`}
          >
            {timedOut ? (
              <AlertCircle className="h-5 w-5" />
            ) : (
              <Loader2 className="h-5 w-5 animate-spin" />
            )}
          </div>
          <div>
            <h1 className="text-lg font-semibold text-[#292524]">
              Loading Landtitle AI...
            </h1>
            <p className="mt-0.5 text-xs text-[#78716C]">
              {timedOut
                ? "Taking longer than usual."
                : "Please wait a moment while we get things ready."}
            </p>
          </div>
        </div>

        <div className="mt-5 h-2 w-full overflow-hidden rounded-full bg-[#F6F4EE]">
          {timedOut ? (
            <div className="h-full w-full rounded-full bg-[#F59E0B]/60" />
          ) : (
            <div className="animate-wake-bar h-full w-2/5 rounded-full bg-[#FFB7B2]" />
          )}
        </div>

        {timedOut && (
          <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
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
        )}
      </div>
    </div>
  );
}
