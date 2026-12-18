"""AES-256-GCM envelope encryption, magic-byte validation, and RAM-only document decryption."""

from __future__ import annotations

import base64
import binascii
from functools import lru_cache
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import PROJECT_ROOT, Settings, get_settings

ENCRYPTION_ALGORITHM = "AES-256-GCM"
ENCRYPTION_ALGORITHM_DETAIL = "AES-256-GCM (Envelope DEK/KEK)"


class DocumentValidationError(ValueError):
    """Raised when an uploaded file fails suffix or magic-byte verification."""


class EnvelopeCryptoError(RuntimeError):
    """Raised when encrypted document metadata or master KEK configuration is invalid."""


@dataclass(frozen=True)
class EncryptedBlob:
    """In-memory representation of an AES-256-GCM envelope-encrypted payload."""

    ciphertext: bytes
    nonce: bytes
    wrapped_dek: bytes
    wrap_nonce: bytes
    key_version: str
    aad: str

    @property
    def nonce_b64(self) -> str:
        return base64.b64encode(self.nonce).decode("ascii")

    @property
    def wrapped_dek_b64(self) -> str:
        return base64.b64encode(self.wrapped_dek).decode("ascii")

    @property
    def wrap_nonce_b64(self) -> str:
        return base64.b64encode(self.wrap_nonce).decode("ascii")

    @property
    def nonce_fingerprint(self) -> str:
        return compute_nonce_fingerprint(self.nonce)


def compute_nonce_fingerprint(nonce: bytes) -> str:
    """Return a non-secret 12-char SHA-256 fingerprint of a nonce for UI telemetry."""
    return hashlib.sha256(nonce).hexdigest()[:12]


def build_document_aad(case_id: str, doc_id: str) -> bytes:
    """Bind envelope ciphertext and DEK wrapping to canonical case_id|doc_id context."""
    return f"{case_id}|{doc_id}".encode("utf-8")


def load_kek(master_key_b64: Optional[str]) -> bytes:
    """Decode and validate a 32-byte base64-encoded AES-256 Key Encryption Key (KEK)."""
    if not master_key_b64 or not str(master_key_b64).strip():
        raise EnvelopeCryptoError(
            "ENCRYPTION_ENABLED=true requires a valid 32-byte base64 LANDTITLE_MASTER_KEY."
        )
    cleaned = str(master_key_b64).strip().strip('"').strip("'")
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        try:
            raw = base64.urlsafe_b64decode(cleaned)
        except (binascii.Error, ValueError) as exc:
            raise EnvelopeCryptoError(
                "LANDTITLE_MASTER_KEY is not valid base64."
            ) from exc
    if len(raw) != 32:
        raise EnvelopeCryptoError(
            f"LANDTITLE_MASTER_KEY must decode to exactly 32 bytes (got {len(raw)})."
        )
    return raw


def validate_document_magic_bytes(raw_bytes: bytes, suffix: str) -> Tuple[str, str]:
    """Verify actual file magic bytes match allowed document extension and return (canonical_ext, mime_type)."""
    ext = suffix.lower()
    if not raw_bytes:
        raise DocumentValidationError("Uploaded file is empty.")

    if ext == ".pdf":
        if not raw_bytes.startswith(b"%PDF"):
            raise DocumentValidationError(
                "Invalid PDF signature: file header does not start with %PDF."
            )
        return ".pdf", "application/pdf"

    if ext == ".png":
        if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise DocumentValidationError("Invalid PNG file signature.")
        return ".png", "image/png"

    if ext in {".jpg", ".jpeg"}:
        if not raw_bytes.startswith(b"\xff\xd8\xff"):
            raise DocumentValidationError("Invalid JPEG file signature.")
        return ext, "image/jpeg"

    if ext == ".webp":
        if len(raw_bytes) < 12 or raw_bytes[:4] != b"RIFF" or raw_bytes[8:12] != b"WEBP":
            raise DocumentValidationError("Invalid WEBP RIFF/WEBP file signature.")
        return ".webp", "image/webp"

    if ext in {".tif", ".tiff"}:
        if not raw_bytes.startswith((b"II*\x00", b"MM\x00*")):
            raise DocumentValidationError("Invalid TIFF byte-order signature.")
        return ext, "image/tiff"

    raise DocumentValidationError(f"Unsupported document extension '{suffix}'.")


@lru_cache(maxsize=8)
def _cached_aesgcm_for_kek(kek_hash: str, kek: bytes) -> AESGCM:
    del kek_hash
    return AESGCM(kek)


def get_cached_kek_cipher(master_key_b64: Optional[str]) -> Tuple[bytes, AESGCM]:
    """Decode KEK once and return a cached (kek_bytes, AESGCM) pair."""
    kek = load_kek(master_key_b64)
    kek_hash = hashlib.sha256(kek).hexdigest()
    return kek, _cached_aesgcm_for_kek(kek_hash, kek)


