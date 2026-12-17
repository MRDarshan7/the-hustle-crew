# Landtitle AI — Tangled Land Records & Temenos Collateral Pre-Processor

> **K! Hacks 4.0 (Round 2) — Problem Statement 1: Tangled Land Records**  
> Integrated as a collateral pre-processor for **Temenos Transact / Origination Collateral Management**.

## Overview

Landtitle AI ingests multi-document Tamil Nadu land record bundles (Sale Deeds, Taluk Patta/Chitta, handwritten VAO Adangal notes, Sub-Registrar Encumbrance Certificates, and FMB boundary sketches), detects cross-silo legal and geometric title discrepancies, tracks curative actions, and emits a camelCase **Temenos Collateral Bridge** payload.

### Current Status: Phase 1 (Core FastAPI Backend Scaffold)
- **Read-only Contracts & Synthetic Bundles:** Located under `data/schemas/`, `data/bundles/`, and `data/raw_references/`.
- **Backend Scaffold (`backend/app/`):**
  - `config.py`: `pydantic-settings` configuration reading `.env` (no `GEMINI_API_KEY` required at startup).
  - `schemas.py`: Native Pydantic v2 models (`Optional[...]`, enums) compatible with `google-genai` `response_schema`, plus camelCase Temenos Collateral Bridge models.
  - `db.py`: SQLite schema and CRUD helpers (`cases`, `document_extractions` with SHA-256 content cache, `audit_results`, `cure_events`).
  - `main.py`: FastAPI app with lifespan SQLite initialization, CORS (`http://localhost:5173`), and read-only `/static/bundles/` mount.
  - `routers/cases.py`: Phase 1 REST endpoints for health, bundle discovery, case lifecycle, extraction cache inspection, audit snapshots, and cure events.
  - `agents/interfaces.py`: Typed abstract/stub interfaces for Agents 1–5 (live Gemini execution wired in Phase 2).

## Local Setup (Windows / Python 3.11)

Always use `py` and `py -m pip`:

```powershell
# 1. Install backend dependencies
py -m pip install -r backend/requirements.txt

# 2. (Optional) Copy environment template
Copy-Item backend\.env.example backend\.env

# 3. Run the FastAPI server from repository root
py -m uvicorn backend.app.main:app --reload --port 8000
```

## API Docs & Static Bundles

Once running on port `8000`:
- Swagger UI: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health`
- Static bundle artifacts: `http://localhost:8000/static/bundles/<bundle_id>/<filename>`

## Team Members
- Team Lead Tarun's Github: https://github.com/taruntechbs-code
  
- Member 1 M R Darshan's Github: https://github.com/MRDarshan7

- Member 2 Sri Hershini P's Github: https://github.com/srihershini

- Member 3 Harini P's Github: https://github.com/harini2007-mks

