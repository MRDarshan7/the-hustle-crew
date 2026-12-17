"""Neutral document aliasing and display-label masking utilities.

Ensures Phase 2 LLM prompts and UI listings do not leak revealing terms
from source filenames or bundle directory names.
"""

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

_BUNDLE_NEUTRAL_NAMES = {
    "bundle_a_unpartitioned_estate": "Case Record Set A",
    "bundle_b_boundary_drift": "Case Record Set B",
    "bundle_c_clean_control": "Case Record Set C",
    "bundle_d_heavily_entangled_estate": "Case Record Set D",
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
    """Return a neutral case-set label without leaking diagnostic terms."""
    if bundle_id in _BUNDLE_NEUTRAL_NAMES:
        return _BUNDLE_NEUTRAL_NAMES[bundle_id]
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
