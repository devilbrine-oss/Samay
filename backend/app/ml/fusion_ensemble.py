"""Calibrated multi-stream evidence fusion & stacked meta-learner.

Combines independent evidence streams (ENF, high-frequency residual, SSL
speech representation, and biological/prosodic) into a calibrated confidence
score with explicit ``INCONCLUSIVE`` abstention when streams conflict or
insufficient evidence is available.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from app.detection.stream_types import StreamEvidence

HybridAssessment = Literal[
    "LOW_SYNTHETIC_RISK",
    "ELEVATED_SYNTHETIC_RISK",
    "HIGH_SYNTHETIC_RISK",
    "INCONCLUSIVE",
]

STREAM_ORDER: tuple[str, ...] = ("enf", "hf_residual", "ssl_speech", "prosodic")


@dataclass
class FusedDecision:
    assessment: HybridAssessment
    fused_score: Optional[float]
    confidence: float
    inter_stream_agreement: float
    active_streams: list[str]
    abstained_streams: list[str]
    stream_weights: dict[str, float]
    inconclusive_reasons: list[str] = field(default_factory=list)
    streams: list[StreamEvidence] = field(default_factory=list)


class HybridEvidenceFusion:
    """Reliability-weighted + optional stacked meta-learner for stream fusion."""

    def __init__(
        self,
        *,
        min_active_streams: int = 2,
        min_effective_weight: float = 0.6,
        max_disagreement_std: float = 0.32,
    ) -> None:
        self.min_active_streams = min_active_streams
        self.min_effective_weight = min_effective_weight
        self.max_disagreement_std = max_disagreement_std
        self.meta_learner = Pipeline([
            ("imputer", SimpleImputer(strategy="constant", fill_value=0.5)),
            ("clf", LogisticRegression(max_iter=1000, C=1.0)),
        ])
        self.is_fitted = False

    @staticmethod
    def _vectorize(streams: Sequence[StreamEvidence]) -> np.ndarray:
        by_name = {s.stream_name: s for s in streams}
        row: list[float] = []
        for name in STREAM_ORDER:
            s = by_name.get(name)
            if s is not None and s.applicable and s.score is not None:
                row.append(float(s.score))
                row.append(float(s.confidence))
            else:
                row.append(np.nan)
                row.append(0.0)
        return np.asarray(row, dtype=np.float64)

    def fit(self, stream_batches: Sequence[Sequence[StreamEvidence]], labels: Sequence[int]) -> "HybridEvidenceFusion":
        X = np.vstack([self._vectorize(batch) for batch in stream_batches])
        y = np.asarray(labels, dtype=int)
        self.meta_learner.fit(X, y)
        self.is_fitted = True
        return self

    def fuse(self, streams: Sequence[StreamEvidence]) -> FusedDecision:
        active = [s for s in streams if s.applicable and s.score is not None]
        abstained = [s.stream_name for s in streams if not (s.applicable and s.score is not None)]
        active_names = [s.stream_name for s in active]

        if not active:
            return FusedDecision(
                assessment="INCONCLUSIVE",
                fused_score=None,
                confidence=0.0,
                inter_stream_agreement=0.0,
                active_streams=[],
                abstained_streams=abstained,
                stream_weights={},
                inconclusive_reasons=["All detection streams abstained due to insufficient signal or coverage."],
                streams=list(streams),
            )

        raw_weights = np.asarray([max(0.0, s.confidence * s.weight_hint) for s in active], dtype=np.float64)
        total_weight = float(np.sum(raw_weights))
        scores = np.asarray([float(s.score) for s in active], dtype=np.float64)

        if total_weight <= 1e-9:
            norm_weights = np.full(len(active), 1.0 / len(active))
        else:
            norm_weights = raw_weights / total_weight

        stream_weights = {s.stream_name: float(w) for s, w in zip(active, norm_weights)}

        if self.is_fitted:
            X = self._vectorize(streams).reshape(1, -1)
            fused_score = float(np.clip(self.meta_learner.predict_proba(X)[0, 1], 0.0, 1.0))
        else:
            fused_score = float(np.clip(np.sum(norm_weights * scores), 0.0, 1.0))

        # Inter-stream agreement: 1 - normalized weighted std of active stream scores
        if len(active) > 1:
            weighted_var = float(np.sum(norm_weights * (scores - np.sum(norm_weights * scores)) ** 2))
            disagreement_std = float(np.sqrt(max(0.0, weighted_var)))
        else:
            disagreement_std = 0.0
        agreement = float(np.clip(1.0 - disagreement_std / 0.5, 0.0, 1.0))

        inconclusive_reasons: list[str] = []
        if len(active) < self.min_active_streams:
            inconclusive_reasons.append(
                f"Only {len(active)} stream(s) active (minimum {self.min_active_streams} required for fused verdict)."
            )
        if total_weight < self.min_effective_weight:
            inconclusive_reasons.append(
                f"Combined stream reliability ({total_weight:.2f}) below threshold ({self.min_effective_weight:.2f})."
            )
        if len(active) >= 2 and disagreement_std > self.max_disagreement_std:
            inconclusive_reasons.append(
                f"Active streams conflict strongly (score std={disagreement_std:.2f} > {self.max_disagreement_std:.2f})."
            )

        confidence = float(np.clip((total_weight / max(len(streams), 1)) * (0.5 + 0.5 * agreement), 0.0, 0.99))

        if inconclusive_reasons:
            assessment: HybridAssessment = "INCONCLUSIVE"
        elif fused_score >= 0.70:
            assessment = "HIGH_SYNTHETIC_RISK"
        elif fused_score >= 0.45:
            assessment = "ELEVATED_SYNTHETIC_RISK"
        else:
            assessment = "LOW_SYNTHETIC_RISK"

        return FusedDecision(
            assessment=assessment,
            fused_score=fused_score,
            confidence=confidence,
            inter_stream_agreement=agreement,
            active_streams=active_names,
            abstained_streams=abstained,
            stream_weights=stream_weights,
            inconclusive_reasons=inconclusive_reasons,
            streams=list(streams),
        )