def encrypt_document(
    raw_bytes: bytes,
    kek: bytes,
    case_id: str,
    doc_id: str,
    key_version: str = "v1",
    *,
    kek_cipher: Optional[AESGCM] = None,
) -> EncryptedBlob:
    """Encrypt raw bytes using a fresh per-file 256-bit DEK wrapped by the KEK under case_id|doc_id AAD."""
    if len(kek) != 32:
        raise EnvelopeCryptoError("KEK must be 32 bytes for AES-256-GCM wrapping.")

    aad = build_document_aad(case_id, doc_id)
    dek = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    wrap_nonce = os.urandom(12)

    ciphertext = AESGCM(dek).encrypt(nonce, raw_bytes, aad)
    wrapper = kek_cipher if kek_cipher is not None else AESGCM(kek)
    wrapped_dek = wrapper.encrypt(wrap_nonce, dek, aad)

    return EncryptedBlob(
        ciphertext=ciphertext,
        nonce=nonce,
        wrapped_dek=wrapped_dek,
        wrap_nonce=wrap_nonce,
        key_version=key_version,
        aad=aad.decode("utf-8"),
    )


def decrypt_document(
    blob: EncryptedBlob,
    kek: bytes,
    case_id: str,
    doc_id: str,
) -> bytes:
    """Unwrap per-file DEK and decrypt ciphertext strictly in memory, verifying case_id|doc_id AAD."""
    if len(kek) != 32:
        raise EnvelopeCryptoError("KEK must be 32 bytes for AES-256-GCM unwrapping.")

    aad = build_document_aad(case_id, doc_id)
    if blob.aad and blob.aad != aad.decode("utf-8"):
        raise InvalidTag("Document AAD binding mismatch.")

    dek = AESGCM(kek).decrypt(blob.wrap_nonce, blob.wrapped_dek, aad)
    return AESGCM(dek).decrypt(blob.nonce, blob.ciphertext, aad)


def resolve_document_disk_path(
    doc_row: Dict[str, Any],
    settings: Optional[Settings] = None,
) -> Path:
    """Locate a case document path on disk (uploads .enc or sample bundle artifact)."""
    cfg = settings or get_settings()
    raw_fp = doc_row.get("file_path")
    if raw_fp:
        p = Path(raw_fp)
        candidate = p.resolve() if p.is_absolute() else (PROJECT_ROOT / p).resolve()
        if candidate.is_file():
            return candidate

    bundle_id = doc_row.get("bundle_id")
    if bundle_id and doc_row.get("filename"):
        candidate = (cfg.resolved_bundles_dir / bundle_id / doc_row["filename"]).resolve()
        if candidate.is_file():
            return candidate

    raise FileNotFoundError(
        f"Document artifact '{doc_row.get('neutral_alias', 'unknown')}' could not be located on disk."
    )


def read_case_document_bytes(
    doc_row: Dict[str, Any],
    *,
    settings: Optional[Settings] = None,
) -> bytes:
    """Return plaintext document bytes in RAM, decrypting AES-256-GCM .enc blobs if is_encrypted=1."""
    cfg = settings or get_settings()
    disk_path = resolve_document_disk_path(doc_row, cfg)
    disk_bytes = disk_path.read_bytes()

    if not doc_row.get("is_encrypted"):
        return disk_bytes

    nonce_b64 = doc_row.get("enc_nonce_b64")
    wrapped_dek_b64 = doc_row.get("wrapped_dek_b64")
    wrap_nonce_b64 = doc_row.get("wrap_nonce_b64")
    if not (nonce_b64 and wrapped_dek_b64 and wrap_nonce_b64):
        raise EnvelopeCryptoError(
            f"Document '{doc_row.get('neutral_alias', doc_row.get('id'))}' is marked encrypted "
            "but envelope metadata is incomplete."
        )

    kek = load_kek(cfg.LANDTITLE_MASTER_KEY)
    case_id = str(doc_row["case_id"])
    doc_id = str(doc_row["id"])
    blob = EncryptedBlob(
        ciphertext=disk_bytes,
        nonce=base64.b64decode(nonce_b64),
        wrapped_dek=base64.b64decode(wrapped_dek_b64),
        wrap_nonce=base64.b64decode(wrap_nonce_b64),
        key_version=str(doc_row.get("enc_key_version") or cfg.ENCRYPTION_KEY_VERSION),
        aad=str(doc_row.get("enc_aad") or f"{case_id}|{doc_id}"),
    )
    return decrypt_document(blob, kek, case_id=case_id, doc_id=doc_id)
