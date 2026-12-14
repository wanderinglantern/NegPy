"""The stable photo ID of a frame, derived from its edit key."""

import hashlib

from negpy.services.assets.rolls import unforked_hash

PHOTO_ID_FORMAT_TAG = "negpy-photo-id:1"


def photo_id_for_edit_key(edit_key: str) -> str:
    """A 32-hex ID for *edit_key*, or ``""`` when the key names no usable frame."""
    if not edit_key or edit_key.startswith("err_"):
        return ""
    digest = hashlib.sha256(f"{PHOTO_ID_FORMAT_TAG}:{unforked_hash(edit_key)}".encode("utf-8"))
    return digest.hexdigest()[:32]
