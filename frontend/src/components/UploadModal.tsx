import { FileText, FolderPlus, Plus, Trash2, UploadCloud, X } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { ApiError, uploadCaseDocuments } from "../api";

interface UploadModalProps {
  open: boolean;
  onClose: () => void;
  onUploadCreated: (caseId: string, useCache: boolean) => void;
}

const SUPPORTED_DOC_RE = /\.(pdf|png|jpe?g|webp|tiff?)$/i;

function baseFileName(name: string): string {
  const parts = name.replace(/\\/g, "/").split("/");
  return parts[parts.length - 1] || name;
}

async function readAllDirectoryEntries(
  dirEntry: FileSystemDirectoryEntry
): Promise<FileSystemEntry[]> {
  const reader = dirEntry.createReader();
  const entries: FileSystemEntry[] = [];
  while (true) {
    const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => {
      reader.readEntries(resolve, reject);
    });
    if (!batch || batch.length === 0) break;
    entries.push(...batch);
  }
  return entries;
}

async function traverseEntry(entry: FileSystemEntry): Promise<File[]> {
  if (entry.isFile) {
    const fileEntry = entry as FileSystemFileEntry;
    return new Promise<File[]>((resolve) => {
      fileEntry.file(
        (f) => resolve([f]),
        () => resolve([])
      );
    });
  }
  if (entry.isDirectory) {
    const dirEntry = entry as FileSystemDirectoryEntry;
    const children = await readAllDirectoryEntries(dirEntry);
    const nested = await Promise.all(children.map((child) => traverseEntry(child)));
    return nested.flat();
  }
  return [];
}

async function collectDroppedFiles(dataTransfer: DataTransfer): Promise<File[]> {
  const items = dataTransfer.items;
  if (items && items.length > 0) {
    const entries: FileSystemEntry[] = [];
    for (let i = 0; i < items.length; i += 1) {
      const item = items[i] as DataTransferItem & {
        webkitGetAsEntry?: () => FileSystemEntry | null;
      };
      const entry = item.webkitGetAsEntry?.();
      if (entry) {
        entries.push(entry);
      }
    }
    if (entries.length > 0) {
      const results = await Promise.all(entries.map((entry) => traverseEntry(entry)));
      return results.flat();
    }
  }
  return Array.from(dataTransfer.files);
}

