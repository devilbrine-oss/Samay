"""Path-parameter validation shared by the platform routes (batch E5-Q).

Every ``{id}`` is checked against the storage layer's own safe pattern *before* it
reaches a store or a filesystem helper, so a hostile id is a 400 — never a 500 and
never a path outside the data root.
"""
from __future__ import annotations

from app.api.errors import ApiError
from app.core.ids import SAFE_ID_RE


def safe_id(value: str, kind: str = "id") -> str:
    if not isinstance(value, str) or not SAFE_ID_RE.fullmatch(value):
        raise ApiError(400, "INVALID_REQUEST", f"invalid {kind}")
    return value
