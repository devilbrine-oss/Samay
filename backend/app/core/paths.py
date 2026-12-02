"""SAMAY filesystem layout (single source of truth for paths).

All paths are resolved from this file's location, never from the current working
directory, so tests and services behave identically regardless of where they are
launched from.

Default tree (``SAMAY_DATA_ROOT`` unset)::

    <REPO_ROOT>/data/reference/
    <REPO_ROOT>/data/synthetic/
    <REPO_ROOT>/data/results/
    <REPO_ROOT>/data/uploads/
    <REPO_ROOT>/models/

``SAMAY_DATA_ROOT`` (absolute or relative path; ``~`` is expanded) overrides the
data root. It is read on *every call* by :func:`get_data_root`, so tests may
monkeypatch the environment without worrying about import-time caching.

Engineer 01 owns ``evidence/`` and ``reports/``; this module only names them in
:func:`known_subdirs` for documentation/discovery and never writes to them.
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

# paths.py -> parents[0]=core, [1]=app, [2]=backend, [3]=repo root
REPO_ROOT: Path = Path(__file__).resolve().parents[3]

ENV_DATA_ROOT: str = "SAMAY_DATA_ROOT"
DEFAULT_DATA_DIRNAME: str = "data"

_ENGINEER01_SUBDIRS = ("evidence", "reports")


def get_data_root() -> Path:
    """Return the data root, honouring ``SAMAY_DATA_ROOT`` at call time.

    Empty/unset => ``<REPO_ROOT>/data``. Relative values are resolved against the
    current working directory (consistent with the CLI's ``--out`` convention).

    Returns:
        Absolute, symlink-resolved directory that contains the data subdirectories.
    """
    raw = os.environ.get(ENV_DATA_ROOT, "").strip()
    if not raw:
        return (REPO_ROOT / DEFAULT_DATA_DIRNAME).resolve()
    return Path(raw).expanduser().resolve()


def reset_data_root_cache() -> None:
    """No-op kept for backward compatibility (paths resolve at call time)."""
    return None


def _subdir(name: str) -> Path:
    return get_data_root() / name


def reference_dir() -> Path:
    """``<data root>/reference`` — raw reference sessions and CSV traces."""
    return _subdir("reference")


def synthetic_dir() -> Path:
    """``<data root>/synthetic`` — generated scenarios (all labelled synthetic)."""
    return _subdir("synthetic")


def results_dir() -> Path:
    """``<data root>/results`` — persisted analysis artifacts."""
    return _subdir("results")


def uploads_dir() -> Path:
    """``<data root>/uploads`` — standalone-mode audio uploads."""
    return _subdir("uploads")


def models_dir() -> Path:
    """``<models root>`` — joblib model artifacts (defaults to ``<data root>/models``)."""
    return _subdir("models")


def known_subdirs() -> tuple[str, ...]:
    """Names of every data subdirectory, including Engineer 01's (read-only here)."""
    return ("reference", "synthetic", "results", "uploads", *_ENGINEER01_SUBDIRS)


def iter_subdirs() -> Iterator[Path]:
    """Yield the data subdirectories this module owns, in creation order."""
    for name in ("reference", "synthetic", "results", "uploads"):
        yield _subdir(name)


def ensure_dirs() -> None:
    """Create the data directories if missing (idempotent, never deletes anything).

    Resolves the environment on every call so a redirected ``SAMAY_DATA_ROOT`` or a
    monkeypatched environment is always respected. Safe to call repeatedly.
    """
    for directory in (*iter_subdirs(), models_dir()):
        directory.mkdir(parents=True, exist_ok=True)


# Backwards-compatible alias: older batches call ``paths.data_root()``.
data_root = get_data_root
