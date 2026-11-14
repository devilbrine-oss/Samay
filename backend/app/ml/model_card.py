"""Model cards for SAMAY ML (B8): honest, denominator-first reporting.

Every proportion is reported with its denominator and a Wilson 95% interval.
A model trained only on synthetic data carries an explicit banner: it is a
pipeline demonstration, not real-world performance.
"""
from __future__ import annotations

import math
from typing import Any, Optional, Sequence

import numpy as np

SYNTHETIC_BANNER = (
    "**Trained on synthetic data only: pipeline demonstration, not real-world performance.**"
)
UNKNOWN_PROVENANCE_BANNER = (
    "**Training data provenance was not declared. Do not quote these numbers as measured performance.**"
)
INTENDED_USE = (
    "Advisory triage inside SAMAY: rank recordings for expert review (Model A) and "
    "label candidate ENF discontinuities for expert review (Model B). Outputs are "
    "probabilities and an advisory label only."
)
NOT_INTENDED_USE = (
    "NOT an AI-speech / deepfake-audio detector. NEVER infers authenticity, intent or "
    "'genuine vs fake'. Never overrides the deterministic quality_class, never "
    "produces a verdict, and must not be quoted as a forensic conclusion. Not valid "
    "outside the training distribution (50 Hz grid, the recorded devices/rooms)."
)
KNOWN_FAILURE_MODES = [
    "Distribution shift: other grids (60 Hz), other devices, other rooms.",
    "Low SNR / short clips: probabilities become uninformative; abstain.",
    "Codec loss (MP3/AAC) and resampling change the features.",
    "Period-multiple cuts are phase-preserving and are expected to be missed.",
    "Class imbalance and small groups: wide Wilson intervals (see denominators).",
    "Calibration drifts when the deployment prior differs from the corpus prior.",
    "Synthetic corpora do not contain real interferers or real clock error.",
]
SPLIT_POLICY = (
    "Whole groups (session_id) go to exactly one of train/val/test; windows of a "
    "recording are never split. Optional holdout_devices forces whole devices into "
    "test. Model selection uses training-group CV only; the threshold and the "
    "calibrator use validation groups; test groups are scored exactly once."
)


