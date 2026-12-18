import type {
  BundleSummary,
  CaseArtifactRecord,
  CaseDetail,
  CaseStatusResponse,
  CaseSummary,
  CoHeirCreateRequest,
  CoHeirCreateResponse,
  CoHeirDiscussionUpdate,
  CureEventCreate,
  CureEventRecord,
  HealthResponse,
  LegalHeirRecord,
  TitleReadinessAssessment,
} from "./types";

export const API_BASE_URL = (
  (import.meta as unknown as { env?: Record<string, string> }).env
    ?.VITE_API_BASE_URL || ""
).replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE_URL}${path}`, init);
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const parsed = (await resp.json()) as { detail?: string };
      if (parsed.detail) {
        detail = parsed.detail;
      }
    } catch {
      const text = await resp.text();
      if (text) detail = text;
    }
    throw new ApiError(resp.status, detail);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export function resolvePreviewUrl(url?: string | null): string | null {
  if (!url) return null;
  if (url.startsWith("http://") || url.startsWith("https://")) return url;
  return `${API_BASE_URL}${url}`;
}

export async function checkHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const resp = await fetch(`${API_BASE_URL}/api/health`, { signal });
  if (!resp.ok) {
    throw new ApiError(resp.status, `Health check failed (${resp.status})`);
  }
  return (await resp.json()) as HealthResponse;
}

export function getHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health");
}

export function listBundles(): Promise<BundleSummary[]> {
  return requestJson<BundleSummary[]>("/api/bundles");
}

export function listCases(): Promise<CaseSummary[]> {
  return requestJson<CaseSummary[]>("/api/cases");
}

export function getCase(caseId: string): Promise<CaseDetail> {
  return requestJson<CaseDetail>(`/api/cases/${encodeURIComponent(caseId)}`);
}

export function getCaseStatus(caseId: string): Promise<CaseStatusResponse> {
  return requestJson<CaseStatusResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/status`
  );
}

export function deleteCase(caseId: string): Promise<void> {
  return requestJson<void>(`/api/cases/${encodeURIComponent(caseId)}`, {
    method: "DELETE",
  });
}

export function createBlindCaseFromBundle(
  bundleId: string,
  options?: string | { caseName?: string; reuseExisting?: boolean }
): Promise<CaseDetail> {
  const params = new URLSearchParams();
  if (typeof options === "string") {
    if (options.trim()) params.set("case_name", options.trim());
  } else if (options) {
    if (options.caseName?.trim()) params.set("case_name", options.caseName.trim());
    if (options.reuseExisting) params.set("reuse_existing", "true");
  }
  const qs = params.toString() ? `?${params.toString()}` : "";
  return requestJson<CaseDetail>(
    `/api/cases/from-bundle/${encodeURIComponent(bundleId)}${qs}`,
    { method: "POST" }
  );
}

export function runCasePipeline(
  caseId: string,
  options: { useCache?: boolean; forceReextract?: boolean } = {}
): Promise<CaseDetail> {
  const useCache = options.useCache ?? true;
  const forceReextract = options.forceReextract ?? false;
  return requestJson<CaseDetail>(
    `/api/cases/${encodeURIComponent(caseId)}/run?use_cache=${useCache}&force_reextract=${forceReextract}`,
    { method: "POST" }
  );
}

export interface UploadProgressInfo {
  phase: "uploading" | "sealing";
  percent: number;
  loadedBytes: number;
  totalBytes: number;
}

