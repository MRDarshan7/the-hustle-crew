import { useEffect, useState } from "react";
import { listBundles, listCases } from "./api";
import type { BundleSummary, CaseDetail, CaseSummary, ViewTab } from "./types";

function readTabFromHash(): ViewTab {
  const hash = window.location.hash.replace(/^#\/?/, "");
  if (hash === "locker" || hash === "lineage" || hash === "readiness" || hash === "cases") {
    return hash;
  }
  return "cases";
}

export default function App() {
  const [activeTab, setActiveTab] = useState<ViewTab>(() => readTabFromHash());
  const [bundles, setBundles] = useState<BundleSummary[]>([]);
  const [savedCases, setSavedCases] = useState<CaseSummary[]>([]);
  const [activeCase] = useState<CaseDetail | null>(null);

  useEffect(() => {
    const onHashChange = () => setActiveTab(readTabFromHash());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  useEffect(() => {
    void listBundles().then(setBundles).catch(() => {});
    void listCases().then(setSavedCases).catch(() => {});
  }, []);

  const navigate = (tab: ViewTab) => {
    window.location.hash = `#/${tab}`;
    setActiveTab(tab);
  };

  return (
    <div className="min-h-screen bg-[#FDFCF8] text-[#292524]">
      <main className="mx-auto max-w-6xl px-6 py-10">
        <h1 className="text-3xl font-semibold tracking-tight">Landtitle AI</h1>
        <p className="mt-2 text-sm text-[#78716C]">
          Active view: {activeTab} | Record sets: {bundles.length} | Saved cases: {savedCases.length}
          {activeCase ? ` | Open case: ${activeCase.case_name}` : ""}
        </p>
        <div className="mt-4 flex gap-2">
          {(["cases", "locker", "lineage", "readiness"] as ViewTab[]).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => navigate(tab)}
              className="rounded-full border border-[#E7E5E4] bg-white px-4 py-1.5 text-sm"
            >
              {tab}
            </button>
          ))}
        </div>
      </main>
    </div>
  );
}
