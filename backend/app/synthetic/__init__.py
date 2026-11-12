"""SAMAY synthetic data generators.

Every artifact produced by this package carries data_kind="synthetic".
These are used as test fixtures and as the exhibition fallback dataset.
Correctness of ground truth matters more than realism.
"""
from __future__ import annotations

__all__ = ["grid", "audio", "reference", "edits", "build_dataset"]
