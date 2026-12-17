"""Tests for AES-256-GCM envelope encryption, magic-byte validation, and RAM-only decryption."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pymupdf
import pytest
from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.config import get_settings
from backend.app.crypto import (
    EnvelopeCryptoError,
    compute_nonce_fingerprint,
    decrypt_document,
    encrypt_document,
    load_kek,
    read_case_document_bytes,
)
from backend.app.llm_client import _render_file_to_raw_images
from backend.app.main import create_app


def _make_sample_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Landtitle AI Sample Patta Extract 814")
    raw = doc.tobytes()
    doc.close()
    return raw


def test_aes_gcm_roundtrip_and_unique_dek_nonce() -> None:
    kek = os.urandom(32)
    kek_b64 = base64.b64encode(kek).decode("ascii")
    assert load_kek(kek_b64) == kek

    payload = b"%PDF-1.4\nLand Record Secret Payload\n%%EOF"
    blob1 = encrypt_document(payload, kek, case_id="CASE-1", doc_id="1", key_version="v1")
    blob2 = encrypt_document(payload, kek, case_id="CASE-1", doc_id="1", key_version="v1")

    assert blob1.ciphertext != payload
    assert not blob1.ciphertext.startswith(b"%PDF")
    assert blob1.nonce != blob2.nonce
    assert blob1.wrap_nonce != blob2.wrap_nonce
    assert blob1.wrapped_dek != blob2.wrapped_dek
    assert len(compute_nonce_fingerprint(blob1.nonce)) == 12

    assert decrypt_document(blob1, kek, case_id="CASE-1", doc_id="1") == payload
    assert decrypt_document(blob2, kek, case_id="CASE-1", doc_id="1") == payload


def test_aes_gcm_tamper_and_aad_mismatch_raise_invalid_tag() -> None:
    kek = os.urandom(32)
    payload = b"%PDF-1.4\nOriginal Survey Extract"
    blob = encrypt_document(payload, kek, case_id="CASE-A", doc_id="10")

    # Wrong doc_id / case_id AAD
    with pytest.raises(InvalidTag):
        decrypt_document(blob, kek, case_id="CASE-A", doc_id="11")
    with pytest.raises(InvalidTag):
        decrypt_document(blob, kek, case_id="CASE-B", doc_id="10")

    # Tampered ciphertext
    tampered_cipher = bytearray(blob.ciphertext)
    tampered_cipher[0] ^= 0xFF
    bad_blob = type(blob)(
        ciphertext=bytes(tampered_cipher),
        nonce=blob.nonce,
        wrapped_dek=blob.wrapped_dek,
        wrap_nonce=blob.wrap_nonce,
        key_version=blob.key_version,
        aad=blob.aad,
    )
    with pytest.raises(InvalidTag):
        decrypt_document(bad_blob, kek, case_id="CASE-A", doc_id="10")

    # Invalid KEK config fails closed
    with pytest.raises(EnvelopeCryptoError):
        load_kek("")
    with pytest.raises(EnvelopeCryptoError):
        load_kek(base64.b64encode(b"short-key").decode("ascii"))


def test_upload_encrypts_to_enc_rejects_spoofed_magic_and_decrypts_in_ram(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "enc_test.db"
    uploads_dir = tmp_path / "uploads"
    master_b64 = base64.b64encode(os.urandom(32)).decode("ascii")

    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOADS_DIR", str(uploads_dir))
    monkeypatch.setenv("ENCRYPTION_ENABLED", "true")
    monkeypatch.setenv("ENCRYPTION_KEY_VERSION", "v1")
    monkeypatch.setenv("LANDTITLE_MASTER_KEY", master_b64)
    get_settings.cache_clear()

    pdf_bytes = _make_sample_pdf_bytes()
    app = create_app()
    with TestClient(app) as client:
        # Spoofed magic bytes (.pdf containing HTML) -> 400 and zero DB rows
        spoofed = client.post(
            "/api/cases/upload",
            data={"case_name": "Spoofed Case"},
            files=[("files", ("fake_deed.pdf", b"<html><body>not pdf</body></html>", "application/pdf"))],
        )
        assert spoofed.status_code == 400
        assert len(client.get("/api/cases").json()) == 0

        # Valid PDF upload -> encrypted .enc on disk
        up = client.post(
            "/api/cases/upload",
            data={"case_name": "Encrypted Estate Case"},
            files=[("files", ("mother_deed.pdf", pdf_bytes, "application/pdf"))],
        )
        assert up.status_code == 201
        body = up.json()
        case_id = body["case_id"]
        doc = body["documents"][0]
        assert doc["neutral_alias"] == "document_01.pdf"
        assert doc["is_encrypted"] is True
        assert doc["enc_key_version"] == "v1"
        assert doc["file_path"].endswith("document_01.pdf.enc")

        on_disk = Path(doc["file_path"]).read_bytes()
        assert not on_disk.startswith(b"%PDF")
        assert on_disk != pdf_bytes

        # Summary includes telemetry without secrets or original filenames
        summary = body["encryption_summary"]
        assert summary["enabled"] is True
        assert summary["algorithm"] == "AES-256-GCM (Envelope DEK/KEK)"
        assert summary["aad_binding"] == "case_id|doc_id"
        assert summary["transit_mode"] == "local-dev-http"
        assert summary["plaintext_bytes_total"] == len(pdf_bytes)
        assert summary["ciphertext_bytes_total"] == len(on_disk)
        assert len(summary["files"]) == 1
        assert summary["files"][0]["neutral_alias"] == "document_01.pdf"
        assert len(summary["files"][0]["nonce_fingerprint"]) == 12

        summary_str = json.dumps(summary)
        assert master_b64 not in summary_str
        assert "mother_deed" not in summary_str

        # In-memory decrypt helper and stream endpoint return exact PDF bytes
        raw_doc_row = db.list_case_documents(db_file, case_id)[0]
        assert read_case_document_bytes(raw_doc_row, settings=get_settings()) == pdf_bytes
        rendered = _render_file_to_raw_images(
            file_bytes=read_case_document_bytes(raw_doc_row, settings=get_settings()),
            filename_hint=raw_doc_row["neutral_alias"],
        )
        assert len(rendered) == 1 and rendered[0][1] == "image/png"

        stream = client.get(doc["static_url"])
        assert stream.status_code == 200
        assert stream.headers["content-type"].startswith("application/pdf")
        assert stream.content == pdf_bytes

        # Legacy unencrypted row (is_encrypted=0) continues reading normally
        legacy_path = uploads_dir / case_id / "legacy_scan.png"
        tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
        legacy_path.write_bytes(tiny_png)
        legacy_row = db.upsert_case_document(
            db_file,
            case_id=case_id,
            filename="legacy_scan.png",
            neutral_alias="document_02.png",
            display_label="Family Record #2",
            sha256="b" * 64,
            file_path=str(legacy_path),
            is_encrypted=False,
        )
        assert legacy_row["is_encrypted"] is False
        assert read_case_document_bytes(legacy_row, settings=get_settings()) == tiny_png

    # Fail closed if LANDTITLE_MASTER_KEY is removed while ENCRYPTION_ENABLED=true
    monkeypatch.setenv("LANDTITLE_MASTER_KEY", "")
    get_settings.cache_clear()
    app_bad = create_app()
    with TestClient(app_bad) as client_bad:
        failed_up = client_bad.post(
            "/api/cases/upload",
            files=[("files", ("doc.pdf", pdf_bytes, "application/pdf"))],
        )
        assert failed_up.status_code == 503

    get_settings.cache_clear()
