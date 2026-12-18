import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  deleteCase,
  getCase,
  listCases,
  runCasePipeline,
  uploadCaseDocuments,
  type UploadProgressInfo,
} from "./api";
import { CasesView } from "./components/CasesView";
import { BackendWakeGate } from "./components/BackendWakeGate";
import { CureReadinessView } from "./components/CureReadinessView";
import { DocumentLockerView } from "./components/DocumentLockerView";
import { EncryptingOverlay } from "./components/EncryptingOverlay";
import { FloatingNav } from "./components/FloatingNav";
import { LineageMatrixView } from "./components/LineageMatrixView";
import {
  PipelineProgressOverlay,
  type CompletedOverlaySnapshot,
} from "./components/PipelineProgressOverlay";
import { UploadModal } from "./components/UploadModal";
import type {
  CaseDetail,
  CaseSummary,
  EncryptionSummary,
  ViewTab,
} from "./types";

function readTabFromHash(): ViewTab {
  const hash = window.location.hash.replace(/^#\/?/, "");
  if (
    hash === "locker" ||
    hash === "lineage" ||
    hash === "readiness" ||
    hash === "cases"
  ) {
    return hash;
  }
  return "cases";
}

export default function App() {
  const [activeTab, setActiveTab] = useState<ViewTab>(() => readTabFromHash());
  const [savedCases, setSavedCases] = useState<CaseSummary[]>([]);
  const [activeCase, setActiveCase] = useState<CaseDetail | null>(null);
  const [isRunningPipeline, setIsRunningPipeline] = useState(false);
  const [runningCaseId, setRunningCaseId] = useState<string | null>(null);
  const [completedSnapshot, setCompletedSnapshot] =
    useState<CompletedOverlaySnapshot | null>(null);
  const pendingResultRef = useRef<{ detail: CaseDetail; goLocker: boolean } | null>(
    null
  );
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [encryptState, setEncryptState] = useState<{
    visible: boolean;
    fileCount: number;
    uploadProgress: UploadProgressInfo | null;
    summary: EncryptionSummary | null;
    error: string | null;
    caseId: string | null;
    useCache: boolean;
  }>({
    visible: false,
    fileCount: 0,
    uploadProgress: null,
    summary: null,
    error: null,
    caseId: null,
    useCache: true,
  });
  const [backendReady, setBackendReady] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const refreshLists = async () => {
    try {
      const c = await listCases();
      setSavedCases(c);
    } catch (err) {
      setErrorBanner(
        err instanceof Error ? err.message : "Failed to reach backend API."
      );
    }
  };

  useEffect(() => {
    const onHashChange = () => setActiveTab(readTabFromHash());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  useEffect(() => {
    if (backendReady) {
      void refreshLists();
    }
  }, [backendReady]);

  const navigate = (tab: ViewTab) => {
    window.location.hash = `#/${tab}`;
    setActiveTab(tab);
  };

  const handleOverlayVisualComplete = () => {
    const pending = pendingResultRef.current;
    pendingResultRef.current = null;
    setIsRunningPipeline(false);
    setRunningCaseId(null);
    setCompletedSnapshot(null);
    if (pending) {
      setActiveCase(pending.detail);
      if (pending.goLocker) {
        navigate("locker");
      }
    }
  };

  const handleOpenSavedCase = async (caseId: string) => {
    setErrorBanner(null);
    try {
      const detail = await getCase(caseId);
      setActiveCase(detail);
      navigate("locker");
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Could not open case.");
    }
  };

  const handleDeleteSavedCase = async (caseId: string) => {
    setErrorBanner(null);
    try {
      await deleteCase(caseId);
      if (activeCase?.case_id === caseId) {
        setActiveCase(null);
      }
      await refreshLists();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Could not delete case.");
    }
  };

  const handleUploadCreated = async (caseId: string, useCache: boolean = true) => {
    setErrorBanner(null);
    pendingResultRef.current = null;
    setCompletedSnapshot(null);
    setIsRunningPipeline(true);
    setRunningCaseId(caseId);
    try {
      const analyzed = await runCasePipeline(caseId, {
        useCache,
        forceReextract: false,
      });
      await refreshLists();
      pendingResultRef.current = { detail: analyzed, goLocker: true };
      setCompletedSnapshot({
        caseId: analyzed.case_id,
        runMode: analyzed.run_mode ?? (useCache ? "CACHED" : "UPLOAD"),
        stages: analyzed.stage_progress ?? [],
      });
    } catch (err) {
      pendingResultRef.current = null;
      setCompletedSnapshot(null);
      setIsRunningPipeline(false);
      setRunningCaseId(null);
      await refreshLists();
      setErrorBanner(
        err instanceof ApiError
          ? `Uploaded pipeline error (${err.status}): ${err.detail}`
          : err instanceof Error
          ? err.message
          : "Failed to analyze uploaded documents."
      );
    }
  };

  const handleStartUpload = async (
    files: File[],
    caseName: string | undefined,
    useCache: boolean
  ) => {
    setErrorBanner(null);
    setEncryptState({
      visible: true,
      fileCount: files.length,
      uploadProgress: {
        phase: "uploading",
        percent: 0,
        loadedBytes: 0,
        totalBytes: 0,
      },
      summary: null,
      error: null,
      caseId: null,
      useCache,
    });
    try {
      const created = await uploadCaseDocuments(files, caseName, (progress) => {
        setEncryptState((prev) =>
          prev.visible ? { ...prev, uploadProgress: progress } : prev
        );
      });
      const summary: EncryptionSummary = created.encryption_summary ?? {
        enabled: true,
        algorithm: "AES-256-GCM (Envelope DEK/KEK)",
        key_version: "v1",
        aad_binding: "case_id|doc_id",
        transit_mode: "local-dev-http",
        pqc_tls_proxy: "X25519MLKEM768 (edge proxy config ready)",
        pqc_signing_ready: false,
        total_encrypt_ms: 0,
        plaintext_bytes_total: 0,
        ciphertext_bytes_total: 0,
        files: [],
      };
      setEncryptState({
        visible: true,
        fileCount: files.length,
        uploadProgress: {
          phase: "sealing",
          percent: 100,
          loadedBytes: summary.plaintext_bytes_total,
          totalBytes: summary.plaintext_bytes_total,
        },
        summary,
        error: null,
        caseId: created.case_id,
        useCache,
      });
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.status === 503
            ? `Pipeline unavailable (${err.status}): ${err.detail}`
            : err.detail
          : err instanceof Error
          ? err.message
          : "Upload failed.";
      setEncryptState((prev) => ({
        ...prev,
        summary: null,
        error: msg,
        caseId: null,
      }));
    }
  };

  const handleEncryptComplete = () => {
    const nextCaseId = encryptState.caseId;
    const nextUseCache = encryptState.useCache;
    setEncryptState({
      visible: false,
      fileCount: 0,
      uploadProgress: null,
      summary: null,
      error: null,
      caseId: null,
      useCache: true,
    });
    if (nextCaseId) {
      void handleUploadCreated(nextCaseId, nextUseCache);
    }
  };

  const handleCloseEncryptError = () => {
    setEncryptState({
      visible: false,
      fileCount: 0,
      uploadProgress: null,
      summary: null,
      error: null,
      caseId: null,
      useCache: true,
    });
  };

  return (
    <BackendWakeGate onReady={() => setBackendReady(true)}>
      <div className="min-h-screen bg-[#FDFCF8] text-[#292524]">
      <FloatingNav
        activeTab={activeTab}
        onNavigate={navigate}
        onOpenUpload={() => setUploadModalOpen(true)}
      />

      {activeTab === "cases" && (
        <CasesView
          savedCases={savedCases}
          onOpenSavedCase={handleOpenSavedCase}
          onDeleteSavedCase={handleDeleteSavedCase}
          onOpenUpload={() => setUploadModalOpen(true)}
          errorBanner={errorBanner}
        />
      )}

      {activeTab !== "cases" && !activeCase && (
        <main className="mx-auto max-w-4xl px-4 py-16 text-center sm:px-6">
          <div className="rounded-3xl border border-[#E7E5E4] bg-white p-10 shadow-soft">
            <h2 className="text-xl font-semibold text-[#292524]">
              No Land Record Case Open
            </h2>
            <p className="mt-2 text-sm text-[#78716C]">
              Open a sample record set or upload family land papers from the Cases view first.
            </p>
            <button
              type="button"
              onClick={() => navigate("cases")}
              className="mt-6 rounded-full bg-[#FFB7B2] px-6 py-2.5 text-sm font-semibold text-[#292524]"
            >
              Go to Cases
            </button>
          </div>
        </main>
      )}

      {activeTab === "locker" && activeCase && (
        <DocumentLockerView activeCase={activeCase} />
      )}

      {activeTab === "lineage" && activeCase && (
        <LineageMatrixView
          activeCase={activeCase}
          onCaseUpdated={(updated) => {
            setActiveCase(updated);
            void refreshLists();
          }}
        />
      )}

      {activeTab === "readiness" && activeCase && (
        <CureReadinessView
          activeCase={activeCase}
          onCaseUpdated={(updated) => {
            setActiveCase(updated);
            void refreshLists();
          }}
        />
      )}

      <EncryptingOverlay
        visible={encryptState.visible}
        fileCount={encryptState.fileCount}
        uploadProgress={encryptState.uploadProgress}
        summary={encryptState.summary}
        error={encryptState.error}
        onComplete={handleEncryptComplete}
        onCloseError={handleCloseEncryptError}
      />

      <PipelineProgressOverlay
        visible={isRunningPipeline}
        caseId={runningCaseId}
        completedSnapshot={completedSnapshot}
        onVisualComplete={handleOverlayVisualComplete}
      />

      <UploadModal
        open={uploadModalOpen}
        onClose={() => setUploadModalOpen(false)}
        onStartUpload={(files, caseName, useCache) =>
          void handleStartUpload(files, caseName, useCache)
        }
      />
      </div>
    </BackendWakeGate>
  );
}
