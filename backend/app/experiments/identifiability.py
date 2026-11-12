"""Identifiability experiment (B5-Q): how long must a clip be to be located?

Runs the REAL engine (extraction -> full search with an empirical null) on
SYNTHETIC positives (audio rendered from a random position of the reference
grid) and SYNTHETIC negatives (audio rendered from an independent grid trace).
Every artifact is labelled ``data_kind="synthetic"``; the blueprint's schematic
curve is never reproduced as a result — only computed numbers are plotted.

CLI:
    python -m app.experiments.identifiability --out-dir datasets/results/ident --quick
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

from app.dsp.types import FrequencyTrace
from app.experiments._common import (
    IDENTIFIABILITY_TITLE,
    SYNTHETIC_BANNER,
    EngineHooks,
    MatchSummary,
    config_fingerprint,
    default_hooks,
    derive_seed,
    load_cache,
    save_cache,
    signature,
    summarise_match,
    synthetic_record,
    write_csv,
    write_json,
)
from app.matching.evaluation import TrialOutcome, summarise_trials, wilson_interval
from app.physics.config import ALGORITHM_VERSION, ExtractionConfig, MatchConfig

logger = logging.getLogger(__name__)

DEFAULT_DURATIONS_S: tuple[float, ...] = (30, 60, 90, 120, 180, 300, 600, 900)
# --quick keeps 60 s as the shortest clip because MatchConfig.min_overlap_s = 60 s:
# a 30 s clip can never be searched and would only produce INCONCLUSIVE rows.
QUICK_OVERRIDES: dict[str, Any] = {
    "durations_s": (60.0, 120.0),
    "n_positive": 2,
    "n_negative": 2,
    "reference_duration_s": 600.0,
    "enf_to_noise_db": (-10.0,),
}
SYNTHESIS_MARGIN_S: float = 30.0


def _rate_block(k: int, n: int) -> dict:
    lo, hi = wilson_interval(k, n)
    return {"k": int(k), "n": int(n), "rate": float(k / n) if n else 0.0,
            "wilson_lo": float(lo), "wilson_hi": float(hi)}


def _validate(durations: Sequence[float], n_positive: int, n_negative: int,
              reference_duration_s: float, enf_to_noise_db: Sequence[float],
              n_null: int, lag_tolerance_s: float) -> tuple[float, ...]:
    values = tuple(sorted({float(d) for d in durations}))
    if not values or any(not np.isfinite(d) or d <= 0 for d in values):
        raise ValueError(f"durations_s must be positive finite numbers, got {durations!r}")
    for name, count in (("n_positive", n_positive), ("n_negative", n_negative), ("n_null", n_null)):
        if isinstance(count, bool) or not isinstance(count, (int, np.integer)) or count < 0:
            raise ValueError(f"{name} must be a non-negative integer, got {count!r}")
    if n_positive + n_negative == 0:
        raise ValueError("n_positive + n_negative must be > 0")
    if not np.isfinite(reference_duration_s) or reference_duration_s <= max(values):
        raise ValueError("reference_duration_s must be finite and longer than the longest clip")
    snrs = tuple(float(v) for v in enf_to_noise_db)
    if not snrs or any(not np.isfinite(v) for v in snrs):
        raise ValueError(f"enf_to_noise_db must be a non-empty finite sequence, got {enf_to_noise_db!r}")
    if not np.isfinite(lag_tolerance_s) or lag_tolerance_s < 0:
        raise ValueError(f"lag_tolerance_s must be finite and >= 0, got {lag_tolerance_s!r}")
    return values


def _trial(reference: FrequencyTrace, hooks: EngineHooks, *, kind: str, duration_s: float,
           snr_db: float, seed: int, scenario_id: str, extraction_cfg: ExtractionConfig,
           match_cfg: MatchConfig, lag_tolerance_s: float, config_hash: str) -> dict:
    start_s: Optional[float] = None
    if kind == "positive":
        span = max(0.0, reference.duration_s - duration_s - SYNTHESIS_MARGIN_S)
        start_s = float(np.random.default_rng(seed).uniform(0.0, span)) if span > 0 else 0.0
    scenario = hooks.make_scenario(reference, kind=kind, duration_s=duration_s,
                                   enf_to_noise_db=snr_db, seed=seed,
                                   scenario_id=scenario_id, start_s=start_s)
    artifacts = hooks.extract(scenario.audio, extraction_cfg)
    fused = getattr(artifacts, "fused", None)
    if fused is None:  # no usable ENF: INCONCLUSIVE, never a forced match
        summary = MatchSummary(False, None, None, None, False, 0, ())
    else:
        summary = summarise_match(hooks.search(fused, reference, match_cfg),
                                  match_cfg.alpha, match_cfg.min_correlation)
    accepted = summary.accepted(match_cfg.alpha, match_cfg.min_correlation)
    true_lag = scenario.true_start_s if kind == "positive" else None
    rank1: Optional[bool] = None
    if kind == "positive":
        rank1 = bool(summary.best_lag_s is not None and true_lag is not None
                     and abs(summary.best_lag_s - true_lag) <= lag_tolerance_s)
    return synthetic_record(
        scenario_id=scenario_id, kind=kind, duration_s=float(duration_s), snr_db=float(snr_db),
        seed=int(seed), true_lag_s=true_lag, found_lag_s=summary.best_lag_s, rank1_correct=rank1,
        accepted=bool(accepted), p_value=summary.p_value, correlation=summary.best_correlation,
        searched=bool(summary.searched), ambiguous=bool(summary.ambiguous),
        n_candidates=int(summary.n_candidates), reason_codes=";".join(summary.reason_codes),
        lag_tolerance_s=float(lag_tolerance_s), config_hash=config_hash,
        generator=hooks.generator_id,
    )


def _outcomes_from_rows(rows: Sequence[dict]) -> list[TrialOutcome]:
    return [TrialOutcome(kind=r["kind"], true_lag_s=r["true_lag_s"], found_lag_s=r["found_lag_s"],
                         rank1_correct=r["rank1_correct"], accepted=bool(r["accepted"]),
                         p_value=r["p_value"], duration_s=float(r["duration_s"]),
                         tags={"scenario_id": str(r["scenario_id"]), "snr_db": str(r["snr_db"]),
                               "seed": str(r["seed"]), "generator": str(r["generator"])})
            for r in rows]


def _duration_row(duration_s: float, rows: list[dict], outcomes: list[TrialOutcome],
                  *, lag_tolerance_s: float, seed: int, config_hash: str, n_null: int,
                  reference_duration_s: float, generator: str) -> dict:
    positives = [o for o in outcomes if o.kind == "positive"]
    negatives = [o for o in outcomes if o.kind == "negative"]
    rank1 = _rate_block(sum(1 for o in positives if o.rank1_correct), len(positives))
    far = _rate_block(sum(1 for o in negatives if o.accepted), len(negatives))
    frr = _rate_block(sum(1 for o in positives if not o.accepted), len(positives))
    matching_rows = summarise_trials(outcomes, lag_tolerance_s=lag_tolerance_s,
                                     group_by=("duration_s",))
    return synthetic_record(
        duration_s=float(duration_s), duration_min=float(duration_s / 60.0),
        n_positive=len(positives), n_negative=len(negatives),
        rank1=rank1, far=far, frr=frr,
        inconclusive=sum(1 for o in outcomes if not o.accepted),
        not_searched=sum(1 for r in rows if not r["searched"]),
        lag_tolerance_s=float(lag_tolerance_s), seed=int(seed), config_hash=config_hash,
        n_null=int(n_null), reference_duration_s=float(reference_duration_s),
        generator=generator, matching_evaluation=matching_rows,
    )


def _flat_row(row: dict) -> dict:
    flat = {k: v for k, v in row.items() if not isinstance(v, (dict, list, tuple))}
    for block in ("rank1", "far", "frr"):
        for key, value in row[block].items():
            flat[f"{block}_{key}"] = value
    return flat


def _plot(rows: Sequence[dict], path: Path) -> Path:
    import matplotlib
    matplotlib.use("Agg", force=True)  # headless, offline
    import matplotlib.pyplot as plt

    minutes = np.array([r["duration_min"] for r in rows], dtype=np.float64)
    fig, axes = plt.subplots(2, 1, figsize=(8.0, 6.5), sharex=True)
    for ax, block, label, colour in (
        (axes[0], "rank1", "Rank-1 identification rate", "#1f77b4"),
        (axes[1], "far", "False accept rate (negatives)", "#d62728"),
    ):
        rate = np.array([r[block]["rate"] for r in rows], dtype=np.float64)
        lo = np.array([r[block]["wilson_lo"] for r in rows], dtype=np.float64)
        hi = np.array([r[block]["wilson_hi"] for r in rows], dtype=np.float64)
        ax.errorbar(minutes, rate, yerr=[np.maximum(rate - lo, 0.0), np.maximum(hi - rate, 0.0)],
                    marker="o", capsize=3, color=colour, label=label)
        for x, y, r in zip(minutes, rate, rows):
            ax.annotate(f"n={r[block]['n']}", (x, y), textcoords="offset points",
                        xytext=(0, 8), fontsize=7, ha="center")
        ax.set_ylim(-0.05, 1.05)
        ax.set_ylabel(label)
        ax.grid(alpha=0.3)
    axes[1].set_xlabel("Clip duration (minutes)")
    fig.suptitle(IDENTIFIABILITY_TITLE, fontsize=11)
    fig.text(0.5, 0.01, SYNTHETIC_BANNER, ha="center", fontsize=7, wrap=True)
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def run_identifiability(
    durations_s: Sequence[float] = DEFAULT_DURATIONS_S,
    *,
    n_positive: int = 20,
    n_negative: int = 20,
    reference_duration_s: float = 7200.0,
    enf_to_noise_db: Sequence[float] = (-10.0, -16.0, -20.0),
    seed: int = 42,
    n_null: int = 199,
    out_dir: str | Path,
    quick: bool = False,
    hooks: Optional[EngineHooks] = None,
    extraction_config: Optional[ExtractionConfig] = None,
    match_config: Optional[MatchConfig] = None,
    lag_tolerance_s: float = 1.0,
    resume: bool = True,
) -> dict:
    """Measure rank-1 identifiability vs clip duration on synthetic data.

    Args:
        durations_s: clip durations in seconds (sorted/deduplicated internally).
        n_positive/n_negative: trials per duration (positives from the reference
            grid, negatives from an independent grid trace).
        reference_duration_s: length of the synthetic reference in seconds.
        enf_to_noise_db: ENF-to-noise ratios in dB, cycled over trials.
        seed: master seed; every trial seed is derived from it deterministically.
        n_null: null replicates for the empirical p-value (MatchConfig.n_null).
        out_dir: artifacts directory (CSV, JSON, PNG, cache/).
        quick: tiny preset for tests/smoke runs.
        hooks: injectable engine/generator bundle (defaults to the real engine).
        extraction_config/match_config: overrides; a supplied match_config is
            used verbatim (n_null/seed arguments are then ignored).
        lag_tolerance_s: rank-1 correctness tolerance in seconds (always reported).
        resume: reuse per-duration JSON caches whose signature matches.

    Returns:
        The summary dict that is also written to identifiability_summary.json.

    Raises:
        ValueError: invalid arguments. Engine exceptions propagate unchanged.
    """
    if quick:
        durations_s = QUICK_OVERRIDES["durations_s"]
        n_positive = QUICK_OVERRIDES["n_positive"]
        n_negative = QUICK_OVERRIDES["n_negative"]
        reference_duration_s = QUICK_OVERRIDES["reference_duration_s"]
        enf_to_noise_db = QUICK_OVERRIDES["enf_to_noise_db"]
    durations = _validate(durations_s, n_positive, n_negative, reference_duration_s,
                          enf_to_noise_db, n_null, lag_tolerance_s)
    snrs = tuple(float(v) for v in enf_to_noise_db)

    extraction_cfg = extraction_config if extraction_config is not None else ExtractionConfig()
    match_cfg = match_config if match_config is not None else MatchConfig(
        n_null=int(n_null), random_seed=int(seed))
    cfg_hash = config_fingerprint(extraction_cfg, match_cfg)
    engine = hooks if hooks is not None else default_hooks()

    out_root = Path(out_dir)
    cache_dir = out_root / "cache"
    out_root.mkdir(parents=True, exist_ok=True)
    logger.info("identifiability: %d durations, %d+%d trials each, reference %.0f s, seed %d",
                len(durations), n_positive, n_negative, reference_duration_s, seed)
    reference = engine.make_reference(float(reference_duration_s), int(seed), match_cfg.step_s)

    rows: list[dict] = []
    all_trials: list[dict] = []
    for duration_s in durations:
        params = {"experiment": "identifiability", "duration_s": duration_s,
                  "n_positive": n_positive, "n_negative": n_negative, "snrs": snrs,
                  "seed": seed, "n_null": match_cfg.n_null,
                  "reference_duration_s": reference_duration_s,
                  "lag_tolerance_s": lag_tolerance_s, "config_hash": cfg_hash,
                  "generator": engine.generator_id, "algorithm_version": ALGORITHM_VERSION}
        sig = signature(params)
        cache_path = cache_dir / f"identifiability_d{duration_s:g}s.json"
        cached = load_cache(cache_path, sig) if resume else None
        if cached is not None:
            trials = list(cached["trials"])
            logger.info("duration %.0f s: loaded %d cached trials", duration_s, len(trials))
        else:
            trials = []
            for kind, count in (("positive", n_positive), ("negative", n_negative)):
                for index in range(int(count)):
                    trial_seed = derive_seed(seed, duration_s, kind, index)
                    scenario_id = f"ident_d{duration_s:g}_{kind}{index}"
                    trials.append(_trial(
                        reference, engine, kind=kind, duration_s=duration_s,
                        snr_db=snrs[index % len(snrs)], seed=trial_seed, scenario_id=scenario_id,
                        extraction_cfg=extraction_cfg, match_cfg=match_cfg,
                        lag_tolerance_s=lag_tolerance_s, config_hash=cfg_hash))
                    logger.debug("duration %.0f s: %s trial %d/%d", duration_s, kind, index + 1, count)
            save_cache(cache_path, sig, {"params": params, "trials": trials})
            logger.info("duration %.0f s: ran %d trials", duration_s, len(trials))
        outcomes = _outcomes_from_rows(trials)
        rows.append(_duration_row(duration_s, trials, outcomes, lag_tolerance_s=lag_tolerance_s,
                                  seed=seed, config_hash=cfg_hash, n_null=match_cfg.n_null,
                                  reference_duration_s=reference_duration_s,
                                  generator=engine.generator_id))
        all_trials.extend(trials)

    payload = synthetic_record(
        experiment="identifiability", note=SYNTHETIC_BANNER, seed=int(seed),
        config_hash=cfg_hash, generator=engine.generator_id,
        lag_tolerance_s=float(lag_tolerance_s),
        params={"durations_s": list(durations), "n_positive": int(n_positive),
                "n_negative": int(n_negative), "reference_duration_s": float(reference_duration_s),
                "enf_to_noise_db": list(snrs), "n_null": int(match_cfg.n_null),
                "quick": bool(quick), "resume": bool(resume)},
        config={"extraction": extraction_cfg.model_dump(mode="json"),
                "matching": match_cfg.model_dump(mode="json")},
        by_duration=rows, trials=all_trials,
        artifacts={"csv": "identifiability_results.csv", "png": "identifiability_curve.png",
                   "cache_dir": "cache"},
    )
    write_csv(out_root / "identifiability_results.csv", [_flat_row(r) for r in rows])
    write_json(out_root / "identifiability_summary.json", payload)
    _plot(rows, out_root / "identifiability_curve.png")
    logger.info("identifiability: wrote artifacts to %s", out_root)
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="SAMAY identifiability study (SYNTHETIC data).")
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--quick", action="store_true", help="tiny preset for smoke tests")
    parser.add_argument("--durations", nargs="+", type=float, default=list(DEFAULT_DURATIONS_S))
    parser.add_argument("--n-positive", type=int, default=20)
    parser.add_argument("--n-negative", type=int, default=20)
    parser.add_argument("--reference-duration-s", type=float, default=7200.0)
    parser.add_argument("--enf-to-noise-db", nargs="+", type=float, default=[-10.0, -16.0, -20.0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--n-null", type=int, default=199)
    parser.add_argument("--lag-tolerance-s", type=float, default=1.0)
    parser.add_argument("--no-resume", action="store_true", help="ignore per-duration caches")
    parser.add_argument("--log-level", default="INFO")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    from app.core.logging_setup import setup_logging
    setup_logging(args.log_level)
    run_identifiability(args.durations, n_positive=args.n_positive, n_negative=args.n_negative,
                        reference_duration_s=args.reference_duration_s,
                        enf_to_noise_db=tuple(args.enf_to_noise_db), seed=args.seed,
                        n_null=args.n_null, out_dir=args.out_dir, quick=args.quick,
                        lag_tolerance_s=args.lag_tolerance_s, resume=not args.no_resume)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