export function uploadCaseDocuments(
  files: File[],
  caseName?: string,
  onProgress?: (info: UploadProgressInfo) => void
): Promise<CaseDetail> {
  const form = new FormData();
  if (caseName && caseName.trim()) {
    form.append("case_name", caseName.trim());
  }
  const totalBytesFallback = files.reduce((acc, f) => acc + f.size, 0);
  for (const file of files) {
    form.append("files", file);
  }

  return new Promise<CaseDetail>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE_URL}/api/cases/upload`);

    xhr.upload.onprogress = (ev) => {
      const total = ev.lengthComputable && ev.total > 0 ? ev.total : totalBytesFallback;
      const loaded = Math.min(ev.loaded, total || ev.loaded);
      const percent = total > 0 ? Math.min(100, Math.round((loaded / total) * 100)) : 0;
      onProgress?.({
        phase: percent >= 100 ? "sealing" : "uploading",
        percent,
        loadedBytes: loaded,
        totalBytes: total,
      });
    };

    xhr.upload.onload = () => {
      onProgress?.({
        phase: "sealing",
        percent: 100,
        loadedBytes: totalBytesFallback,
        totalBytes: totalBytesFallback,
      });
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as CaseDetail);
        } catch {
          reject(new ApiError(xhr.status, "Invalid JSON returned from upload endpoint."));
        }
        return;
      }
      let detail = `Upload failed (${xhr.status})`;
      try {
        const parsed = JSON.parse(xhr.responseText) as { detail?: string };
        if (parsed.detail) detail = parsed.detail;
      } catch {
        if (xhr.responseText) detail = xhr.responseText;
      }
      reject(new ApiError(xhr.status, detail));
    };

    xhr.onerror = () => {
      reject(new Error("Network error while uploading documents."));
    };

    xhr.onabort = () => {
      reject(new Error("Document upload was aborted."));
    };

    onProgress?.({
      phase: "uploading",
      percent: 0,
      loadedBytes: 0,
      totalBytes: totalBytesFallback,
    });
    xhr.send(form);
  });
}

export function addMissingCoHeir(
  caseId: string,
  payload: CoHeirCreateRequest
): Promise<CoHeirCreateResponse> {
  return requestJson<CoHeirCreateResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/co-heirs`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export function updateCoHeir(
  caseId: string,
  heirId: string,
  payload: CoHeirDiscussionUpdate
): Promise<LegalHeirRecord> {
  return requestJson<LegalHeirRecord>(
    `/api/cases/${encodeURIComponent(caseId)}/co-heirs/${encodeURIComponent(heirId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export function recordCureEvent(
  caseId: string,
  payload: CureEventCreate
): Promise<CureEventRecord> {
  return requestJson<CureEventRecord>(
    `/api/cases/${encodeURIComponent(caseId)}/cures`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export function getCaseReadiness(caseId: string): Promise<TitleReadinessAssessment> {
  return requestJson<TitleReadinessAssessment>(
    `/api/cases/${encodeURIComponent(caseId)}/readiness`
  );
}

export function getCasePetition(
  caseId: string,
  petitionType: string
): Promise<CaseArtifactRecord> {
  return requestJson<CaseArtifactRecord>(
    `/api/cases/${encodeURIComponent(caseId)}/petitions/${encodeURIComponent(petitionType)}`
  );
}

export function getPetitionDownloadUrl(caseId: string, petitionType: string): string {
  return `${API_BASE_URL}/api/cases/${encodeURIComponent(caseId)}/petitions/${encodeURIComponent(petitionType)}?download=true`;
}

export function getDossierManifestDownloadUrl(caseId: string): string {
  return `${API_BASE_URL}/api/cases/${encodeURIComponent(caseId)}/dossier-signature?download=1`;
}

export async function downloadDossierManifest(caseId: string): Promise<void> {
  const resp = await fetch(getDossierManifestDownloadUrl(caseId));
  if (!resp.ok) {
    let detail = `Failed to download signed manifest (${resp.status})`;
    try {
      const parsed = (await resp.json()) as { detail?: string };
      if (parsed.detail) detail = parsed.detail;
    } catch {
      const text = await resp.text();
      if (text) detail = text;
    }
    throw new ApiError(resp.status, detail);
  }
  const blob = await resp.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `dossier_manifest_${caseId}.pqc.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}
