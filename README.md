# Landtitle AI — Tangled Land Record Unifier & Title Readiness Workbench

> **K! Hacks 4.0 (Round 2) — Problem Statement 1: Tangled Land Records**

## Overview & Legal Boundary

**Landtitle AI** helps families, buyers, revenue applicants, and legal counsel untangle multi-generational Tamil Nadu land records scattered across institutional and family holders (**Village Accountant**, **Taluk Office**, **Document Writer / Sub-Registrar**, and **Family / Lawyer**) and assess readiness across **Fair Sale**, **Proper Inheritance**, and **Bank Pledge**.

> **Legal Boundary:** Landtitle AI extracts structured evidence, detects cross-register conflicts, scores procedural readiness, and drafts revenue petitions, family consensus briefs, and court dossiers. It **does not adjudicate title or boundaries**—final ownership and survey decisions always rest with Revenue Authorities (Tahsildar / Taluk Surveyor) and Civil Courts.

---

## Architecture (5-Agent Pipeline)

1. **Agent 1 — Document Extractor (`backend/app/agents/silo_extractor.py`)**
   Multimodal EN/TA reader powered by vision LLMs (`OpenRouter` primary, direct `Gemini` fallback). Renders PDFs via PyMuPDF and reads handwritten margin notes, Tamil text, stamps, and FMB boundary sketches into structured schemas (`GeminiLandDocumentExtraction`) plus bilingual family summaries (`FamilyDocumentSummary`).
2. **Agent 2 — Lineage Mapper (`backend/app/agents/lineage_graph.py`)**
   Constructs the chronological ownership and transfer graph (`TitleLineageGraph`), reconciles name spelling variants, and identifies resident, domestic-absent, overseas-absent, and omitted co-heirs (`LegalHeirRecord`), rendered in React Flow with non-overlapping orthogonal routing.
3. **Agent 3 — Discrepancy Auditor (`backend/app/agents/discrepancy_auditor.py`)**
   Combines LLM reasoning (OpenRouter → Gemini → Groq failover) with deterministic Python checks over extracted fields across 12 discrepancy categories (extent drift, unmutated deceased pattadars, absent/omitted co-heirs, unreleased mortgages, boundary conflicts, survey correlation gaps, informal credit pressure, and rival court claims).
4. **Agent 4 — Cure & Petition Drafter (`backend/app/agents/cure_planner.py`)**
   Generates actionable cure checklists (`CureAction`), EN/TA co-heir consensus briefs (`co_heir_consensus_brief`), and draft Markdown filings (`tahsildar_mutation_petition`, `fmb_survey_rectification_application`, `family_settlement_affidavit`, `advocate_court_dossier`).
5. **Agent 5 — Readiness Scorer (`backend/app/agents/readiness_scorer.py`)**
   Deterministic Python rule engine computing 0–100 scores and statuses (`READY`, `ACTION_NEEDED`, `BLOCKED_HOLD`, `AUTHORITY_ESCALATION_REQUIRED`) independently across three pillars: **Fair Sale Readiness**, **Proper Inheritance Readiness**, and **Bank Pledge Readiness**, enforcing authority-locked holds on unresolved revenue/court defects.

---

## Key Features

