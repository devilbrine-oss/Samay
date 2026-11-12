"""Shared plumbing for the SAMAY experiment runners (B5-Q).

Everything produced here is **synthetic** (``data_kind="synthetic"``) and every
artifact carries that label, the seeds and the config hash. No DSP algorithm is
implemented in this package: extraction, matching and edit detection are always
delegated to the engine modules named in CONTRACTS 3.

Dependency handling
-------------------
The engine functions are imported lazily by :func:`default_hooks`, so this
package imports cleanly even before B3/B4/B5 are merged. B1's synthetic
generators are used when importable (see :data:`B1_ADAPTERS`); otherwise a
self-contained, clearly-labelled fallback generator is used and the artifact
records ``generator="experiments.fallback"`` so nothing is silently substituted.
"""
from __future__ import annotations

import csv
import hashlib
import importlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import numpy as np
from scipy.signal import lfilter

from app.dsp.types import AudioData, FrequencyTrace, utc
from app.detection.evaluation import TruthEvent
from app.physics.config import ALGORITHM_VERSION, config_hash

logger = logging.getLogger(__name__)

DATA_KIND = "synthetic"
SYNTHETIC_BANNER = (
    "SYNTHETIC data produced by app/experiments. Provisional parameters; "
    "not a measured SAMAY result and not a validated performance claim."
)
IDENTIFIABILITY_TITLE = "Identifiability on SYNTHETIC data — not a measured SAMAY result"
EDIT_STUDY_TITLE = "Edit detection on SYNTHETIC data — not a measured SAMAY result"

# Fixed synthetic origin: no wall-clock anywhere, so runs are byte-reproducible.
SYNTHETIC_T0 = utc(2026, 11, 10, 10, 0, 0.0)
FALLBACK_FS_HZ = 2000.0
FALLBACK_OU_TAU_S = 60.0
FALLBACK_OU_STD_HZ = 0.010
FALLBACK_HARMONIC_AMPLITUDES = {2: 0.020, 3: 0.010, 4: 0.006}
GRID_PERIOD_S = 0.02  # 1 / 50 Hz, used for period-multiple cut scenarios


# --------------------------------------------------------------------------- structures
@dataclass
class Scenario:
    """One synthetic trial input (audio + ground truth in the OUTPUT timeline)."""
    scenario_id: str
    kind: str
    audio: AudioData
    true_start_s: Optional[float]  # offset of the audio start inside the reference grid
    edits: list[TruthEvent] = field(default_factory=list)
    seed: int = 0
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EngineHooks:
    """Injectable dependencies (the real engine by default, fakes in tests).

    make_reference(duration_s, seed, step_s) -> FrequencyTrace
    make_scenario(reference, *, kind, duration_s, enf_to_noise_db, seed,
                  scenario_id, start_s=None) -> Scenario
    extract(audio, ExtractionConfig) -> ExtractionArtifacts
    search(audio_trace, reference, MatchConfig) -> MatchEngineResult
    detect(trace, EditConfig) -> EditEngineResult
    """
    make_reference: Callable[..., FrequencyTrace]
    make_scenario: Callable[..., Scenario]
    extract: Callable[..., Any]
    search: Callable[..., Any]
    detect: Callable[..., Any]
    generator_id: str = "experiments.fallback"


@dataclass(frozen=True)
class MatchSummary:
    """Engine-result view used for scoring (never re-implements matching)."""
    searched: bool
    best_lag_s: Optional[float]
    best_correlation: Optional[float]
    p_value: Optional[float]
    ambiguous: bool
    n_candidates: int
    reason_codes: tuple[str, ...]

    def accepted(self, alpha: float, min_correlation: float) -> bool:
        """Significant match = searched AND p <= alpha AND not ambiguous AND rho >= gate."""
        if not self.searched or self.ambiguous:
            return False
        if self.p_value is None or self.best_correlation is None:
            return False
        return bool(self.p_value <= alpha and self.best_correlation >= min_correlation)