def wilson_interval(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion (0.0, 1.0) when n == 0."""
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1.0 + z * z / n
    centre = p + z * z / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (centre - half) / denom), min(1.0, (centre + half) / denom))


def proportion(k: int, n: int) -> dict:
    """A proportion with its denominator and Wilson CI (never a bare rate)."""
    lo, hi = wilson_interval(int(k), int(n))
    return {"k": int(k), "n": int(n), "rate": float(k / n) if n else 0.0,
            "wilson_lo": float(lo), "wilson_hi": float(hi),
            "small_sample": bool(n < 30)}


def small_sample_metrics(metrics: Any, prefix: str = "") -> list[str]:
    """Names of every metric whose denominator is < 30 (recursively)."""
    found: list[str] = []
    if isinstance(metrics, dict):
        if "n" in metrics and isinstance(metrics["n"], (int, float)) and metrics["n"] < 30:
            found.append(prefix or "metric")
        for key, value in metrics.items():
            found.extend(small_sample_metrics(value, f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(metrics, (list, tuple)):
        for index, value in enumerate(metrics):
            found.extend(small_sample_metrics(value, f"{prefix}[{index}]"))
    return found


def build_model_card(model: Any, *, model_name: str = "", extra: Optional[dict] = None) -> dict:
    """Assemble the card dict from a TrainedModel (no I/O)."""
    trained_on = dict(getattr(model, "trained_on", {}) or {})
    kinds = [str(k) for k in trained_on.get("data_kinds", ["unknown"])]
    synthetic_only = kinds == ["synthetic"]
    metrics = dict(getattr(model, "metrics", {}) or {})
    card = {
        "model_name": model_name or getattr(model, "kind", "model"),
        "kind": getattr(model, "kind", "unknown"),
        "model_version": getattr(model, "model_version", ""),
        "advisory_only": True,
        "intended_use": INTENDED_USE,
        "not_intended_use": NOT_INTENDED_USE,
        "training_data": {
            "data_kinds": kinds,
            "synthetic_only": synthetic_only,
            "n_train_samples": trained_on.get("n_train_samples"),
            "n_val_samples": trained_on.get("n_val_samples"),
            "n_test_samples": trained_on.get("n_test_samples"),
            "n_train_groups": trained_on.get("n_train_groups"),
            "n_val_groups": trained_on.get("n_val_groups"),
            "n_test_groups": trained_on.get("n_test_groups"),
            "group_key": trained_on.get("group_key", "session_id"),
            "class_counts": trained_on.get("class_counts", {}),
        },
        "split_policy": SPLIT_POLICY,
        "truth_label_rule": trained_on.get("truth_label_rule"),
        "feature_names": list(getattr(model, "feature_names", [])),
        "classes": list(getattr(model, "classes", [])),
        "threshold_usable": getattr(model, "threshold_usable", None),
        "confidence_threshold": getattr(model, "confidence_threshold", None),
        "metrics": metrics,
        "calibration": metrics.get("calibration", {}),
        "baseline_comparison": metrics.get("baseline_comparison", {}),
        "known_failure_modes": list(KNOWN_FAILURE_MODES),
        "versions": {
            "algorithm_version": trained_on.get("algorithm_version"),
            "sklearn_version": trained_on.get("sklearn_version"),
            "numpy_version": trained_on.get("numpy_version"),
        },
        "seed": trained_on.get("seed"),
        "warnings": [],
        "small_sample_metrics": small_sample_metrics(metrics),
    }
    if synthetic_only:
        card["warnings"].append(SYNTHETIC_BANNER)
    if "unknown" in kinds:
        card["warnings"].append(UNKNOWN_PROVENANCE_BANNER)
    if extra:
        card.update(extra)
    return card


def _format_block(block: Any, indent: int = 0) -> list[str]:
    pad = "  " * indent
    lines: list[str] = []
    if isinstance(block, dict):
        if {"k", "n", "rate"} <= set(block):
            lines.append(f"{pad}{block['k']}/{block['n']} = {block['rate']:.3f} "
                         f"(Wilson 95% CI {block.get('wilson_lo', 0):.3f}–{block.get('wilson_hi', 0):.3f})"
                         + ("  **n<30**" if block.get("small_sample") else ""))
            return lines
        for key, value in block.items():
            if isinstance(value, (dict, list)):
                lines.append(f"{pad}- **{key}**:")
                lines.extend(_format_block(value, indent + 1))
            else:
                lines.append(f"{pad}- {key}: {value}")
    elif isinstance(block, (list, tuple)):
        for item in block:
            if isinstance(item, (dict, list)):
                lines.extend(_format_block(item, indent))
            else:
                lines.append(f"{pad}- {item}")
    else:
        lines.append(f"{pad}{block}")
    return lines


def render_markdown(card: dict) -> str:
    """Render a model card as markdown (deterministic, no wall-clock)."""
    lines: list[str] = [f"# Model card — {card.get('model_name', '')}", ""]
    for warning in card.get("warnings", []):
        lines += [warning, ""]
    lines += ["## Intended use", card.get("intended_use", ""), "",
              "## Not intended use", card.get("not_intended_use", ""), "",
              "## Training data", *_format_block(card.get("training_data", {})), "",
              "## Split policy", card.get("split_policy", ""), "",
              "## Truth-label rule", *_format_block(card.get("truth_label_rule") or "not declared"), "",
              "## Metrics (with denominators and Wilson CIs)",
              *_format_block(card.get("metrics", {})), "",
              "## Calibration", *_format_block(card.get("calibration", {})), "",
              "## Baseline comparison", *_format_block(card.get("baseline_comparison", {})), "",
              "## Known failure modes", *_format_block(card.get("known_failure_modes", [])), "",
              "## Versions and seed", *_format_block(card.get("versions", {})),
              f"- seed: {card.get('seed')}", ""]
    small = card.get("small_sample_metrics", [])
    lines += ["## Metrics computed on fewer than 30 samples"]
    lines += [f"- {name}" for name in small] if small else ["- none"]
    lines += [""]
    return "\n".join(lines)
