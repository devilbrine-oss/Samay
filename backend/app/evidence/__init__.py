"""Evidence intake: immutable original, SHA-256, working copy, manifest, audit (batch E2).

``EvidenceService`` is imported lazily: the pure filesystem path
(``intake_audio``, ``storage``, ``validation``) must be usable without a
database, and importing this package must not open one.
"""
from __future__ import annotations

from typing import Any

from app.evidence.intake import intake_audio
from app.evidence.validation import (
    ALLOWED_EXTENSIONS, MAX_UPLOAD_BYTES, EvidenceError, probe_audio, sanitize_filename,
    validate_extension,
)

__all__ = [
    "ALLOWED_EXTENSIONS", "MAX_UPLOAD_BYTES", "EvidenceError", "EvidenceService",
    "intake_audio", "probe_audio", "sanitize_filename", "validate_extension",
]


def __getattr__(name: str) -> Any:
    if name == "EvidenceService":
        from app.evidence.service import EvidenceService

        return EvidenceService
    raise AttributeError(name)
