import { useEffect, useState } from "react";
import {
  ApiError,
  createBlindCaseFromBundle,
  deleteCase,
  getCase,
  listBundles,
  listCases,
  runCasePipeline,
} from "./api";
import { CasesView } from "./components/CasesView";
import { DocumentLockerView } from "./components/DocumentLockerView";
import { FloatingNav } from "./components/FloatingNav";
import { LineageMatrixView } from "./components/LineageMatrixView";
import { PipelineProgressOverlay } from "./components/PipelineProgressOverlay";
import { UploadModal } from "./components/UploadModal";
import type { BundleSummary, CaseDetail, CaseSummary, ViewTab } from "./types";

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
  const [bundles, setBundles] = useState<BundleSummary[]>([]);
  const [savedCases, setSavedCases] = useState<CaseSummary[]>([]);
  const [activeCase, setActiveCase] = useState<CaseDetail | null>(null);
  const [useCachedRun, setUseCachedRun] = useState(true);
  const [isRunningPipeline, setIsRunningPipeline] = useState(false);
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const refreshLists = async () => {
    try {
      const [b, c] = await Promise.all([listBundles(), listCases()]);
      setBundles(b);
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
    void refreshLists();
  }, []);

  const navigate = (tab: ViewTab) => {
    window.location.hash = `#/${tab}`;
    setActiveTab(tab);
  };

  const handleOpenBundle = async (bundleId: string) => {
    setErrorBanner(null);
    setIsRunningPipeline(true);
    try {
      const created = await createBlindCaseFromBundle(bundleId);
      const analyzed = await runCasePipeline(created.case_id, {
        useCache: useCachedRun,
        forceReextract: false,
      });
      setActiveCase(analyzed);
      await refreshLists();
      navigate("locker");
    } catch (err) {
      setErrorBanner(
        err instanceof ApiError
          ? `Pipeline error (${err.status}): ${err.detail}`
          : err instanceof Error
          ? err.message
          : "Failed to run bundle."
      );
    } finally {
      setIsRunningPipeline(false);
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

  const handleRerunLive = async () => {
    if (!activeCase) return;
    setErrorBanner(null);
    setIsRunningPipeline(true);
    try {
      const updated = await runCasePipeline(activeCase.case_id, {
        useCache: false,
        forceReextract: true,
      });
      setActiveCase(updated);
      await refreshLists();
    } catch (err) {
      setErrorBanner(
        err instanceof ApiError
          ? `Live re-run error (${err.status}): ${err.detail}`
          : err instanceof Error
          ? err.message
          : "Failed to re-run pipeline."
      );
    } finally {
      setIsRunningPipeline(false);
    }
  };

  const handleUploadedCaseReady = async (detail: CaseDetail) => {
    setActiveCase(detail);
    await refreshLists();
    navigate("locker");
  };

  return (
    <div className="min-h-screen bg-[#FDFCF8] text-[#292524]">
      <FloatingNav
        activeTab={activeTab}
        onNavigate={navigate}
        onOpenUpload={() => setUploadModalOpen(true)}
        activeCase={activeCase}
        isRunningPipeline={isRunningPipeline}
        onRerunLive={handleRerunLive}
      />

      {activeTab === "cases" && (
        <CasesView
          bundles={bundles}
          savedCases={savedCases}
          useCachedRun={useCachedRun}
          onToggleCachedRun={setUseCachedRun}
          onOpenBundle={handleOpenBundle}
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
        <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
          <div className="rounded-3xl border border-[#E7E5E4] bg-white p-8 shadow-soft">
            <p className="text-sm text-[#78716C]">
              Loaded case {activeCase.case_id} ({activeCase.documents.length} documents) — Cure & Readiness view coming next.
            </p>
          </div>
        </main>
      )}

      <PipelineProgressOverlay visible={isRunningPipeline} />

      <UploadModal
        open={uploadModalOpen}
        onClose={() => setUploadModalOpen(false)}
        onCaseReady={handleUploadedCaseReady}
      />
    </div>
  );
}
