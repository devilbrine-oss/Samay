"""Shared data types for multi-stream hybrid audio detection (Pillars 1–4)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class StreamEvidence:
    """Normalized output produced by each independent detection stream.

    ``score`` is in ``[0.0, 1.0]`` where higher values indicate stronger
    synthetic / anomaly evidence and lower values indicate natural / consistent
    signal properties. ``None`` when ``applicable`` is ``False``.
    """

    stream_name: str
    applicable: bool
    score: Optional[float]
    confidence: float
    weight_hint: float = 1.0
    abstention_reason: Optional[str] = None
    features: dict[str, float] = field(default_factory=dict)
    explanations: list[str] = field(default_factory=list)