- **Flexible File & Whole-Folder Upload:** Supports multi-file selection (`Browse files`) and recursive whole-folder drag-and-drop (`webkitGetAsEntry()`), validating PDF/PNG/JPEG/WEBP/TIFF magic bytes while automatically skipping `.json`, `.txt`, `.md`, and other non-document files.
- **Order- & Filename-Independent Content-Hash Caching:** Neutralizes filenames (`document_01.pdf`, etc.) before extraction and computes order-independent SHA-256 keys (`extraction_cache` per file and `pipeline_cache` per sorted document set), toggled via **`Use cache`** in the upload modal.
- **Staged Security & Progress UX:** Hands off cleanly from **`UploadModal`** → **`EncryptingOverlay`** (4-step envelope encryption & byte/nonce verification screen) → **`PipelineProgressOverlay`** (live 5-stage `/api/cases/{case_id}/status` tracker with masked provider slots and per-stage latency).
- **3-Tab Analysis Workbench:**
  - **`Document Locker`**: 4-holder completeness view, encrypted-at-rest preview streaming, bilingual EN/TA plain-language summaries, and key terms.
  - **`Lineage & Matrix`**: Geometry-aware React Flow ownership graph, cross-register comparison matrix, and interactive co-heir discussion tracker (`+ Add Missing Co-Heir` triggers deterministic Agent 5 rescoring).
  - **`Cure & Readiness`**: 3-pillar readiness cards, dispute/informal-credit risk flags, cure logging with authority-evidence guards, Markdown draft viewer/download, and optional detached `.pqc.json` manifest export.

---

## Security & Post-Quantum Readiness

| Layer | Implementation | Honest Operational Boundary |
| :--- | :--- | :--- |
| **Data at Rest (`backend/app/crypto.py`)** | Uploaded documents pass magic-byte signature validation and are encrypted via **AES-256-GCM envelope encryption**: a fresh random 256-bit DEK and 96-bit nonce per file, wrapped by `LANDTITLE_MASTER_KEY` with `AAD = case_id\|doc_id`. Only `.enc` blobs are written to `uploads/`. Decryption happens strictly in RAM (`io.BytesIO` / PyMuPDF streams); legacy `is_encrypted = 0` rows remain readable. | Protects files stored on disk; requires protecting `.env` / `LANDTITLE_MASTER_KEY` via host secrets management in production. |
| **Detached Dossier Signing (`backend/app/pqc_signer.py`)** | Optional **FIPS 204 `ML-DSA-65`** detached manifest signer (`cryptography>=48`). Hashes exported Markdown artifacts (`SHA-256`) + readiness scores into canonical JSON (`GET /api/cases/{case_id}/dossier-signature`) and supports verification (`POST /api/dossier/verify`). | Provides post-quantum tamper-evidence and provenance for exported AI drafts; **not** a statutory IT Act Certifying Authority eSign. |
| **Transport / PQ-TLS (`deploy/Caddyfile.pqc`)** | Reference reverse-proxy configuration terminating TLS 1.3 with hybrid **`X25519MLKEM768`** key exchange (and classical fallback) in front of `:8000` and `:5173`. | **Local development (`http://localhost`) runs over plain HTTP**, not PQ-TLS, unless placed behind the HTTPS edge proxy. |
| **Cloud OCR & Inference** | Only neutralized aliases (`document_01.pdf`) and rendered page images are sent to configured vision/text LLM providers; ground-truth files are never sent. | Cloud OCR requires readable page pixels; sensitive production deployments should use zero-data-retention / private VPC endpoints or self-hosted OCR/VLMs. |

---

## Tech Stack & Benchmarks

- **Backend:** Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLite (WAL mode), PyMuPDF, `cryptography>=48`, `google-genai`, `httpx`
- **Frontend:** React 18, TypeScript, Vite 6, Tailwind CSS v4, `@xyflow/react`, `react-markdown`, `remark-gfm`, `lucide-react`

### Observed 4-Bundle Benchmark (`google/gemini-3-flash-preview` via OpenRouter)

| Bundle | Readiness Score & Status | Discrepancy Recall / Precision | Live Pipeline Runtime |
| :--- | :--- | :---: | :---: |
| **A** | `23/100` · `BLOCKED_HOLD` | `R = 1.00`, `P = 0.83` | `85.0 s` |
| **B** | `53/100` · `BLOCKED_HOLD` | `R = 1.00`, `P = 1.00` | `58.6 s` |
| **C** | `96/100` · `READY` | `R = 1.00`, `P = 1.00` | `60.8 s` |
| **D** | `12/100` · `AUTHORITY_ESCALATION_REQUIRED` | `R = 0.91`, `P = 0.91` | `124.3 s` |

