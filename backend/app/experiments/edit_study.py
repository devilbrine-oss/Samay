"""Edit-detection study (B5-Q): precision / recall / F1 and false alarms.

Builds SYNTHETIC unedited / cut / splice / speed scenarios, runs the REAL
extraction and edit detector, scores events with :func:`match_events` at an
explicit tolerance, and reports the misses honestly (period-multiple cuts are
expected to be hard). Every artifact is labelled ``data_kind="synthetic"``.

CLI:
    python -m app.experiments.edit_study --out-dir datasets/results/edits --quick
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

from app.detection.evaluation import event_scores, false_alarms_per_minute, match_events
from app.experiments._common import (
    EDIT_STUDY_TITLE,
    SYNTHETIC_BANNER,
    EngineHooks,
    config_fingerprint,
    default_hooks,
    derive_seed,
    predicted_intervals,
    synthetic_record,
    write_csv,
    write_json,
)
from app.physics.config import EditConfig, ExtractionConfig

logger = logging.getLogger(__name__)

SCENARIO_KINDS: tuple[str, ...] = ("unedited", "cut", "splice", "speed")
QUICK_OVERRIDES: dict[str, Any] = {"n_per_kind": 2, "duration_s": 120.0,
                                   "reference_duration_s": 600.0}


def _accumulate(rows: Sequence[dict]) -> dict:
    return event_scores(sum(r["tp"] for r in rows), sum(r["fp"] for r in rows),
                        sum(r["fn"] for r in rows))


def _plot(per_type: dict[str, dict], far_per_min: float, path: Path) -> Path:
    import matplotlib
    matplotlib.use("Agg", force=True)  # headless, offline
    import matplotlib.pyplot as plt

    kinds = [k for k in SCENARIO_KINDS if k in per_type]
    metrics = ("precision", "recall", "f1")
    width = 0.25
    x = np.arange(len(kinds), dtype=np.float64)
    fig, ax = plt.subplots(figsize=(8.0, 5.0))
    for offset, metric in zip((-width, 0.0, width), metrics):
        values = [per_type[k][metric] for k in kinds]
        ax.bar(x + offset, values, width, label=metric)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{k}\n(n={per_type[k]['n_truth']} truth)" for k in kinds])
    ax.set_ylim(0.0, 1.05)
    ax.set_ylabel("Event score (0..1)")
    ax.grid(alpha=0.3, axis="y")
    ax.legend(loc="lower right")
    ax.set_title(f"False alarms on unedited data: {far_per_min:.3f} / minute", fontsize=9)
    fig.suptitle(EDIT_STUDY_TITLE, fontsize=11)
    fig.text(0.5, 0.01, SYNTHETIC_BANNER, ha="center", fontsize=7, wrap=True)
    fig.tight_layout(rect=(0, 0.04, 1, 0.93))
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def run_edit_study(
    *,
    n_unedited: int,
    n_cut: int,
    n_splice: int,
    n_speed: int,
    tolerance_s: float = 1.0,
    seed: int = 42,
    out_dir: str | Path,
    quick: bool = False,
    hooks: Optional[EngineHooks] = None,
    duration_s: float = 180.0,
    enf_to_noise_db: float = -10.0,
    reference_duration_s: float = 3600.0,
    extraction_config: Optional[ExtractionConfig] = None,
    edit_config: Optional[EditConfig] = None,
) -> dict:
    """Score the edit detector on synthetic unedited/cut/splice/speed scenarios.

    Args:
        n_unedited/n_cut/n_splice/n_speed: scenario counts per kind (>= 0).
        tolerance_s: event matching tolerance in seconds; stated before scoring
            and echoed in every result row.
        seed: master seed (all scenario seeds derived deterministically).
        out_dir: artifacts directory.
        quick: tiny preset for tests/smoke runs.
        hooks: injectable engine/generator bundle (defaults to the real engine).
        duration_s: clip duration in seconds.
        enf_to_noise_db: ENF-to-noise ratio in dB for every scenario.
        reference_duration_s: synthetic reference length in seconds.
        extraction_config/edit_config: optional config overrides.

    Returns:
        The summary dict also written to edit_study_summary.json, including
        per-kind and overall event scores, false alarms per minute on unedited
        data (with denominators) and the full list of missed truth events.

    Raises:
        ValueError: invalid arguments. Engine exceptions propagate unchanged.
    """
    if quick:
        n_unedited = n_cut = n_splice = n_speed = QUICK_OVERRIDES["n_per_kind"]
        duration_s = QUICK_OVERRIDES["duration_s"]
        reference_duration_s = QUICK_OVERRIDES["reference_duration_s"]
    counts = {"unedited": n_unedited, "cut": n_cut, "splice": n_splice, "speed": n_speed}
    for kind, count in counts.items():
        if isinstance(count, bool) or not isinstance(count, (int, np.integer)) or count < 0:
            raise ValueError(f"n_{kind} must be a non-negative integer, got {count!r}")
    if sum(counts.values()) == 0:
        raise ValueError("at least one scenario is required")
    if not np.isfinite(tolerance_s) or tolerance_s < 0:
        raise ValueError(f"tolerance_s must be finite and >= 0, got {tolerance_s!r}")
    if not np.isfinite(duration_s) or duration_s <= 0:
        raise ValueError(f"duration_s must be finite and > 0, got {duration_s!r}")
    if not np.isfinite(reference_duration_s) or reference_duration_s <= duration_s + 30.0:
        raise ValueError("reference_duration_s must exceed duration_s + 30 s")

    extraction_cfg = extraction_config if extraction_config is not None else ExtractionConfig()
    edit_cfg = edit_config if edit_config is not None else EditConfig()
    cfg_hash = config_fingerprint(extraction_cfg, edit_cfg)
    engine = hooks if hooks is not None else default_hooks()
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    logger.info("edit study: tolerance %.3f s, counts %s, seed %d", tolerance_s, counts, seed)
    reference = engine.make_reference(float(reference_duration_s), int(seed), 1.0)

    rows: list[dict] = []
    misses: list[dict] = []
    false_alarms: list[dict] = []
    for kind in SCENARIO_KINDS:
        for index in range(int(counts[kind])):
            scenario_seed = derive_seed(seed, kind, index)
            scenario_id = f"edit_{kind}{index}"
            scenario = engine.make_scenario(reference, kind=kind, duration_s=float(duration_s),
                                            enf_to_noise_db=float(enf_to_noise_db),
                                            seed=scenario_seed, scenario_id=scenario_id)
            artifacts = engine.extract(scenario.audio, extraction_cfg)
            fused = getattr(artifacts, "fused", None)
            if fused is None:  # no usable trace: nothing can be detected, recorded honestly
                predicted: list[tuple[float, float]] = []
            else:
                predicted = predicted_intervals(engine.detect(fused, edit_cfg))
            scored = match_events(predicted, scenario.edits, tolerance_s)
            scores = event_scores(scored["tp"], scored["fp"], scored["fn"])
            row = synthetic_record(
                scenario_id=scenario_id, kind=kind, seed=int(scenario_seed),
                duration_s=float(scenario.audio.duration_s), tolerance_s=float(tolerance_s),
                config_hash=cfg_hash, generator=engine.generator_id,
                trace_available=fused is not None, **scores)
            rows.append(row)
            for truth_index in scored["missed_truth"]:
                event = scenario.edits[truth_index]
                misses.append(synthetic_record(
                    scenario_id=scenario_id, kind=kind, seed=int(scenario_seed),
                    t_start_s=event.t_start_s, t_end_s=event.t_end_s, type=event.type,
                    tolerance_s=float(tolerance_s), config_hash=cfg_hash,
                    params=dict(scenario.params),
                    note="missed truth event; no predicted interval within tolerance"))
            for pred_index in scored["unmatched_pred"]:
                start, end = predicted[pred_index]
                false_alarms.append(synthetic_record(
                    scenario_id=scenario_id, kind=kind, seed=int(scenario_seed),
                    t_start_s=float(start), t_end_s=float(end), tolerance_s=float(tolerance_s),
                    config_hash=cfg_hash))
            logger.info("%s: tp=%d fp=%d fn=%d", scenario_id, scored["tp"], scored["fp"], scored["fn"])

    per_type: dict[str, dict] = {}
    for kind in SCENARIO_KINDS:
        subset = [r for r in rows if r["kind"] == kind]
        if subset:
            per_type[kind] = {**_accumulate(subset), "n_scenarios": len(subset),
                              "tolerance_s": float(tolerance_s)}
    unedited = [r for r in rows if r["kind"] == "unedited"]
    unedited_seconds = float(sum(r["duration_s"] for r in unedited))
    unedited_false = int(sum(r["fp"] for r in unedited))
    far = false_alarms_per_minute(unedited_false, unedited_seconds)
    edited_rows = [r for r in rows if r["kind"] != "unedited"]

    payload = synthetic_record(
        experiment="edit_study", note=SYNTHETIC_BANNER, seed=int(seed), config_hash=cfg_hash,
        generator=engine.generator_id, tolerance_s=float(tolerance_s),
        params={"counts": {k: int(v) for k, v in counts.items()}, "duration_s": float(duration_s),
                "enf_to_noise_db": float(enf_to_noise_db),
                "reference_duration_s": float(reference_duration_s), "quick": bool(quick)},
        config={"extraction": extraction_cfg.model_dump(mode="json"),
                "edit": edit_cfg.model_dump(mode="json")},
        per_type=per_type,
        overall=_accumulate(rows) if rows else event_scores(0, 0, 0),
        edited_only=_accumulate(edited_rows) if edited_rows else event_scores(0, 0, 0),
        false_alarms_unedited={"n_false": unedited_false, "total_duration_s": unedited_seconds,
                               "total_duration_min": unedited_seconds / 60.0,
                               "n_scenarios": len(unedited), "per_minute": far,
                               "tolerance_s": float(tolerance_s)},
        misses=misses, false_alarm_events=false_alarms, scenarios=rows,
        detector_validated=bool(edit_cfg.detector_validated),
        artifacts={"csv": "edit_study_results.csv", "png": "edit_study.png"},
    )
    write_csv(out_root / "edit_study_results.csv", rows)
    write_json(out_root / "edit_study_summary.json", payload)
    _plot(per_type, far, out_root / "edit_study.png")
    logger.info("edit study: %d misses, %.3f false alarms/min on unedited data", len(misses), far)
    for miss in misses:
        logger.info("missed %s in %s at %.3f s (params=%s)", miss["type"], miss["scenario_id"],
                    miss["t_start_s"], miss["params"])
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="SAMAY edit-detection study (SYNTHETIC data).")
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--quick", action="store_true", help="tiny preset for smoke tests")
    parser.add_argument("--n-unedited", type=int, default=20)
    parser.add_argument("--n-cut", type=int, default=20)
    parser.add_argument("--n-splice", type=int, default=20)
    parser.add_argument("--n-speed", type=int, default=20)
    parser.add_argument("--tolerance-s", type=float, default=1.0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--duration-s", type=float, default=180.0)
    parser.add_argument("--enf-to-noise-db", type=float, default=-10.0)
    parser.add_argument("--reference-duration-s", type=float, default=3600.0)
    parser.add_argument("--log-level", default="INFO")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    from app.core.logging_setup import setup_logging
    setup_logging(args.log_level)
    run_edit_study(n_unedited=args.n_unedited, n_cut=args.n_cut, n_splice=args.n_splice,
                   n_speed=args.n_speed, tolerance_s=args.tolerance_s, seed=args.seed,
                   out_dir=args.out_dir, quick=args.quick, duration_s=args.duration_s,
                   enf_to_noise_db=args.enf_to_noise_db,
                   reference_duration_s=args.reference_duration_s)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