def _first_attr(obj: Any, names: Sequence[str], default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, dict):
            if name in obj:
                return obj[name]
        elif hasattr(obj, name):
            return getattr(obj, name)
    return default


def summarise_match(result: Any, alpha: float, min_correlation: float) -> MatchSummary:
    """Read the fields B5 needs out of a ``MatchEngineResult``.

    Accepts the contract naming (``candidates[].lag_s/.correlation``,
    ``empirical_p_value``, ``searched``) and the common aliases below. Raises
    ValueError with an explicit message if the result exposes none of them, so a
    renamed field fails loudly instead of silently scoring zeros.
    """
    if result is None:
        return MatchSummary(False, None, None, None, False, 0, ())
    candidates = _first_attr(result, ("candidates",), None)
    best_lag = _first_attr(result, ("best_lag_s", "lag_s", "best_lag"))
    if candidates is None and best_lag is None and not hasattr(result, "searched"):
        raise ValueError(
            "MatchEngineResult exposes none of candidates/best_lag_s/searched; "
            "update app.experiments._common.summarise_match for the merged B4 API"
        )
    candidates = list(candidates) if candidates is not None else []
    top = candidates[0] if candidates else None
    if top is not None:
        best_lag = _first_attr(top, ("lag_s", "lag", "offset_s"), best_lag)
    rho = _first_attr(result, ("best_correlation", "correlation", "rho"))
    if rho is None and top is not None:
        rho = _first_attr(top, ("correlation", "rho"))
    p_value = _first_attr(result, ("empirical_p_value", "p_value"))
    if p_value is None and top is not None:
        p_value = _first_attr(top, ("p_value", "empirical_p_value"))
    reason_codes = tuple(_first_attr(result, ("reason_codes",), ()) or ())
    ambiguous = _first_attr(result, ("ambiguous", "is_ambiguous"))
    if ambiguous is None:
        ambiguous = "AMBIGUOUS_CANDIDATES" in reason_codes
    searched = bool(_first_attr(result, ("searched",), True))
    return MatchSummary(
        searched=searched,
        best_lag_s=None if best_lag is None else float(best_lag),
        best_correlation=None if rho is None else float(rho),
        p_value=None if p_value is None else float(p_value),
        ambiguous=bool(ambiguous),
        n_candidates=len(candidates),
        reason_codes=reason_codes,
    )


def predicted_intervals(result: Any) -> list[tuple[float, float]]:
    """Extract ``(t_start_s, t_end_s)`` pairs from an ``EditEngineResult``."""
    if result is None:
        return []
    events = _first_attr(result, ("events",), None)
    if events is None:
        raise ValueError(
            "EditEngineResult exposes no 'events'; update "
            "app.experiments._common.predicted_intervals for the merged B5 API"
        )
    out: list[tuple[float, float]] = []
    for event in events:
        start = _first_attr(event, ("time_start_s", "t_start_s", "start_s"))
        end = _first_attr(event, ("time_end_s", "t_end_s", "end_s"), start)
        if start is None or end is None:
            raise ValueError(f"edit event without start/end times: {event!r}")
        out.append((float(start), float(end)))
    return out


# --------------------------------------------------------------------------- fallback data
def _ou_wander(n: int, step_s: float, seed: int) -> np.ndarray:
    """Stationary AR(1) / OU-like wander in Hz (exact recursion, vectorised)."""
    rng = np.random.default_rng(seed)
    phi = float(np.exp(-step_s / FALLBACK_OU_TAU_S))
    innov = np.full(n, FALLBACK_OU_STD_HZ * np.sqrt(1.0 - phi * phi))
    if n:
        innov[0] = FALLBACK_OU_STD_HZ
    return lfilter([1.0], [1.0, -phi], innov * rng.standard_normal(n))


