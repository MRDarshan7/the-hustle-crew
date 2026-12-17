"""Agent 1: Multimodal Tamil/English land document extractor and family reader."""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

from pydantic import BaseModel

from .. import db
from ..config import Settings, get_settings
from ..llm_client import LLMRouter
from ..schemas import (
    DocumentType,
    FamilyDocumentSummary,
    GeminiLandDocumentExtraction,
    SiloType,
)

EXTRACTOR_VERSION = "v2_ps1_bilingual"


class DocumentExtractionBundle(BaseModel):
    """Combined structured extraction + plain-language EN/TA family summary."""

    extraction: GeminiLandDocumentExtraction
    family_summary: FamilyDocumentSummary


_DOC_TYPE_TO_SILO = {
    DocumentType.SALE_DEED: SiloType.DOCUMENT_WRITER_SUBREGISTRAR,
    DocumentType.ENCUMBRANCE_CERTIFICATE: SiloType.DOCUMENT_WRITER_SUBREGISTRAR,
    DocumentType.PATTA_CHITTA: SiloType.TALUK_OFFICE,
    DocumentType.FMB_SKETCH: SiloType.TALUK_OFFICE,
    DocumentType.LEGAL_HEIR_CERT: SiloType.TALUK_OFFICE,
    DocumentType.VAO_ADANGAL: SiloType.VILLAGE_ACCOUNTANT,
    DocumentType.FAMILY_KOORCHIT: SiloType.FAMILY_LAWYER,
    DocumentType.PRIVATE_SALE_MEMO: SiloType.FAMILY_LAWYER,
    DocumentType.DEATH_CERTIFICATE: SiloType.FAMILY_LAWYER,
    DocumentType.MONEYLENDER_NOTICE: SiloType.FAMILY_LAWYER,
    DocumentType.LAWYER_NOTICE: SiloType.FAMILY_LAWYER,
    DocumentType.CIVIL_SUIT_SUMMONS: SiloType.FAMILY_LAWYER,
}


def map_document_type_to_silo(doc_type: DocumentType) -> SiloType:
    """Map an extracted DocumentType to one of the 4 institutional/family silos."""
    return _DOC_TYPE_TO_SILO.get(doc_type, SiloType.FAMILY_LAWYER)


_EXTRACTOR_SYSTEM_INSTRUCTION = """You are a meticulous Tamil Nadu land-record document analyst and bilingual (English + Tamil) family reader.
Inspect ONLY the visual pages of this single document artifact.

Rules:
1. Extract ONLY facts directly visible in this file (printed text, Tamil-only script, handwritten margin notes, rubber stamps, pencil/dotted lines on sketches, FMB abutting survey numbers, kist/tax figures, GPA/mortgage rows, dates, names).
2. NEVER invent missing deeds, guess other documents not in this file, or assume outcomes.
3. Classify `document_type` into the closest enum from:
   SALE_DEED, PATTA_CHITTA, VAO_ADANGAL, ENCUMBRANCE_CERTIFICATE, FMB_SKETCH,
   LEGAL_HEIR_CERT, FAMILY_KOORCHIT, PRIVATE_SALE_MEMO, DEATH_CERTIFICATE,
   MONEYLENDER_NOTICE, LAWYER_NOTICE, CIVIL_SUIT_SUMMONS.
   (If a single PDF bundles a death record + moneylender notice, or lawyer notice + civil suit summons, capture ALL facts from both pages in `extracted_fields`, `parties`, `handwritten_margin_notes`, and `anomalies_observed`.)
4. Record `language_detected` as ISO codes observed in the file (e.g. ["ta", "en"] or ["ta"]).
5. Capture exact spelling of names as written (do not silently auto-correct transliteration variants like Subramanian vs Subramaniyan or Velayutham vs Velayudam).
6. For `patta_number`, set strictly to `null` UNLESS an explicit `"Patta"` / `"பட்டா"` label with that number appears in this document. If a Sale Deed mentions a prior vendor's Patta reference (e.g., `"Patta No. 412 (விற்பனையாளர் பட்டா)"`), you may record that number and note in `handwritten_margin_notes` that it is the vendor's historical Patta reference.
7. Extract EVERY family member, co-heir, absent daughter/son, or grandchild of a predeceased heir mentioned anywhere in printed text, Tamil script, margin notes, Koorchit, or suit/notice recitals into `extracted_fields.parties` with their exact `role` and `status_note` (e.g. city/overseas location, deceased, or omitted from deed/notice).
8. Do NOT report normal historical mother-deed recitals (e.g., "prior Sale Deed 1120/2003" or "Settlement Deed 214/1968") or 2025/2026 document dates as `anomalies_observed`. Only flag actual legal/physical/encumbrance defects or handwritten/Tamil warnings visible on the page.
9. For `survey_numbers`, `old_survey_numbers`, and `resurvey_numbers`, record every survey number visible and clearly separate old vs resurvey if indicated.
10. For `encumbrance_entries`, record mortgages, GPAs, private sale agreements/memos, and whether a Discharge/Cancellation receipt is recorded.
11. In `family_summary`, write warm, clear, jargon-free explanations in BOTH English and Tamil (`plain_summary_en`, `plain_summary_ta`) so elderly owners and overseas heirs understand what this paper says and why it matters. Explain key Tamil/revenue terms (e.g., Patta, Chitta, Adangal, Koorchit, Kist, Poramboke, FMB, EC) in `key_terms_explained`."""


