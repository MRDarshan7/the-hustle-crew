# Landtitle AI — Tangled Land Record Unifier & Title Readiness Assistant

> **K! Hacks 4.0 (Round 2) — Problem Statement 1: Tangled Land Records**

## Overview

**Landtitle AI** helps families, buyers, revenue applicants, and legal counsel untangle multi-generational Tamil Nadu land records held across four fragmented sources and assess readiness for **Fair Sale**, **Proper Inheritance**, and **Bank Pledge**.

### Core Capabilities (PS1 Alignment)
- **Plain-Language EN/TA Family Reader:** Translates dense, faded, handwritten, and bilingual (Tamil & English) land papers into clear summaries for family members and heirs.
- **4-Holder Document Unification:** Consolidates documents across all four institutional and family holders:
  1. `Village Accountant` (VAO Adangal / Chitta notes & kist remarks)
  2. `Taluk Office` (Computerized Patta/Chitta, FMB Sketches, Survey Correlation)
  3. `Document Writer / Sub-Registrar` (Mother Sale Deeds, Encumbrance Certificates, GPAs)
  4. `Family / Lawyer` (Unregistered Koorchits, private sale memos, death records, moneylender notices, lawyer/civil suit notices)
- **Cross-Register Comparison Matrix:** Compares owner names, survey/resurvey numbers, extents (acres/hectares), N/S/E/W boundaries, and encumbrance/mutation notes side by side.
- **Hand-to-Hand & Deceased-Parent Lineage Tracking:** Traces registered conveyances, informal oral/koorchit splits, unmutated deceased-pattadar gaps, GPAs, and disputed claims.
- **Absent Co-Heir Discussion & Participation Tracking:** Tracks resident, domestic-absent, overseas-absent, and omitted branch heirs (`NOT_CONTACTED`, `BRIEF_SHARED`, `QUESTIONS_RAISED`, `CONSENTED`, `OBJECTION_RAISED`).
- **3-Pillar Title Readiness & Informal-Credit Risk Flags:** Evaluates **Fair Sale**, **Proper Inheritance**, and **Bank Pledge** readiness alongside dispute/delay risk and informal-credit exposure.
- **Revenue Authority & Civil Court Escalation Boundary:** Landtitle AI drafts structured briefs, checklists, and escalation dossiers to prepare cases for Tahsildars, Taluk Surveyors, and Civil Courts—it **does not adjudicate ownership** or replace statutory authorities.

### Current Status: Phase 1.5 (Core FastAPI Backend Scaffold)
- `backend/app/config.py`: `pydantic-settings` configuration reading `.env` (no `GEMINI_API_KEY` required at startup).
- `backend/app/privacy.py`: Neutral document alias and display-label masking (`document_01.pdf`, etc.) to prevent filename/folder leakage in prompts and UI listings.
- `backend/app/schemas.py`: Native Pydantic v2 models (`Optional[...]`, enums) compatible with `google-genai` `response_schema`, covering 4-holder silos, register comparison matrix, title lineage, co-heir tracking, 12 discrepancy categories, 3-pillar readiness assessment, and escalation artifacts.
- `backend/app/db.py`: SQLite persistence (`cases`, `extraction_cache`, `case_documents`, `co_heir_records`, `cure_events`, `audit_results`, `readiness_assessments`, `case_artifacts`).
- `backend/app/main.py`: FastAPI app with lifespan DB initialization, CORS (`http://localhost:5173`), `/api/health` + `/health`, and read-only `/static/bundles/` mount.
- `backend/app/routers/cases.py`: REST endpoints for bundles, case CRUD, multi-file upload, register matrix, co-heir tracking, cure logging, readiness assessment, and petition drafts (`POST /api/cases/{case_id}/run` returns HTTP `501` pending Phase 2 live agent wiring).
- `backend/app/agents/interfaces.py`: Typed Protocols and Phase 1.5 stubs for the 5 agents (`DocumentExtractionAgent`, `TitleLineageAgent`, `DiscrepancyAuditorAgent`, `TitleCureAndConsensusAgent`, `ReadinessScorerAgent`).

## Local Setup (Windows / Python 3.11)

Always use `py` and `py -m pip`:

```powershell
# 1. Install backend dependencies
py -m pip install -r backend/requirements.txt

# 2. (Optional) Copy environment template (config.py loads root .env automatically, falling back to backend/.env)
Copy-Item backend\.env.example backend\.env

# 3. Run the FastAPI server from repository root
py -m uvicorn backend.app.main:app --reload --port 8000
```

### Frontend Workbench (React + Vite + TypeScript)

```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` (Vite proxies `/api` and `/static` to `http://127.0.0.1:8000`).

## API Docs & Key Endpoints

Once running on port `8000`:
- Swagger UI: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/api/health` (alias: `/health`)
- Case bundles: `GET /api/bundles` & `GET /api/bundles/{bundle_id}`
- Cases & upload: `GET/POST /api/cases`, `POST /api/cases/upload`, `GET/DELETE /api/cases/{case_id}`
- Analysis & tracking: `/audit`, `/register-matrix`, `/co-heirs`, `/cures`, `/readiness`, `/petitions/{petition_type}`

## Team Members
- Team Lead Tarun's Github: https://github.com/taruntechbs-code
  
- Member 1 M R Darshan's Github: https://github.com/MRDarshan7

- Member 2 Sri Hershini P's Github: https://github.com/srihershini

- Member 3 Harini P's Github: https://github.com/harini2007-mks