def fallback_reference(duration_s: float, seed: int, step_s: float = 1.0) -> FrequencyTrace:
    """Synthetic 50 Hz grid trace on a uniform window-centre grid (10 mHz wander)."""
    n = int(round(float(duration_s) / float(step_s)))
    if n < 2:
        raise ValueError(f"reference duration {duration_s} s too short for step {step_s} s")
    freq = 50.0 + _ou_wander(n, float(step_s), seed)
    return FrequencyTrace(
        kind="reference", t_s=np.arange(n, dtype=np.float64) * float(step_s),
        freq_hz=freq, sigma_hz=np.full(n, 0.002), quality=np.full(n, 0.9),
        valid=np.ones(n, dtype=bool), step_s=float(step_s), t0_utc=SYNTHETIC_T0,
        harmonic=1, data_kind=DATA_KIND,
        meta={"generator": "experiments.fallback", "seed": int(seed),
              "ou_tau_s": FALLBACK_OU_TAU_S, "ou_std_hz": FALLBACK_OU_STD_HZ},
    )


def _hum_samples(freq0: np.ndarray, step_s: float, duration_s: float, fs: float,
                 enf_to_noise_db: float, seed: int) -> np.ndarray:
    """Render harmonic hum + white noise. Generation only (never used to fill gaps)."""
    n = int(round(float(duration_s) * fs))
    t = np.arange(n, dtype=np.float64) / fs
    grid_t = np.arange(len(freq0), dtype=np.float64) * step_s
    f0 = np.interp(t, grid_t, freq0)  # synthesis interpolates the *generator* grid
    phase = 2.0 * np.pi * np.cumsum(f0) / fs
    signal = np.zeros(n, dtype=np.float64)
    power = 0.0
    for k, amplitude in FALLBACK_HARMONIC_AMPLITUDES.items():
        signal += amplitude * np.sin(k * phase)
        power += amplitude * amplitude / 2.0
    noise_std = float(np.sqrt(power / (10.0 ** (float(enf_to_noise_db) / 10.0))))
    rng = np.random.default_rng(seed)
    return signal + rng.normal(0.0, noise_std, n)


def _audio_from(samples: np.ndarray, fs: float, scenario_id: str, seed: int) -> AudioData:
    return AudioData(
        samples=np.ascontiguousarray(samples, dtype=np.float64), sample_rate_hz=float(fs),
        n_channels_original=1, channel_used="0", duration_s=float(len(samples) / fs),
        source_path=f"synthetic://{scenario_id}", data_kind=DATA_KIND,
        transformations=[f"synthetic generator seed={seed}", "no normalisation"],
    )


def _apply_edit(samples: np.ndarray, fs: float, edit_type: str, duration_s: float,
                seed: int) -> tuple[np.ndarray, list[TruthEvent], dict[str, Any]]:
    """Apply one synthetic edit; truth times are in the OUTPUT timeline (CONTRACTS 2.4)."""
    rng = np.random.default_rng(seed)
    t0 = float(rng.uniform(0.25, 0.45) * duration_s)
    i0 = int(round(t0 * fs))
    if edit_type == "cut":
        period_multiple = bool(rng.integers(0, 2))
        length = (GRID_PERIOD_S * int(rng.integers(50, 151))) if period_multiple else float(rng.uniform(1.0, 3.0))
        i1 = i0 + int(round(length * fs))
        out = np.concatenate([samples[:i0], samples[i1:]])
        events = [TruthEvent(t0, t0, "cut")]
        params = {"removed_s": float(length), "period_multiple": period_multiple,
                  "grid_period_s": GRID_PERIOD_S}
    elif edit_type == "splice":
        length = float(rng.uniform(2.0, 5.0))
        i1 = i0 + int(round(length * fs))
        donor = i0 + int(round(0.4 * duration_s * fs))
        replacement = samples[donor:donor + (i1 - i0)]
        out = np.concatenate([samples[:i0], replacement, samples[i1:]])
        events = [TruthEvent(t0, t0 + length, "splice")]
        params = {"inserted_s": float(length), "donor_offset_s": float(0.4 * duration_s)}
    elif edit_type == "speed":
        factor = float(rng.choice([0.97, 1.03]))
        length = float(rng.uniform(10.0, 20.0))
        i1 = i0 + int(round(length * fs))
        segment = samples[i0:i1]
        new_n = max(2, int(round(len(segment) / factor)))
        resampled = np.interp(np.linspace(0.0, len(segment) - 1, new_n),
                              np.arange(len(segment), dtype=np.float64), segment)
        out = np.concatenate([samples[:i0], resampled, samples[i1:]])
        events = [TruthEvent(t0, t0 + length / factor, "speed")]
        params = {"speed_factor": factor, "source_segment_s": float(length)}
    else:
        raise ValueError(f"unknown edit type {edit_type!r}")
    params["t_start_s"] = t0
    return out, events, params


