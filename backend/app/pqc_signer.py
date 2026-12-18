"""Optional FIPS 204 ML-DSA-65 detached dossier manifest signer and verifier."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

try:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric import mldsa as _mldsa

    MLDSA_AVAILABLE = hasattr(_mldsa, "MLDSA65PrivateKey") and hasattr(
        _mldsa, "MLDSA65PublicKey"
    )
except Exception:  # pragma: no cover - older cryptography fallback
    _mldsa = None  # type: ignore[assignment]
    InvalidSignature = Exception  # type: ignore[misc,assignment]
    MLDSA_AVAILABLE = False

MLDSA65_ALGORITHM = "ML-DSA-65 (FIPS 204)"
MLDSA65_CONTEXT_STR = "landtitle-ai-dossier-v1"
MLDSA65_CONTEXT = MLDSA65_CONTEXT_STR.encode("ascii")
LEGAL_NOTICE = (
    "Post-quantum tamper-evidence and provenance for exported AI drafts; "
    "not a statutory IT Act Certifying Authority eSign."
)


class PQCSignerError(RuntimeError):
    """Raised when ML-DSA-65 signing is unavailable or misconfigured."""


def is_mldsa65_supported() -> bool:
    """Return True if the installed cryptography package exposes FIPS 204 ML-DSA-65."""
    return MLDSA_AVAILABLE


def validate_seed_b64(seed_b64: Optional[str]) -> bytes:
    """Decode and validate a 32-byte base64 ML-DSA-65 seed."""
    if not seed_b64 or not str(seed_b64).strip():
        raise PQCSignerError("PQC_MLDSA_SEED_B64 is not configured.")
    cleaned = str(seed_b64).strip().strip('"').strip("'")
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        try:
            raw = base64.urlsafe_b64decode(cleaned)
        except (binascii.Error, ValueError) as exc:
            raise PQCSignerError("PQC_MLDSA_SEED_B64 is not valid base64.") from exc
    if len(raw) != 32:
        raise PQCSignerError(
            f"PQC_MLDSA_SEED_B64 must decode to exactly 32 bytes (got {len(raw)})."
        )
    return raw


def get_signing_public_key_info(seed_b64: Optional[str]) -> Dict[str, str]:
    """Derive public ML-DSA-65 metadata and raw public key without exposing seed bytes."""
    if not MLDSA_AVAILABLE or _mldsa is None:
        raise PQCSignerError(
            "ML-DSA-65 signing requires cryptography>=48 with mldsa support."
        )
    seed = validate_seed_b64(seed_b64)
    public_bytes = _mldsa.MLDSA65PrivateKey.from_seed_bytes(seed).public_key().public_bytes_raw()
    return {
        "algorithm": MLDSA65_ALGORITHM,
        "context": MLDSA65_CONTEXT_STR,
        "key_id": hashlib.sha256(public_bytes).hexdigest()[:16],
        "public_key_b64": base64.b64encode(public_bytes).decode("ascii"),
    }


def build_signed_dossier_manifest(
    case_id: str,
    artifacts_dict: Dict[str, str],
    scores_summary: Dict[str, Any],
    seed_b64: str,
) -> Dict[str, Any]:
    """Canonicalize exported artifact SHA-256 digests + scores and sign with ML-DSA-65."""
    if not MLDSA_AVAILABLE or _mldsa is None:
        raise PQCSignerError(
            "ML-DSA-65 signing requires cryptography>=48 with mldsa support."
        )

    seed = validate_seed_b64(seed_b64)
    private_key = _mldsa.MLDSA65PrivateKey.from_seed_bytes(seed)
    public_key = private_key.public_key()
    public_bytes = public_key.public_bytes_raw()

    signed_at_utc = datetime.now(timezone.utc).isoformat()
    artifact_hashes_sha256: Dict[str, str] = {
        str(name): hashlib.sha256((content or "").encode("utf-8")).hexdigest()
        for name, content in sorted(artifacts_dict.items())
    }

    canonical_payload_obj: Dict[str, Any] = {
        "case_id": case_id,
        "signed_at_utc": signed_at_utc,
        "artifact_hashes_sha256": artifact_hashes_sha256,
        "scores_summary": scores_summary,
    }
    payload_json = json.dumps(
        canonical_payload_obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    signature = private_key.sign(
        payload_json.encode("utf-8"),
        context=MLDSA65_CONTEXT,
    )

    return {
        "algorithm": MLDSA65_ALGORITHM,
        "context": MLDSA65_CONTEXT_STR,
        "signed_at_utc": signed_at_utc,
        "case_id": case_id,
        "artifact_hashes_sha256": artifact_hashes_sha256,
        "scores_summary": scores_summary,
        "payload_json": payload_json,
        "signature_b64": base64.b64encode(signature).decode("ascii"),
        "public_key_b64": base64.b64encode(public_bytes).decode("ascii"),
        "legal_notice": LEGAL_NOTICE,
    }


def verify_signed_dossier_manifest(
    manifest_dict: Dict[str, Any],
    artifacts_content: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Verify an ML-DSA-65 detached dossier manifest (and optional supplied artifacts)."""
    algorithm = str(manifest_dict.get("algorithm") or MLDSA65_ALGORITHM)
    if not MLDSA_AVAILABLE or _mldsa is None:
        return {
            "valid": False,
            "reason": "ML-DSA-65 verification unavailable (cryptography<48).",
            "algorithm": algorithm,
        }

    if algorithm != MLDSA65_ALGORITHM:
        return {
            "valid": False,
            "reason": f"Unsupported signature algorithm '{algorithm}'.",
            "algorithm": algorithm,
        }

    context_str = manifest_dict.get("context")
    if context_str != MLDSA65_CONTEXT_STR:
        return {
            "valid": False,
            "reason": "Invalid or missing ML-DSA-65 domain context.",
            "algorithm": algorithm,
        }

    payload_json = manifest_dict.get("payload_json")
    sig_b64 = manifest_dict.get("signature_b64")
    pub_b64 = manifest_dict.get("public_key_b64")
    if not (
        isinstance(payload_json, str)
        and isinstance(sig_b64, str)
        and isinstance(pub_b64, str)
    ):
        return {
            "valid": False,
            "reason": "Manifest missing payload_json, signature_b64, or public_key_b64.",
            "algorithm": algorithm,
        }

    try:
        pub_bytes = base64.b64decode(pub_b64, validate=True)
        sig_bytes = base64.b64decode(sig_b64, validate=True)
        public_key = _mldsa.MLDSA65PublicKey.from_public_bytes(pub_bytes)
        public_key.verify(sig_bytes, payload_json.encode("utf-8"), context=MLDSA65_CONTEXT)
    except (binascii.Error, ValueError, InvalidSignature) as exc:
        return {
            "valid": False,
            "reason": f"ML-DSA-65 signature verification failed ({type(exc).__name__}).",
            "algorithm": algorithm,
        }

    try:
        parsed_payload = json.loads(payload_json)
    except json.JSONDecodeError:
        return {
            "valid": False,
            "reason": "Signed payload_json is not valid JSON.",
            "algorithm": algorithm,
        }

    signed_hashes = parsed_payload.get("artifact_hashes_sha256")
    if not isinstance(signed_hashes, dict):
        return {
            "valid": False,
            "reason": "Signed payload missing artifact_hashes_sha256 map.",
            "algorithm": algorithm,
        }

    # Ensure outer manifest wrapper fields were not mutated independently
    if "artifact_hashes_sha256" in manifest_dict and (
        manifest_dict["artifact_hashes_sha256"] != signed_hashes
    ):
        return {
            "valid": False,
            "reason": "Outer artifact_hashes_sha256 differs from signed payload.",
            "algorithm": algorithm,
        }
    if "case_id" in manifest_dict and manifest_dict["case_id"] != parsed_payload.get("case_id"):
        return {
            "valid": False,
            "reason": "Outer case_id differs from signed payload.",
            "algorithm": algorithm,
        }

    if artifacts_content is not None:
        for name, content in artifacts_content.items():
            expected_digest = signed_hashes.get(name)
            actual_digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            if expected_digest != actual_digest:
                return {
                    "valid": False,
                    "reason": f"Artifact hash mismatch for '{name}'.",
                    "algorithm": algorithm,
                }

    return {
        "valid": True,
        "reason": "ML-DSA-65 detached signature verified against canonical payload.",
        "algorithm": algorithm,
    }
