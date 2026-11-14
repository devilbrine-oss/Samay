"""SAMAY identifier helpers (CONTRACT v1.1). Pure python, no third-party imports.

Formats (all safe for file names and for the ResultStore id regex ^[A-Za-z0-9_-]{1,64}$):
  evidence : EV-YYYYMMDD-HHMMSS[-xxxx]      (xxxx = 4 hex chars; legacy ids without the suffix remain valid)
  analysis : AN-YYYYMMDD-HHMMSS[-xxxx]      (legacy JobManager ids  AN-xxxxxxxx  remain valid)
  session  : REF-YYYYMMDD-HHMMSS[-xxxx]     (any id matching SAFE_ID_RE is accepted when READING sessions,
                                             e.g. the synthetic id REF-20261110-001)
Timestamps are UTC.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from typing import Optional

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
EVIDENCE_ID_RE = re.compile(r"^EV-\d{8}-\d{6}(-[0-9a-f]{4})?$")
ANALYSIS_ID_RE = re.compile(r"^AN-(\d{8}-\d{6}(-[0-9a-f]{4})?|[0-9a-f]{8})$")
SESSION_ID_RE = SAFE_ID_RE


def _stamp(now: Optional[datetime]) -> str:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware (UTC)")
    return now.astimezone(timezone.utc).strftime("%Y%m%d-%H%M%S")


def new_evidence_id(now: Optional[datetime] = None) -> str:
    return f"EV-{_stamp(now)}-{secrets.token_hex(2)}"


def new_analysis_id(now: Optional[datetime] = None) -> str:
    return f"AN-{_stamp(now)}-{secrets.token_hex(2)}"


def new_session_id(now: Optional[datetime] = None) -> str:
    return f"REF-{_stamp(now)}-{secrets.token_hex(2)}"


def is_valid_evidence_id(value: str) -> bool:
    return bool(EVIDENCE_ID_RE.match(value))


def is_valid_analysis_id(value: str) -> bool:
    return bool(ANALYSIS_ID_RE.match(value))


def is_valid_session_id(value: str) -> bool:
    return bool(SESSION_ID_RE.match(value))
