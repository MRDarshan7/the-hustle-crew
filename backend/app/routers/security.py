"""Security & post-quantum detached dossier signing routes for Landtitle AI."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status

from .. import db
from ..config import Settings, get_settings
from ..pqc_signer import (
    PQCSignerError,
    build_signed_dossier_manifest,
    verify_signed_dossier_manifest,
)

router = APIRouter(prefix="/api", tags=["security"])


@router.get("/cases/{case_id}/dossier-signature")
def get_case_dossier_signature(
    case_id: str,
    download: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
) -> Any:
    """Build and return an ML-DSA-65 detached JSON manifest over exported case petitions and scores."""
    if not settings.pqc_signing_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ML-DSA-65 detached signing is disabled or unavailable in this environment.",
        )

    db_path = settings.resolved_database_path
    case_row = db.get_case(db_path, case_id)
    if case_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found.",
        )

    artifacts = db.list_latest_case_artifacts(db_path, case_id)
    artifacts_dict: Dict[str, str] = {
        f"{art['artifact_type']}.md": art["content_markdown"]
        for art in artifacts
        if art.get("artifact_type") and art.get("content_markdown") is not None
    }

    readiness_row = db.get_latest_readiness_assessment(db_path, case_id)
    scores_summary: Dict[str, Any] = {}
    if readiness_row is not None and isinstance(readiness_row.get("assessment"), dict):
        assess = readiness_row["assessment"]
        scores_summary = {
            "title_readiness_score": assess.get("title_readiness_score"),
            "overall_status": assess.get("overall_status"),
            "collateral_status": assess.get("collateral_status"),
            "fair_sale": (assess.get("fair_sale") or {}).get("score"),
            "proper_inheritance": (assess.get("proper_inheritance") or {}).get("score"),
            "bank_pledge": (assess.get("bank_pledge") or {}).get("score"),
        }

    try:
        manifest = build_signed_dossier_manifest(
            case_id=case_id,
            artifacts_dict=artifacts_dict,
            scores_summary=scores_summary,
            seed_b64=settings.PQC_MLDSA_SEED_B64 or "",
        )
    except PQCSignerError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    if download:
        return Response(
            content=json.dumps(manifest, indent=2, ensure_ascii=False),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="dossier_manifest_{case_id}.pqc.json"'
            },
        )
    return manifest


@router.post("/dossier/verify")
def verify_dossier_signature(
    payload: Dict[str, Any] = Body(...),
) -> Dict[str, Any]:
    """Verify a detached ML-DSA-65 dossier manifest (with optional artifact content map)."""
    if "manifest" in payload and isinstance(payload["manifest"], dict):
        manifest = payload["manifest"]
        artifacts_content: Optional[Dict[str, str]] = (
            payload["artifacts"]
            if isinstance(payload.get("artifacts"), dict)
            else None
        )
    else:
        manifest = payload
        artifacts_content = None

    return verify_signed_dossier_manifest(
        manifest_dict=manifest,
        artifacts_content=artifacts_content,
    )