class SiloDocumentExtractor:
    """Agent 1 implementation backed by Gemini Flash multimodal + SHA-256 SQLite cache."""

    def __init__(
        self,
        router: LLMRouter,
        settings: Optional[Settings] = None,
    ) -> None:
        self.router = router
        self.settings = settings or get_settings()

    def extract_and_summarize_sync(
        self,
        file_path: Optional[Path],
        neutral_alias: str,
        hint_document_type: Optional[DocumentType] = None,
        *,
        force_reextract: bool = False,
        use_cache: bool = True,
        file_sha256: Optional[str] = None,
        file_bytes: Optional[bytes] = None,
    ) -> Tuple[GeminiLandDocumentExtraction, FamilyDocumentSummary]:
        """Extract structured fields and EN/TA family summary, using SHA-256 + model cache when enabled."""
        db_path = self.settings.resolved_database_path
        if file_sha256:
            sha256 = file_sha256
        elif file_bytes is not None:
            import hashlib

            sha256 = hashlib.sha256(file_bytes).hexdigest()
        elif file_path is not None:
            sha256 = db.compute_file_sha256(file_path)
        else:
            raise ValueError("Either file_path, file_bytes, or file_sha256 is required.")

        active_model = (
            self.settings.OPENROUTER_MODEL
            if self.settings.openrouter_configured
            else self.settings.GEMINI_FLASH_MODEL
        )

        if use_cache and not force_reextract:
            cached = db.get_cached_extraction_by_sha256(
                db_path,
                sha256,
                extractor_version=EXTRACTOR_VERSION,
                model_name=active_model,
            )
            if cached is not None and cached.get("extraction") and cached.get("family_summary"):
                extraction = GeminiLandDocumentExtraction.model_validate(cached["extraction"])
                extraction.source_file = neutral_alias
                summary = FamilyDocumentSummary.model_validate(cached["family_summary"])
                return extraction, summary

        hint_clause = (
            f"\nOptional non-binding structural hint: expected category may relate to {hint_document_type.value}, "
            "but rely strictly on what you read on the pages."
            if hint_document_type
            else ""
        )
        prompt = (
            f"Analyze document `{neutral_alias}` carefully across all rendered pages.{hint_clause}\n"
            "Return `extraction` (with `source_file` set to `"
            + neutral_alias
            + "`) and `family_summary` in valid JSON."
        )

        if hasattr(self.router, "generate_multimodal_structured_sync"):
            kwargs: Dict[str, Any] = {
                "file_path": file_path,
                "prompt": prompt,
                "model_cls": DocumentExtractionBundle,
                "system_instruction": _EXTRACTOR_SYSTEM_INSTRUCTION,
                "model_name": self.settings.GEMINI_FLASH_MODEL,
                "dpi": 190,
                "thinking_level": "LOW",
                "stage": f"agent1:{neutral_alias}",
            }
            if file_bytes is not None:
                kwargs["file_bytes"] = file_bytes
                kwargs["filename_hint"] = neutral_alias
            bundle = self.router.generate_multimodal_structured_sync(**kwargs)
        else:
            import asyncio

            kwargs_async: Dict[str, Any] = {
                "file_path": file_path,
                "prompt": prompt,
                "model_cls": DocumentExtractionBundle,
                "system_instruction": _EXTRACTOR_SYSTEM_INSTRUCTION,
                "model_name": self.settings.GEMINI_FLASH_MODEL,
                "dpi": 190,
                "thinking_level": "LOW",
                "stage": f"agent1:{neutral_alias}",
            }
            if file_bytes is not None:
                kwargs_async["file_bytes"] = file_bytes
                kwargs_async["filename_hint"] = neutral_alias
            bundle = asyncio.run(
                self.router.generate_multimodal_structured(**kwargs_async)
            )

        extraction = bundle.extraction
        extraction.source_file = neutral_alias
        summary = bundle.family_summary
        silo = map_document_type_to_silo(extraction.document_type)
        recorded_model = getattr(self.router, "last_model_used", None) or active_model

        db.upsert_cached_extraction(
            db_path,
            sha256=sha256,
            document_type=extraction.document_type.value,
            extraction=extraction.model_dump(mode="json"),
            family_summary=summary.model_dump(mode="json"),
            model_name=recorded_model,
            extractor_version=EXTRACTOR_VERSION,
            silo=silo.value,
        )
        return extraction, summary

    async def extract_and_summarize(
        self,
        file_path: Optional[Path],
        neutral_alias: str,
        hint_document_type: Optional[DocumentType] = None,
        *,
        force_reextract: bool = False,
        use_cache: bool = True,
        file_sha256: Optional[str] = None,
        file_bytes: Optional[bytes] = None,
    ) -> Tuple[GeminiLandDocumentExtraction, FamilyDocumentSummary]:
        """Async wrapper delegating to extract_and_summarize_sync without extra event loops."""
        import asyncio

        return await asyncio.to_thread(
            self.extract_and_summarize_sync,
            file_path=file_path,
            neutral_alias=neutral_alias,
            hint_document_type=hint_document_type,
            force_reextract=force_reextract,
            use_cache=use_cache,
            file_sha256=file_sha256,
            file_bytes=file_bytes,
        )