export function UploadModal({
  open,
  onClose,
  onUploadCreated,
}: UploadModalProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [skippedCount, setSkippedCount] = useState(0);
  const [caseTitle, setCaseTitle] = useState("");
  const [villageTaluk, setVillageTaluk] = useState("");
  const [useCachedMatch, setUseCachedMatch] = useState(true);
  const [isDragging, setIsDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const el = folderInputRef.current;
    if (el) {
      el.setAttribute("webkitdirectory", "");
      el.setAttribute("directory", "");
    }
  }, [open]);

  if (!open) return null;

  const ingestFiles = (incoming: File[]) => {
    if (incoming.length === 0) return;
    const valid: File[] = [];
    let skipped = 0;

    for (const file of incoming) {
      const cleanName = baseFileName(file.name);
      if (SUPPORTED_DOC_RE.test(cleanName)) {
        valid.push(file);
      } else {
        skipped += 1;
      }
    }

    if (valid.length === 0 && files.length === 0) {
      setErrorMsg(
        "No supported land-record files found. Accepted formats: PDF, PNG, JPG, WEBP, TIF."
      );
      setSkippedCount(skipped);
      return;
    }

    setErrorMsg(null);
    if (skipped > 0) {
      setSkippedCount((prev) => prev + skipped);
    }

    setFiles((prev) => {
      const seen = new Set(
        prev.map((f) => `${baseFileName(f.name)}::${f.size}::${f.lastModified}`)
      );
      const next = [...prev];
      for (const f of valid) {
        const key = `${baseFileName(f.name)}::${f.size}::${f.lastModified}`;
        if (!seen.has(key)) {
          seen.add(key);
          next.push(f);
        }
      }
      return next;
    });
  };

  const handleDrop = async (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    if (uploading) return;
    const dropped = await collectDroppedFiles(e.dataTransfer);
    ingestFiles(dropped);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (files.length === 0) {
      setErrorMsg("Please select at least one PDF or image file.");
      return;
    }
    setUploading(true);
    setErrorMsg(null);

    const combinedTitle = [caseTitle.trim(), villageTaluk.trim()]
      .filter(Boolean)
      .join(" — ");
    const cacheFlag = useCachedMatch;

    try {
      const created = await uploadCaseDocuments(
        files,
        combinedTitle || undefined
      );
      setFiles([]);
      setSkippedCount(0);
      setCaseTitle("");
      setVillageTaluk("");
      onClose();
      onUploadCreated(created.case_id, cacheFlag);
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
      setUploading(false);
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
              Upload loose files or drop an entire folder of Sale Deeds, Patta/Chitta, VAO Adangal notes, EC extracts, FMB sketches, or legal notices.
            </p>
          </div>
          <button
            type="button"
            disabled={uploading}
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
                disabled={uploading}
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
                disabled={uploading}
                placeholder="e.g., Madambakkam, Tambaram"
                className="w-full rounded-2xl border border-[#E7E5E4] bg-white px-3.5 py-2 text-sm text-[#292524] outline-none focus:border-[#292524]"
              />
            </div>
          </div>

          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".pdf,.png,.jpg,.jpeg,.webp,.tif,.tiff"
            disabled={uploading}
            onChange={(e) => {
              if (e.target.files) ingestFiles(Array.from(e.target.files));
              e.target.value = "";
            }}
            className="hidden"
          />
          <input
            ref={folderInputRef}
            type="file"
            multiple
            disabled={uploading}
            onChange={(e) => {
              if (e.target.files) ingestFiles(Array.from(e.target.files));
              e.target.value = "";
            }}
            className="hidden"
          />

          {files.length === 0 ? (
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => void handleDrop(e)}
              className={`flex flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-7 text-center transition-colors ${
                isDragging
                  ? "border-[#FFB7B2] bg-[#FFE4E1]/40"
                  : "border-[#D6D3D1] bg-[#F6F4EE]/70"
              }`}
            >
              <UploadCloud className="h-8 w-8 text-[#78716C]" />
              <p className="mt-2 text-sm font-medium text-[#292524]">
                Drag and drop PDFs, scans, or an entire folder here
              </p>
              <p className="mt-1 text-xs text-[#78716C]">
                Accepts PDF, PNG, JPG, WEBP, TIF (non-document files skipped automatically)
              </p>
              <div className="mt-3.5 flex flex-wrap items-center justify-center gap-2">
                <button
                  type="button"
                  disabled={uploading}
                  onClick={() => fileInputRef.current?.click()}
                  className="rounded-full border border-[#E7E5E4] bg-white px-4 py-1.5 text-xs font-medium text-[#292524] shadow-sm hover:bg-[#F6F4EE]"
                >
                  Browse files
                </button>
                <button
                  type="button"
                  disabled={uploading}
                  onClick={() => folderInputRef.current?.click()}
                  className="inline-flex items-center gap-1.5 rounded-full border border-[#E7E5E4] bg-white px-4 py-1.5 text-xs font-medium text-[#292524] shadow-sm hover:bg-[#F6F4EE]"
                >
                  <FolderPlus className="h-3.5 w-3.5 text-[#78716C]" />
                  <span>Browse folder</span>
                </button>
              </div>
              <p className="mt-2 text-[11px] text-[#78716C]">
                Drag a folder or use Browse files to avoid browser folder confirmation.
              </p>
            </div>
          ) : (
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#E7E5E4] bg-[#F6F4EE]/80 px-4 py-2.5">
                <div className="text-xs">
                  <span className="font-semibold text-[#292524] tabular-nums">
                    {files.length} {files.length === 1 ? "document" : "documents"} selected
                  </span>
                  {skippedCount > 0 && (
                    <span className="ml-2 text-[#78716C] tabular-nums">
                      · {skippedCount} non-document {skippedCount === 1 ? "file" : "files"} skipped
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={uploading}
                    onClick={() => fileInputRef.current?.click()}
                    className="inline-flex items-center gap-1 rounded-full border border-[#E7E5E4] bg-white px-3 py-1 text-xs font-medium text-[#292524] hover:bg-[#F6F4EE] disabled:opacity-50"
                  >
                    <Plus className="h-3 w-3" />
                    <span>Add files</span>
                  </button>
                  <button
                    type="button"
                    disabled={uploading}
                    onClick={() => folderInputRef.current?.click()}
                    className="inline-flex items-center gap-1 rounded-full border border-[#E7E5E4] bg-white px-3 py-1 text-xs font-medium text-[#292524] hover:bg-[#F6F4EE] disabled:opacity-50"
                  >
                    <FolderPlus className="h-3 w-3" />
                    <span>Add folder</span>
                  </button>
                  <button
                    type="button"
                    disabled={uploading}
                    onClick={() => {
                      setFiles([]);
                      setSkippedCount(0);
                    }}
                    className="inline-flex items-center gap-1 rounded-full border border-[#E7E5E4] bg-white px-3 py-1 text-xs font-medium text-[#991B1B] hover:bg-[#FEE2E2]/50 disabled:opacity-50"
                  >
                    <Trash2 className="h-3 w-3" />
                    <span>Clear all</span>
                  </button>
                </div>
              </div>

              <ul className="max-h-44 space-y-1.5 overflow-y-auto rounded-2xl border border-[#E7E5E4] bg-white p-3">
                {files.map((f, idx) => (
                  <li
                    key={`${baseFileName(f.name)}-${idx}`}
                    className="flex items-center justify-between gap-2 text-xs text-[#292524]"
                  >
                    <span className="flex items-center gap-2 truncate">
                      <FileText className="h-3.5 w-3.5 shrink-0 text-[#78716C]" />
                      <span className="truncate">{baseFileName(f.name)}</span>
                    </span>
                    <button
                      type="button"
                      disabled={uploading}
                      onClick={() =>
                        setFiles((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="shrink-0 text-[#78716C] hover:text-[#991B1B]"
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <label className="flex cursor-pointer items-center gap-2.5 rounded-2xl border border-[#E7E5E4] bg-white px-3.5 py-2.5 text-xs text-[#292524]">
            <input
              type="checkbox"
              checked={useCachedMatch}
              disabled={uploading}
              onChange={(e) => setUseCachedMatch(e.target.checked)}
              className="h-4 w-4 accent-[#292524]"
            />
            <span className="font-medium">Use cache</span>
          </label>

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
              disabled={uploading}
              onClick={onClose}
              className="rounded-full border border-[#E7E5E4] bg-white px-5 py-2 text-sm font-medium text-[#292524] hover:bg-[#F6F4EE] disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={uploading || files.length === 0}
              className="rounded-full bg-[#FFB7B2] px-6 py-2 text-sm font-semibold text-[#292524] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {uploading ? "Uploading..." : `Upload & Run (${files.length})`}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