- **Total live 4-bundle API spend:** ~\$0.23 across all 4 live runs.
- **Deterministic Agent 5 execution:** ~`40–49 ms` in Python.
- **Offline content-hash cache replay:** ~`168–213 ms` with `0` outbound LLM calls.
- *Note: Live runtimes and token spend vary with upstream API load, network latency, and document page count.*

---

## Local Setup & Quick Start

> Always use `py` / `py -m pip` on Windows (Python 3.11+), or `python3` on macOS/Linux.

### 1. Environment Configuration
Copy the example env file to repo root `.env` (or `backend/.env`):

```powershell
Copy-Item backend\.env.example .env
```

Generate a 32-byte `LANDTITLE_MASTER_KEY` (required when `ENCRYPTION_ENABLED=true`) and an optional 32-byte `PQC_MLDSA_SEED_B64` (for ML-DSA-65 manifest signing):

```powershell
py -c "import base64, os; print('LANDTITLE_MASTER_KEY=' + base64.b64encode(os.urandom(32)).decode()); print('PQC_MLDSA_SEED_B64=' + base64.b64encode(os.urandom(32)).decode())"
```

Add your LLM provider keys (`OPENROUTER_API_KEYS` primary, and/or `GEMINI_API_KEYS`, `GROQ_API_KEYS`) into `.env`. Never commit `.env` files.

### 2. Backend (FastAPI on Port `8000`)

```powershell
py -m pip install -r backend/requirements.txt
py -m uvicorn app.main:app --app-dir backend --port 8000
```

### 3. Frontend (Vite on Port `5173`)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` (Vite proxies `/api` and `/static` requests to `http://127.0.0.1:8000`).

### 4. Verification Suites

```powershell
# Backend unit & integration tests
py -m pytest -v

# Frontend typecheck & production bundle
cd frontend
npx tsc --noEmit
npm run build
```

---

## Key API Endpoints

- **System Health:** `GET /api/health` (and `/health`) — exposes DB status, active model config, `encryption_enabled`, `encryption_algorithm`, `encryption_key_version`, and `pqc_signing_ready`
- **Bundles & Cases:** `GET /api/bundles`, `GET /api/bundles/{bundle_id}`, `GET/POST /api/cases`, `POST /api/cases/from-bundle/{bundle_id}`, `POST /api/cases/upload`, `GET/DELETE /api/cases/{case_id}`
- **Pipeline & Streaming:** `POST /api/cases/{case_id}/run`, `GET /api/cases/{case_id}/status`, `GET /api/cases/{case_id}/documents/{doc_id}/file`
- **Audit, Co-Heirs, Cures & Drafts:** `/audit`, `/register-matrix`, `/co-heirs`, `/cures`, `/readiness`, `/petitions/{petition_type}`
- **Post-Quantum Manifests:** `GET /api/cases/{case_id}/dossier-signature` (`?download=1` returns `dossier_manifest_<case_id>.pqc.json`), `POST /api/dossier/verify`

---

## Repo Hygiene & Deployment Notes

- `.env`, `backend/.env`, `*.db`, `backend/uploads/`, and `frontend/dist/` are gitignored and must remain untracked.
- For production HTTPS deployments requiring hybrid post-quantum key exchange (`X25519MLKEM768`), place the backend and built frontend behind the edge reverse-proxy config in `deploy/Caddyfile.pqc` (requires Caddy built with Go 1.24+ or an OpenSSL 3.5+ TLS terminator).

## Team Members
- Team Lead Tarun's Github: https://github.com/taruntechbs-code
  
- Member 1 M R Darshan's Github: https://github.com/MRDarshan7

- Member 2 Sri Hershini P's Github: https://github.com/srihershini

- Member 3 Harini P's Github: https://github.com/harini2007-mks
