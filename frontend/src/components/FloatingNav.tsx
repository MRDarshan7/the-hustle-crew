import { Upload } from "lucide-react";
import type { ViewTab } from "../types";

interface FloatingNavProps {
  activeTab: ViewTab;
  onNavigate: (tab: ViewTab) => void;
  onOpenUpload: () => void;
}

const NAV_TABS: Array<{ id: ViewTab; label: string }> = [
  { id: "cases", label: "Cases" },
  { id: "locker", label: "Document Locker" },
  { id: "lineage", label: "Lineage & Matrix" },
  { id: "readiness", label: "Cure & Readiness" },
];

export function FloatingNav({
  activeTab,
  onNavigate,
  onOpenUpload,
}: FloatingNavProps) {
  return (
    <header className="sticky top-4 z-40 mx-auto w-full max-w-6xl px-4 sm:px-6">
      <nav
        aria-label="Primary"
        className="mx-auto flex max-w-5xl items-center justify-between gap-3 rounded-full border border-[#E7E5E4]/90 bg-white/75 px-3 py-2 backdrop-blur-[20px] shadow-nav"
      >
        <button
          type="button"
          onClick={() => onNavigate("cases")}
          className="flex items-center gap-2.5 rounded-full px-2 py-1 text-left transition-opacity hover:opacity-80"
        >
          <span
            aria-hidden="true"
            className="flex h-7 w-7 items-center justify-center rounded-full bg-[#FFB7B2]"
          >
            <span className="h-2.5 w-2.5 rounded-full bg-white" />
          </span>
          <span className="font-display text-[15px] font-semibold tracking-tight text-[#292524]">
            Landtitle AI
          </span>
        </button>

        <div className="hidden items-center gap-1 md:flex">
          {NAV_TABS.map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onNavigate(tab.id)}
                className={`rounded-full px-4 py-1.5 text-[14px] font-medium transition-all duration-150 ${
                  isActive
                    ? "bg-[#292524] text-white shadow-sm"
                    : "text-[#78716C] hover:bg-[#F6F4EE] hover:text-[#292524]"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        <button
          type="button"
          onClick={onOpenUpload}
          className="inline-flex items-center gap-2 rounded-full bg-[#292524] px-4 py-2 text-[13px] font-medium text-white transition-transform duration-150 hover:scale-[1.02] hover:bg-[#1c1917]"
        >
          <Upload className="h-3.5 w-3.5" />
          <span>Upload Docs</span>
        </button>
      </nav>

      {/* Mobile tab strip */}
      <div className="mt-2 flex flex-wrap justify-center gap-1.5 md:hidden">
        {NAV_TABS.map((tab) => {
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => onNavigate(tab.id)}
              className={`rounded-full border px-3 py-1 text-xs font-medium ${
                isActive
                  ? "border-[#292524] bg-[#292524] text-white"
                  : "border-[#E7E5E4] bg-white/80 text-[#78716C]"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>
    </header>
  );
}