def fallback_scenario(reference: FrequencyTrace, *, kind: str, duration_s: float,
                      enf_to_noise_db: float, seed: int, scenario_id: str,
                      start_s: Optional[float] = None) -> Scenario:
    """Self-contained synthetic scenario generator (used when B1 is absent).

    kind: "positive" | "negative" | "unedited" | "cut" | "splice" | "speed".
    A 30 s synthesis margin is rendered so edits never run past the source.
    """
    duration_s = float(duration_s)
    if duration_s <= 0:
        raise ValueError("duration_s must be > 0")
    if kind == "negative":
        source = fallback_reference(duration_s + 60.0, seed + 99991, reference.step_s)
        true_start: Optional[float] = None
        offset = 0.0
    else:
        source = reference
        span = max(0.0, source.duration_s - duration_s - 30.0)
        if start_s is None:
            offset = float(np.random.default_rng(seed).uniform(0.0, span)) if span > 0 else 0.0
        else:
            offset = float(start_s)
        true_start = offset
    i0 = int(round(offset / source.step_s))
    n_grid = int(round((duration_s + 30.0) / source.step_s)) + 2
    freq0 = source.freq_hz[i0:i0 + n_grid]
    if len(freq0) < 2 or not np.all(np.isfinite(freq0)):
        raise ValueError("reference segment has insufficient valid samples for synthesis")
    samples = _hum_samples(freq0, source.step_s, duration_s + 30.0, FALLBACK_FS_HZ,
                           enf_to_noise_db, seed)
    params: dict[str, Any] = {"enf_to_noise_db": float(enf_to_noise_db),
                              "source_offset_s": offset, "fs_hz": FALLBACK_FS_HZ}
    if kind in ("cut", "splice", "speed"):
        samples, events, edit_params = _apply_edit(samples, FALLBACK_FS_HZ, kind, duration_s, seed + 7)
        params.update(edit_params)
    else:
        events = []
    samples = samples[:int(round(duration_s * FALLBACK_FS_HZ))]
    return Scenario(scenario_id=scenario_id, kind=kind,
                    audio=_audio_from(samples, FALLBACK_FS_HZ, scenario_id, seed),
                    true_start_s=true_start, edits=events, seed=int(seed), params=params)


# --------------------------------------------------------------------------- B1 adapter
# B1's public API was not available when B5-Q was written. These are the probes we
# make; if your B1 names differ, extend this table (nothing else needs to change).
B1_ADAPTERS: dict[str, tuple[tuple[str, str], ...]] = {
    "reference": (("app.synthetic.grid", "generate_grid_trace"),
                  ("app.synthetic.grid", "make_grid_trace"),
                  ("app.synthetic.generators", "generate_grid_trace")),
    "audio": (("app.synthetic.audio", "synthesise_audio"),
              ("app.synthetic.audio", "synthesize_audio"),
              ("app.synthetic.generators", "synthesise_audio")),
    "edits": (("app.synthetic.edits", "apply_edit"),
              ("app.synthetic.edits", "apply_edits")),
}


