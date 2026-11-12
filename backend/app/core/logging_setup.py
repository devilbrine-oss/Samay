"""SAMAY logging configuration (B0).

One-line records with UTC timestamps on stderr, e.g.::

    2026-11-10T10:00:00Z INFO app.dsp.extraction fused 3 harmonics

Offline only: no file rotation, no network handlers. Engine modules use
``logging.getLogger(__name__)`` and never ``print``.
"""
from __future__ import annotations

import logging
import time

LOG_FORMAT: str = "%(asctime)sZ %(levelname)s %(name)s %(message)s"
LOG_DATEFMT: str = "%Y-%m-%dT%H:%M:%S"
HANDLER_NAME: str = "samay.stderr"


def setup_logging(level: str = "INFO") -> None:
    """Install (or replace) the SAMAY stderr handler on the root logger.

    Idempotent: calling it twice leaves exactly one SAMAY handler. Handlers owned
    by other libraries (e.g. pytest's capture handlers) are left untouched.
    Timestamps are UTC (``time.gmtime``), never local time.

    Args:
        level: case-insensitive stdlib level name, e.g. "DEBUG", "info", "WARNING".

    Raises:
        ValueError: if ``level`` is not a known logging level name.
    """
    resolved = logging.getLevelName(str(level).strip().upper())
    if not isinstance(resolved, int):
        raise ValueError(
            f"Unknown logging level: {level!r} (use DEBUG/INFO/WARNING/ERROR/CRITICAL)"
        )

    root = logging.getLogger()
    for existing in list(root.handlers):
        if existing.get_name() == HANDLER_NAME:
            root.removeHandler(existing)
            existing.close()

    handler = logging.StreamHandler()
    handler.set_name(HANDLER_NAME)
    formatter = logging.Formatter(fmt=LOG_FORMAT, datefmt=LOG_DATEFMT)
    formatter.converter = time.gmtime  # UTC, not local time
    handler.setFormatter(formatter)

    root.addHandler(handler)
    root.setLevel(resolved)
