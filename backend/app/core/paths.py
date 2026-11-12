"""SAMAY filesystem layout (B0).

All paths are resolved from this file's location, never from the current working
directory, so tests and services behave identically regardless of where they are
launched from.

Layout (CONTEXT §4)::

    <REPO_ROOT>/backend/app/core/paths.py
    <DATA_ROOT>/datasets/{reference,original,manipulated,synthetic,results}
    <DATA_ROOT>/models

``DATA_ROOT`` defaults to ``REPO_ROOT`` and can be overridden with the environment
variable ``SAMAY_DATA_ROOT`` (absolute or relative path; ``~`` is expanded).
The module-level constants are evaluated at import time; ``data_root()`` re-reads
the environment on every call. ``ensure_dirs()`` uses the module-level constants,
so tests may monkeypatch them (see ``tests/conftest.py::tmp_data_root``).

This module performs no I/O at import time; directories are created only by an
explicit call to ``ensure_dirs()``.
"""
from __future__ import annotations

import os
from pathlib import Path

# paths.py -> parents[0]=core, [1]=app, [2]=backend, [3]=repo root
REPO_ROOT: Path = Path(__file__).resolve().parents[3]

ENV_DATA_ROOT: str = "SAMAY_DATA_ROOT"


def data_root() -> Path:
    """Return the data root, honouring ``SAMAY_DATA_ROOT`` (empty/unset => REPO_ROOT).

    Returns:
        Absolute, symlink-resolved directory that contains ``datasets/`` and ``models/``.
    """
    raw = os.environ.get(ENV_DATA_ROOT, "").strip()
    if not raw:
        return REPO_ROOT
    return Path(raw).expanduser().resolve()


DATA_ROOT: Path = data_root()
DATASETS_DIR: Path = DATA_ROOT / "datasets"
RESULTS_DIR: Path = DATASETS_DIR / "results"
REFERENCE_DIR: Path = DATASETS_DIR / "reference"
SYNTHETIC_DIR: Path = DATASETS_DIR / "synthetic"
ORIGINAL_DIR: Path = DATASETS_DIR / "original"
MANIPULATED_DIR: Path = DATASETS_DIR / "manipulated"
MODELS_DIR: Path = DATA_ROOT / "models"


def ensure_dirs() -> None:
    """Create the data directories if missing (idempotent, never deletes anything).

    Uses the module-level constants so an overridden ``SAMAY_DATA_ROOT`` (or a
    monkeypatched constant) is respected. Safe to call repeatedly.
    """
    for directory in (
        DATASETS_DIR,
        REFERENCE_DIR,
        ORIGINAL_DIR,
        MANIPULATED_DIR,
        SYNTHETIC_DIR,
        RESULTS_DIR,
        MODELS_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)