def _probe_b1() -> Optional[dict[str, Callable[..., Any]]]:
    found: dict[str, Callable[..., Any]] = {}
    for role, candidates in B1_ADAPTERS.items():
        for module_name, func_name in candidates:
            try:
                module = importlib.import_module(module_name)
            except ImportError:
                continue
            func = getattr(module, func_name, None)
            if callable(func):
                found[role] = func
                break
    if len(found) != len(B1_ADAPTERS):
        return None
    return found


def default_hooks() -> EngineHooks:
    """Wire the real engine (CONTRACTS 3) and B1 generators when available."""
    from app.dsp.extraction import extract_enf_array
    from app.matching.search import run_match_search
    from app.detection.event_detection import detect_edits_array

    b1 = _probe_b1()
    if b1 is None:
        logger.info("B1 synthetic generators not importable; using experiments.fallback")
        return EngineHooks(fallback_reference, fallback_scenario,
                           extract_enf_array, run_match_search, detect_edits_array,
                           generator_id="experiments.fallback")

    def make_reference(duration_s: float, seed: int, step_s: float) -> FrequencyTrace:
        return b1["reference"](duration_s=duration_s, seed=seed, step_s=step_s)

    def make_scenario(reference: FrequencyTrace, **kwargs: Any) -> Scenario:
        kind = kwargs["kind"]
        start_s = kwargs.get("start_s")
        duration_s = float(kwargs["duration_s"])
        seed = int(kwargs["seed"])
        audio = b1["audio"](reference=reference, start_s=start_s, duration_s=duration_s,
                            enf_to_noise_db=float(kwargs["enf_to_noise_db"]), seed=seed,
                            independent=(kind == "negative"))
        events: list[TruthEvent] = []
        params: dict[str, Any] = {"b1_generator": True}
        if kind in ("cut", "splice", "speed"):
            audio, raw_events, edit_params = b1["edits"](audio, edit_type=kind, seed=seed)
            events = [TruthEvent(float(e["t_start_s"]), float(e["t_end_s"]), kind) for e in raw_events]
            params.update(edit_params)
        return Scenario(kwargs["scenario_id"], kind, audio,
                        None if kind == "negative" else start_s, events, seed, params)

    logger.info("using B1 synthetic generators")
    return EngineHooks(make_reference, make_scenario, extract_enf_array,
                       run_match_search, detect_edits_array, generator_id="b1")


# --------------------------------------------------------------------------- artifacts
def derive_seed(*parts: Any) -> int:
    """Deterministic 63-bit seed from arbitrary parts (no global RNG, no salt)."""
    blob = "|".join(str(p) for p in parts).encode("utf-8")
    return int.from_bytes(hashlib.sha256(blob).digest()[:8], "big") % (2 ** 63)


def signature(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()


def _json_default(value: Any) -> Any:
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"not JSON serialisable: {type(value).__name__}")


def write_json(path: Path, payload: Any) -> Path:
    """Write canonical JSON. ``allow_nan=False`` enforces the no-NaN contract."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False,
                               default=_json_default) + "\n", encoding="utf-8")
    return path


def write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> Path:
    """Write flat rows; column order is the sorted union of keys (stable)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = sorted({key for row in rows for key in row})
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in columns})
    return path


def load_cache(path: Path, expected_signature: str) -> Optional[dict]:
    """Return a cached payload only when its signature matches exactly."""
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("ignoring unreadable cache %s: %s", path, exc)
        return None
    if not isinstance(payload, dict) or payload.get("signature") != expected_signature:
        logger.info("cache %s is stale (signature mismatch); recomputing", path)
        return None
    return payload


def save_cache(path: Path, expected_signature: str, payload: dict) -> Path:
    return write_json(path, {"signature": expected_signature, **payload})


def config_fingerprint(*configs: Any) -> str:
    return config_hash(*configs)


def synthetic_record(**fields: Any) -> dict:
    """Every emitted row/record carries the synthetic label and version."""
    return {"data_kind": DATA_KIND, "algorithm_version": ALGORITHM_VERSION, **fields}
