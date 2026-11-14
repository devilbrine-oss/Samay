"""Synthetic ML demonstration (B8). EVERY artifact is labelled data_kind=synthetic.

Builds a corpus with the B5-Q generator hooks (B1 when importable, otherwise the
labelled fallback), extracts features from B3/B5 artifacts, trains Model A and
Model B under the grouped protocol, saves models + cards, and writes
``ml_demo_report.md`` with denominators, confusion matrices, calibration and the
deterministic-baseline comparison.

Quality labels come from the GENERATOR TRUTH only (per-harmonic ENF-to-noise dB,
ENF presence, clip level, generated duration) through ``TRUTH_LABEL_RULE`` — never
from a measured feature, so a model cannot recover its own label from its inputs.

CLI:
    python -m app.experiments.ml_synthetic_demo --out-dir datasets/results/ml_demo --quick
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

from app.detection.evaluation import match_events
from app.ml import registry
from app.ml.dataset import SampleRecord, assert_no_leakage, group_split
from app.ml.edit_model import MIN_GROUPS_PER_CLASS, evaluate_event_level, train_edit_model
from app.ml.features import (
    FEATURE_NAMES_EDIT,
    FEATURE_NAMES_QUALITY,
    RecordingArtifacts,
    event_edit_features,
    recording_quality_features,
    to_matrix,
)
from app.ml.model_card import proportion, render_markdown, small_sample_metrics
from app.ml.quality_model import deterministic_quality_baseline, train_quality_model

logger = logging.getLogger(__name__)

DATA_KIND = "synthetic"
DEVICES = ("sim-dev-a", "sim-dev-b", "sim-dev-c")
CLIP_KINDS = ("unedited", "cut", "splice", "speed")
EDIT_LABEL = {"cut": "cut", "splice": "insert_or_splice", "speed": "speed_change"}
# The four clip kinds must SPAN the three quality classes (SNR<3 unusable, 3..8 weak,
# >=8 usable), otherwise every label is "unusable" and a quality model cannot train.
SNR_BY_CLIP = {"unedited": 12.0, "cut": 5.0, "splice": -6.0, "speed": -14.0}
EVENT_TOLERANCE_S = 1.0

# The ONE place the demo's labels are defined. Every input is generation truth: it
# is fixed when the scenario is rendered and is never measured from the audio, so it
# is independent of every feature the model sees (no label leakage).
TRUTH_LABEL_RULE = {
    "source": (
        "synthetic generation truth only: per-harmonic ENF-to-noise dB, ENF present, "
        "clipped fraction and generated duration; no measured feature, no match outcome"
    ),
    "t_weak_truth_db": 3.0,
    "t_usable_truth_db": 8.0,
    "min_usable_duration_s": 60.0,
    "max_usable_clipped_fraction": 0.01,
    "unusable": "ENF absent, or max(ENF-to-noise dB) < t_weak_truth_db",
    "weak": "t_weak_truth_db <= max(ENF-to-noise dB) < t_usable_truth_db, "
            "or usable-range but duration < min_usable_duration_s "
            "or clipped fraction > max_usable_clipped_fraction",
    "usable": "max(ENF-to-noise dB) >= t_usable_truth_db and duration >= min_usable_duration_s "
              "and clipped fraction <= max_usable_clipped_fraction",
}
QUICK = {"n_sessions": 12, "duration_s": 90.0, "reference_duration_s": 900.0}
FULL = {"n_sessions": 24, "duration_s": 180.0, "reference_duration_s": 3600.0}


def truth_quality_label(*, enf_to_noise_db: float | Sequence[float] | None,
                        duration_s: float, enf_present: bool = True,
                        clipped_fraction: float = 0.0) -> str:
    """Map GENERATION TRUTH to usable/weak/unusable (see ``TRUTH_LABEL_RULE``).

    Every argument is known before the audio exists, so the label is independent of
    any measured feature and cannot be re-derived from the model's inputs.
    """
    rule = TRUTH_LABEL_RULE
    if not enf_present or enf_to_noise_db is None:
        return "unusable"
    values = [float(v) for v in np.atleast_1d(enf_to_noise_db)] if not isinstance(
        enf_to_noise_db, (int, float)) else [float(enf_to_noise_db)]
    finite = [v for v in values if np.isfinite(v)]
    if not finite or max(finite) < rule["t_weak_truth_db"]:
        return "unusable"
    if max(finite) < rule["t_usable_truth_db"]:
        return "weak"
    if duration_s < rule["min_usable_duration_s"]:
        return "weak"
    if clipped_fraction > rule["max_usable_clipped_fraction"]:
        return "weak"
    return "usable"


def _artifacts_from(scenario: Any, engine: Any, extraction_cfg: Any, edit_cfg: Any) -> RecordingArtifacts:
    extracted = engine.extract(scenario.audio, extraction_cfg)
    fused = getattr(extracted, "fused", None)
    edits = engine.detect(fused, edit_cfg) if fused is not None else None
    return RecordingArtifacts(
        harmonic_traces=getattr(extracted, "harmonic_traces", None),
        fused=fused, quality=getattr(extracted, "quality", None), edits=edits,
        duration_s=float(scenario.audio.duration_s), sample_id=scenario.scenario_id,
    )


def _events(edits: Any) -> list:
    if edits is None:
        return []
    return list(getattr(edits, "events", []) or [])


def _event_interval(event: Any) -> tuple[float, float]:
    start = getattr(event, "time_start_s", getattr(event, "t_start_s", None))
    end = getattr(event, "time_end_s", getattr(event, "t_end_s", start))
    return float(start), float(end)


def run_ml_demo(*, out_dir: str | Path, quick: bool = False, seed: int = 42,
                hooks: Optional[Any] = None, n_sessions: Optional[int] = None,
                duration_s: Optional[float] = None,
                reference_duration_s: Optional[float] = None,
                cv_splits: int = 3, include_hist: bool = False) -> dict:
    """Run the whole synthetic ML demonstration and write its artifacts.

    Args:
        out_dir: destination directory (created if missing).
        quick: 12 sessions / 90 s clips (Model B will honestly refuse: < 20 groups
            per class); the full run uses 24 sessions so Model B can train.
        seed: master seed; every scenario seed is derived deterministically.
        hooks: injectable EngineHooks (defaults to the real engine via B5-Q).
        n_sessions/duration_s/reference_duration_s: explicit overrides.
        cv_splits/include_hist: keep the demo cheap by default.

    Returns:
        The summary dict also written to ml_demo_summary.json.
    """
    from app.experiments._common import default_hooks, derive_seed
    from app.physics.config import EditConfig, ExtractionConfig

    preset = QUICK if quick else FULL
    sessions = int(n_sessions if n_sessions is not None else preset["n_sessions"])
    clip_s = float(duration_s if duration_s is not None else preset["duration_s"])
    ref_s = float(reference_duration_s if reference_duration_s is not None else preset["reference_duration_s"])
    if sessions < 3:
        raise ValueError("need at least 3 sessions for a grouped split")
    engine = hooks if hooks is not None else default_hooks()
    extraction_cfg, edit_cfg = ExtractionConfig(), EditConfig()
    root = Path(out_dir)
    (root / "corpus").mkdir(parents=True, exist_ok=True)

    reference = engine.make_reference(ref_s, seed, 1.0)
    records: list[SampleRecord] = []
    quality_rows: list[dict] = []
    edit_rows: list[dict] = []
    edit_labels: list[str] = []
    edit_groups: list[str] = []
    event_context: list[dict] = []

    for session_index in range(sessions):
        session_id = f"sim-session-{session_index:03d}"
        device = DEVICES[session_index % len(DEVICES)]
        day = f"2026-11-{(session_index % 28) + 1:02d}"
        for clip_index, kind in enumerate(CLIP_KINDS):
            scenario_seed = derive_seed(seed, session_id, kind, clip_index)
            sample_id = f"{session_id}-{kind}"
            scenario = engine.make_scenario(reference, kind=kind, duration_s=clip_s,
                                            enf_to_noise_db=SNR_BY_CLIP[kind], seed=scenario_seed,
                                            scenario_id=sample_id)
            artifacts = _artifacts_from(scenario, engine, extraction_cfg, edit_cfg)
            features = recording_quality_features(artifacts)
            label = truth_quality_label(
                enf_to_noise_db=SNR_BY_CLIP[kind],
                duration_s=float(scenario.audio.duration_s),
                clipped_fraction=float(getattr(scenario.audio, "clipped_fraction", 0.0) or 0.0),
            )
            truth = [{"type": e.type, "t_start_s": e.t_start_s, "t_end_s": e.t_end_s}
                     for e in scenario.edits]
            records.append(SampleRecord(
                sample_id=sample_id, session_id=session_id, device_id=device, collection_day=day,
                environment="simulated", data_kind=DATA_KIND,
                audio_path=scenario.audio.source_path, label_quality=label, edit_truth=truth,
                codec="SYNTHETIC", known_transformations=list(scenario.audio.transformations)))
            quality_rows.append(features)

            candidates = _events(artifacts.edits)
            predicted = [_event_interval(e) for e in candidates]
            scored = match_events(predicted, [
                __import__("app.detection.evaluation", fromlist=["TruthEvent"]).TruthEvent(
                    e.t_start_s, e.t_end_s, e.type) for e in scenario.edits], EVENT_TOLERANCE_S)
            matched_truth = {ti: pi for pi, ti in scored["matches"]}
            for pi, event in enumerate(candidates):
                row = event_edit_features(artifacts, event, edit_config=edit_cfg)
                label_index = next((ti for ti, mapped in matched_truth.items() if mapped == pi), None)
                edit_labels.append("unmodified" if label_index is None
                                   else EDIT_LABEL.get(scenario.edits[label_index].type, "unmodified"))
                edit_rows.append(row)
                edit_groups.append(session_id)
            event_context.append({"recording_id": sample_id, "pred": predicted, "truth": truth,
                                  "duration_s": float(scenario.audio.duration_s),
                                  "edit_free": not truth})
        logger.info("corpus: session %d/%d", session_index + 1, sessions)

    split = group_split(records, group_key="session_id", seed=seed, holdout_devices=[DEVICES[-1]])
    assert_no_leakage(split, forbid=("session_id",))
    (root / "corpus" / "manifest.jsonl").write_text(
        "\n".join(json.dumps(r.to_dict(), sort_keys=True) for r in records) + "\n", encoding="utf-8")

    report: dict[str, Any] = {
        "data_kind": DATA_KIND, "experiment": "ml_synthetic_demo", "seed": int(seed),
        "generator": engine.generator_id, "event_tolerance_s": EVENT_TOLERANCE_S,
        "n_records": len(records), "n_sessions": sessions, "devices": list(DEVICES),
        "split_sizes": {k: len(v) for k, v in split.items()},
        "label_policy": TRUTH_LABEL_RULE["source"],
        "truth_label_rule": TRUTH_LABEL_RULE,
        "models": {}, "event_level": evaluate_event_level(event_context, tolerance_s=EVENT_TOLERANCE_S),
    }

    groups = [r.session_id for r in records]
    labels = [r.label_quality for r in records]
    try:
        quality_model = train_quality_model(
            to_matrix(quality_rows, FEATURE_NAMES_QUALITY), labels, groups, seed=seed,
            data_kinds=(DATA_KIND,), cv_splits=cv_splits, include_hist=include_hist)
        quality_model.trained_on = {**(quality_model.trained_on or {}),
                                    "truth_label_rule": TRUTH_LABEL_RULE}
        path = registry.save_model(quality_model, "ml_demo_quality")
        report["models"]["quality"] = {
            "trained": True, "path": str(path), "metrics": quality_model.metrics,
            "trained_on": quality_model.trained_on,
            "baseline_predictions": deterministic_quality_baseline(quality_rows),
        }
    except ValueError as exc:
        logger.warning("quality model not trained: %s", exc)
        report["models"]["quality"] = {"trained": False, "reason": str(exc)}

    try:
        edit_model = train_edit_model(
            to_matrix(edit_rows, FEATURE_NAMES_EDIT), edit_labels, edit_groups, seed=seed,
            data_kinds=(DATA_KIND,), cv_splits=cv_splits, include_hist=include_hist,
            tolerance_s=EVENT_TOLERANCE_S)
        path = registry.save_model(edit_model, "ml_demo_edit")
        report["models"]["edit"] = {"trained": True, "path": str(path),
                                    "metrics": edit_model.metrics, "trained_on": edit_model.trained_on}
    except ValueError as exc:
        logger.warning("edit model not trained: %s", exc)
        report["models"]["edit"] = {"trained": False, "reason": str(exc),
                                    "min_groups_per_class": MIN_GROUPS_PER_CLASS}

    report["small_sample_metrics"] = small_sample_metrics(report["models"])
    (root / "ml_demo_summary.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False, default=float) + "\n", encoding="utf-8")
    (root / "ml_demo_report.md").write_text(_render_report(report), encoding="utf-8")
    logger.info("ml demo: wrote artifacts to %s", root)
    return report


def _render_report(report: dict) -> str:
    lines = [
        "# SAMAY ML synthetic demo",
        "",
        "**All data here is SYNTHETIC (`data_kind=\"synthetic\"`). Pipeline demonstration, "
        "not real-world performance. Advisory models only — they never set quality_class "
        "and never infer authenticity.**",
        "",
        f"- sessions: {report['n_sessions']}, recordings: {report['n_records']}, "
        f"devices: {', '.join(report['devices'])}",
        f"- split sizes (whole sessions): {report['split_sizes']}",
        f"- event tolerance: {report['event_tolerance_s']} s",
        f"- label policy: {report['label_policy']}",
        "",
        "## Truth-label rule",
        f"- unusable: {TRUTH_LABEL_RULE['unusable']}",
        f"- weak: {TRUTH_LABEL_RULE['weak']}",
        f"- usable: {TRUTH_LABEL_RULE['usable']}",
        "",
        "## Models",
    ]
    for kind, block in report["models"].items():
        lines += [f"### Model {kind}"]
        if not block.get("trained"):
            lines += [f"**Not trained.** {block.get('reason', '')}", ""]
            continue
        card = {"metrics": block["metrics"], "training_data": block["trained_on"],
                "model_name": f"ml_demo_{kind}", "warnings": [],
                "small_sample_metrics": small_sample_metrics(block["metrics"])}
        lines += [render_markdown(card), ""]
    event = report["event_level"]
    lines += ["## Event-level metrics (declared tolerance)",
              f"- tolerance: {event['tolerance_s']} s",
              f"- scores: {event['scores']}",
              f"- false alarms on edit-free data: {event['false_alarms_edit_free']}", "",
              "## Metrics computed on fewer than 30 samples"]
    lines += [f"- {name}" for name in report["small_sample_metrics"]] or ["- none"]
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="SAMAY synthetic ML demo (SYNTHETIC data).")
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--n-sessions", type=int, default=None)
    parser.add_argument("--duration-s", type=float, default=None)
    parser.add_argument("--reference-duration-s", type=float, default=None)
    parser.add_argument("--cv-splits", type=int, default=3)
    parser.add_argument("--include-hist", action="store_true")
    parser.add_argument("--log-level", default="INFO")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    from app.core.logging_setup import setup_logging
    setup_logging(args.log_level)
    run_ml_demo(out_dir=args.out_dir, quick=args.quick, seed=args.seed,
                n_sessions=args.n_sessions, duration_s=args.duration_s,
                reference_duration_s=args.reference_duration_s,
                cv_splits=args.cv_splits, include_hist=args.include_hist)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
