"""Neutral document aliasing and display-label masking utilities.

Ensures LLM prompts and UI listings do not leak revealing terms
from source filenames or bundle directory names.
"""

import re
from typing import Optional


_DOC_TYPE_NEUTRAL_LABELS = {
    "SALE_DEED": "Sale Deed",
    "PATTA_CHITTA": "Patta / Chitta Extract",
    "VAO_ADANGAL": "Village Account / Adangal Extract",
    "ENCUMBRANCE_CERTIFICATE": "Encumbrance Certificate",
    "FMB_SKETCH": "Field Measurement Sketch",
    "LEGAL_HEIR_CERT": "Legal Heirship Certificate",
    "FAMILY_KOORCHIT": "Family Partition Memo",
    "UNREGISTERED_KOORCHIT": "Family Partition Memo",
    "PRIVATE_SALE_MEMO": "Private Transfer Memo",
    "UNREGISTERED_CHAIN_MEMO": "Private Family / Transfer Memo",
    "DEATH_CERTIFICATE": "Death Record",
    "MONEYLENDER_NOTICE": "Credit Demand Notice",
    "DEATH_AND_MONEYLENDER_NOTICE": "Vital & Credit Notice Packet",
    "DEATH_CERT_AND_PRIVATE_NOTICE": "Vital & Credit Notice Packet",
    "LAWYER_NOTICE": "Legal Correspondence",
    "LAWYER_SCRUTINY_SLIP": "Legal Review Note",
    "LAWYER_SCRUTINY_NOTE": "Legal Review Note",
    "CIVIL_SUIT_SUMMONS": "Court Filing Record",
    "LAWYER_NOTICE_AND_CIVIL_SUIT": "Legal Notice & Court Filing",
}


def build_neutral_doc_alias(index: int, file_ext: str) -> str:
    """Return a neutral sequential filename such as `document_01.pdf`."""
    clean_ext = file_ext.strip().lower()
    if clean_ext and not clean_ext.startswith("."):
        clean_ext = f".{clean_ext}"
    if not clean_ext:
        clean_ext = ".bin"
    return f"document_{index:02d}{clean_ext}"


def neutral_bundle_label(bundle_id: str) -> str:
    """Derive a neutral case-set label without exposing folder descriptors."""
    match = re.match(r"^bundle_([a-z0-9]+)(?:_|$)", bundle_id.strip().lower())
    if match:
        return f"Case Record Set {match.group(1).upper()}"
    return "Uploaded Land Record Set"


def neutral_display_label(
    bundle_id: Optional[str],
    index: int,
    doc_type: Optional[str] = None,
) -> str:
    """Return a neutral UI/prompt label that never exposes revealing filenames or folder names."""
    type_label = _DOC_TYPE_NEUTRAL_LABELS.get(doc_type or "", "Land Record Document")
    prefix = f"{neutral_bundle_label(bundle_id)} — " if bundle_id else ""
    return f"{prefix}Document {index:02d}: {type_label}"
