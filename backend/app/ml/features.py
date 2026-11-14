"""Feature extraction from B3/B5/B4 ARTIFACTS only (B8). No raw audio is read.

Units are encoded in the feature names: ``*_mhz`` (millihertz), ``*_mhz2``
(millihertz squared), ``*_db`` (decibels), ``*_s`` (seconds), ``*_hz`` (hertz),
``*_z`` (dimensionless z-scores). Ratios and fractions are dimensionless.

NaN policy: a feature that the artifacts do not carry is ``np.nan`` — never 0,
never a fabricated value. Imputation happens ONLY inside the sklearn Pipeline
(``SimpleImputer(strategy="median", add_indicator=True)``) fitted on training
folds, never before the split and never on the whole corpus.

Window rows repeat recording-level scalars (clipping, noise floor, entropy):
they are constant within a recording, and a recording never spans splits.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional, Sequence

import numpy as np

from app.dsp.types import FrequencyTrace
from app.physics.config import EditConfig

logger = logging.getLogger(__name__)

DEFAULT_WINDOW_S: float = 60.0
DEFAULT_EVENT_WINDOW_S: float = 10.0
REFERENCE_HARMONICS: tuple[int, ...] = (2, 3, 4)

FEATURE_NAMES_QUALITY: list[str] = [
    "duration_s",
    "valid_window_fraction",
    "clipping_ratio",
    "noise_floor_db",
    "spectral_entropy_median",
    "harmonic_consistency_mhz",
    "freq_variance_mhz2",
    "tracking_continuity_mean",
    "tracking_continuity_min",
    "disagreement_fraction",
    "n_harmonics",
    "n_harmonics_usable",
    "snr_db_median_h2", "snr_db_p10_h2",
    "snr_db_median_h3", "snr_db_p10_h3",
    "snr_db_median_h4", "snr_db_p10_h4",
    "snr_db_median_mean", "snr_db_median_min", "snr_db_p10_min",
    "peak_sharpness_median_h2", "peak_sharpness_median_h3", "peak_sharpness_median_h4",
    "peak_sharpness_median_mean",
]

FEATURE_NAMES_EDIT: list[str] = [
    "window_s",
    "event_duration_s",
    "n_samples_window",
    "valid_fraction_window",
    "fd_abs_median_mhz", "fd_abs_max_mhz", "fd_std_mhz",
    "local_slope_mhz_per_s",
    "var_before_mhz2", "var_after_mhz2", "var_ratio_after_before",
    "mean_diff_post_pre_mhz",
    "cusum_pos_max", "cusum_neg_max", "cusum_above_threshold_s",
    "phase_resid_abs_median_z", "phase_resid_abs_max_z", "phase_resid_std_z",
    "corr_before", "corr_after", "corr_drop",
    "candidate_lag_discontinuity_s",
    "time_scale_estimate", "duration_ratio",
    "snr_db_median_window", "peak_width_hz_window",
    "event_score",
]


@dataclass
class RecordingArtifacts:
    """Everything the engine produced for ONE recording (no samples, no files).

    ``quality`` may be the B3 raw dict or the contract ``QualityResult``.
    ``edits`` may be ``EditEngineResult`` or ``EditResult``; ``match`` may be
    ``MatchEngineResult`` or ``MatchResult``. All are optional: missing inputs
    produce NaN features, not errors.
    """
    harmonic_traces: Optional[dict] = None
    fused: Optional[FrequencyTrace] = None
    quality: Any = None
    edits: Any = None
    match: Any = None
    duration_s: Optional[float] = None
    sample_id: str = ""


# --------------------------------------------------------------------------- readers
def _get(obj: Any, names: Sequence[str], default: Any = np.nan) -> Any:
    """First present key/attribute from ``names`` (tolerates B3/B4/B5 naming)."""
    if obj is None:
        return default
    for name in names:
        if isinstance(obj, Mapping):
            if name in obj and obj[name] is not None:
                return obj[name]
        elif hasattr(obj, name):
            value = getattr(obj, name)
            if value is not None:
                return value
    return default


def _as_mapping(obj: Any) -> dict:
    if obj is None:
        return {}
    if isinstance(obj, Mapping):
        return dict(obj)
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "__dict__"):
        return dict(vars(obj))
    return {}


def _float(value: Any) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return out if np.isfinite(out) else float("nan")


def _finite(values: Any) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float64).ravel() if values is not None else np.zeros(0)
    return arr[np.isfinite(arr)]


def _median(values: Any) -> float:
    arr = _finite(values)
    return float(np.median(arr)) if arr.size else float("nan")


def _p10(values: Any) -> float:
    arr = _finite(values)
    return float(np.percentile(arr, 10.0)) if arr.size else float("nan")


def _harmonic_quality_map(quality: Any) -> dict[int, dict]:
    payload = _as_mapping(quality)
    entries = payload.get("harmonic_quality") or payload.get("harmonics") or payload.get("per_harmonic")
    out: dict[int, dict] = {}
    if isinstance(entries, Mapping):
        for key, value in entries.items():
            try:
                out[int(key)] = _as_mapping(value)
            except (TypeError, ValueError):
                continue
    elif isinstance(entries, (list, tuple)):
        for value in entries:
            item = _as_mapping(value)
            if "harmonic" in item:
                out[int(item["harmonic"])] = item
    return out


def _traces(artifacts: RecordingArtifacts) -> dict[int, FrequencyTrace]:
    out: dict[int, FrequencyTrace] = {}
    for key, value in (artifacts.harmonic_traces or {}).items():
        try:
            out[int(key)] = value
        except (TypeError, ValueError):
            continue
    return out


def _continuity(trace: Optional[FrequencyTrace]) -> float:
    if trace is None or len(trace) < 2:
        return float("nan")
    valid = np.asarray(trace.valid, dtype=bool)
    transitions = int(np.count_nonzero(valid[1:] != valid[:-1]))
    return float(1.0 - transitions / (valid.size - 1))


# --------------------------------------------------------------------------- quality
def _quality_row(artifacts: RecordingArtifacts, fused: Optional[FrequencyTrace],
                 traces: dict[int, FrequencyTrace], hq: dict[int, dict],
                 payload: dict, duration_s: float) -> dict:
    row: dict[str, float] = {name: float("nan") for name in FEATURE_NAMES_QUALITY}
    row["duration_s"] = _float(duration_s)
    row["valid_window_fraction"] = (float(np.mean(fused.valid)) if fused is not None and len(fused)
                                    else _float(payload.get("valid_window_fraction")))
    row["clipping_ratio"] = _float(payload.get("clipping_ratio"))
    row["noise_floor_db"] = _float(payload.get("noise_floor_db"))
    row["spectral_entropy_median"] = _float(payload.get("spectral_entropy_median"))
    row["freq_variance_mhz2"] = (float(np.var(_finite(fused.freq_hz)) * 1e6)
                                 if fused is not None and _finite(fused.freq_hz).size else float("nan"))

    medians: list[float] = []
    sharpness: list[float] = []
    continuities: list[float] = []
    snr_medians: list[float] = []
    snr_p10s: list[float] = []
    for k in REFERENCE_HARMONICS:
        trace = traces.get(k)
        info = hq.get(k, {})
        snr_median = _float(_get(info, ("snr_db_median", "snr_median")))
        if not np.isfinite(snr_median) and trace is not None:
            snr_median = _median(trace.snr_db)
        snr_p10 = _float(_get(info, ("snr_db_p10", "snr_p10")))
        if not np.isfinite(snr_p10) and trace is not None:
            snr_p10 = _p10(trace.snr_db)
        peak = _float(_get(info, ("peak_sharpness_median", "peak_sharpness")))
        continuity = _float(_get(info, ("tracking_continuity",)))
        if not np.isfinite(continuity):
            continuity = _continuity(trace)
        row[f"snr_db_median_h{k}"] = snr_median
        row[f"snr_db_p10_h{k}"] = snr_p10
        row[f"peak_sharpness_median_h{k}"] = peak
        if np.isfinite(snr_median):
            snr_medians.append(snr_median)
        if np.isfinite(snr_p10):
            snr_p10s.append(snr_p10)
        if np.isfinite(peak):
            sharpness.append(peak)
        if np.isfinite(continuity):
            continuities.append(continuity)
        if trace is not None and _finite(trace.freq_hz).size:
            medians.append(float(np.median(_finite(trace.freq_hz))))

    row["snr_db_median_mean"] = float(np.mean(snr_medians)) if snr_medians else float("nan")
    row["snr_db_median_min"] = float(np.min(snr_medians)) if snr_medians else float("nan")
    row["snr_db_p10_min"] = float(np.min(snr_p10s)) if snr_p10s else float("nan")
    row["peak_sharpness_median_mean"] = float(np.mean(sharpness)) if sharpness else float("nan")
    row["tracking_continuity_mean"] = float(np.mean(continuities)) if continuities else float("nan")
    row["tracking_continuity_min"] = float(np.min(continuities)) if continuities else float("nan")
    row["n_harmonics"] = float(len(traces)) if traces else float("nan")
    usable = [k for k, v in hq.items() if v.get("usable")]
    row["n_harmonics_usable"] = float(len(usable)) if hq else float("nan")

    consistency = _float(payload.get("harmonic_consistency_hz"))
    if np.isfinite(consistency):
        row["harmonic_consistency_mhz"] = consistency * 1000.0
    elif len(medians) >= 2:
        diffs = [abs(a - b) for i, a in enumerate(medians) for b in medians[i + 1:]]
        row["harmonic_consistency_mhz"] = float(np.median(diffs) * 1000.0)

    mask = _get(artifacts, ("disagreement_mask",), None)
    if mask is None:
        mask = _get(artifacts.edits, ("disagreement_mask",), None)
    if mask is not None:
        arr = np.asarray(mask, dtype=bool).ravel()
        row["disagreement_fraction"] = float(arr.mean()) if arr.size else float("nan")
    return row


def recording_quality_features(artifacts: RecordingArtifacts) -> dict:
    """One feature row for a whole recording (FEATURE_NAMES_QUALITY order)."""
    payload = _as_mapping(artifacts.quality)
    fused = artifacts.fused
    duration = artifacts.duration_s
    if duration is None:
        duration = fused.duration_s if fused is not None else np.nan
    return _quality_row(artifacts, fused, _traces(artifacts), _harmonic_quality_map(artifacts.quality),
                        payload, float(duration) if duration is not None else float("nan"))


def window_quality_features(artifacts: RecordingArtifacts, *,
                            window_s: float = DEFAULT_WINDOW_S) -> list[dict]:
    """One feature row per non-overlapping ``window_s`` window of the fused trace.

    Windows are clipped to the recording; a trailing partial window is kept only
    if it holds at least one sample. Recording-level scalars are repeated.
    """
    if not np.isfinite(window_s) or window_s <= 0:
        raise ValueError(f"window_s must be finite and > 0, got {window_s!r}")
    fused = artifacts.fused
    if fused is None or len(fused) == 0:
        return []
    payload = _as_mapping(artifacts.quality)
    hq = _harmonic_quality_map(artifacts.quality)
    traces = _traces(artifacts)
    t0 = float(fused.t_s[0])
    t_end = float(fused.t_s[-1]) + float(fused.step_s)
    rows: list[dict] = []
    start = t0
    while start < t_end:
        stop = min(start + window_s, t_end)
        rows.append(_quality_row(
            artifacts, fused.slice_time(start, stop),
            {k: v.slice_time(start, stop) for k, v in traces.items()},
            hq, payload, float(stop - start)))
        start = stop
    return rows


# --------------------------------------------------------------------------- edits
def _event_times(event: Any) -> tuple[float, float]:
    start = _get(event, ("time_start_s", "t_start_s", "start_s"), None)
    end = _get(event, ("time_end_s", "t_end_s", "end_s"), start)
    if start is None or end is None:
        raise ValueError(f"event without start/end times: {event!r}")
    start, end = float(start), float(end)
    if not (np.isfinite(start) and np.isfinite(end)) or end < start:
        raise ValueError(f"event interval invalid: {(start, end)}")
    return start, end


def _series_window(series: Any, start: float, stop: float, key: str,
                   time_key: str = "t_s") -> np.ndarray:
    if series is None:
        return np.zeros(0)
    times = _get(series, (time_key,), None)
    values = _get(series, (key,), None)
    if times is None or values is None:
        return np.zeros(0)
    t = np.asarray(times, dtype=np.float64)
    v = np.asarray(values, dtype=np.float64)
    if t.shape != v.shape:
        return np.zeros(0)
    return v[(t >= start) & (t < stop)]


def event_edit_features(artifacts: RecordingArtifacts, event: Any, *,
                        window_s: float = DEFAULT_EVENT_WINDOW_S,
                        edit_config: Optional[EditConfig] = None) -> dict:
    """Feature row for one candidate event, using +/- ``window_s`` of context."""
    if not np.isfinite(window_s) or window_s <= 0:
        raise ValueError(f"window_s must be finite and > 0, got {window_s!r}")
    cfg = edit_config if edit_config is not None else EditConfig()
    start, end = _event_times(event)
    row: dict[str, float] = {name: float("nan") for name in FEATURE_NAMES_EDIT}
    row["window_s"] = float(window_s)
    row["event_duration_s"] = float(end - start)
    event_features = _as_mapping(_get(event, ("features",), {}))
    row["event_score"] = _float(_get(event, ("score",), np.nan))

    fused = artifacts.fused
    if fused is not None and len(fused):
        lo, hi = max(float(fused.t_s[0]), start - window_s), end + window_s
        window = fused.slice_time(lo, hi)
        row["n_samples_window"] = float(len(window))
        row["valid_fraction_window"] = float(np.mean(window.valid)) if len(window) else float("nan")
        freq = np.asarray(window.freq_hz, dtype=np.float64)
        times = np.asarray(window.t_s, dtype=np.float64)
        good = np.isfinite(freq)
        if good.sum() >= 2:
            diff = np.diff(freq[good]) * 1000.0
            row["fd_abs_median_mhz"] = float(np.median(np.abs(diff))) if diff.size else float("nan")
            row["fd_abs_max_mhz"] = float(np.max(np.abs(diff))) if diff.size else float("nan")
            row["fd_std_mhz"] = float(np.std(diff)) if diff.size else float("nan")
            slope = np.polyfit(times[good], freq[good], 1)[0]
            row["local_slope_mhz_per_s"] = float(slope * 1000.0)
        before = _finite(fused.slice_time(lo, start).freq_hz)
        after = _finite(fused.slice_time(end, hi).freq_hz)
        if before.size:
            row["var_before_mhz2"] = float(np.var(before) * 1e6)
        if after.size:
            row["var_after_mhz2"] = float(np.var(after) * 1e6)
        if before.size and after.size and np.var(before) > 0:
            row["var_ratio_after_before"] = float(np.var(after) / np.var(before))
        if before.size and after.size:
            row["mean_diff_post_pre_mhz"] = float((np.mean(after) - np.mean(before)) * 1000.0)
        row["snr_db_median_window"] = _median(window.snr_db)

    series = _get(artifacts.edits, ("series",), None)
    pos = _finite(_series_window(series, start - window_s, end + window_s, "cusum_pos"))
    neg = _finite(_series_window(series, start - window_s, end + window_s, "cusum_neg"))
    if pos.size:
        row["cusum_pos_max"] = float(np.max(pos))
    if neg.size:
        row["cusum_neg_max"] = float(np.max(neg))
    residual = _series_window(series, start - window_s, end + window_s, "residual_z")
    residual_finite = _finite(residual)
    if residual_finite.size:
        step = float(fused.step_s) if fused is not None else 1.0
        row["cusum_above_threshold_s"] = float(
            np.count_nonzero(np.abs(residual_finite) > cfg.jump_z_threshold) * step)
    phase = _finite(_series_window(series, start - window_s, end + window_s,
                                   "phase_residual_z", "phase_t_s"))
    if phase.size:
        row["phase_resid_abs_median_z"] = float(np.median(np.abs(phase)))
        row["phase_resid_abs_max_z"] = float(np.max(np.abs(phase)))
        row["phase_resid_std_z"] = float(np.std(phase))

    corr_before = _float(_get(artifacts.match, ("correlation_before",), event_features.get("corr_before")))
    corr_after = _float(_get(artifacts.match, ("correlation_after",), event_features.get("corr_after")))
    row["corr_before"], row["corr_after"] = corr_before, corr_after
    if np.isfinite(corr_before) and np.isfinite(corr_after):
        row["corr_drop"] = float(corr_before - corr_after)
    row["candidate_lag_discontinuity_s"] = _float(
        _get(artifacts.match, ("candidate_lag_discontinuity_s",),
             event_features.get("lag_discontinuity_s")))
    row["time_scale_estimate"] = _float(_get(artifacts.edits, ("time_scale_estimate",), np.nan))
    row["duration_ratio"] = _float(event_features.get("duration_ratio"))
    row["peak_width_hz_window"] = _float(event_features.get("peak_width_hz"))
    return row


# --------------------------------------------------------------------------- matrix
def to_matrix(records_or_dicts: Iterable[Any], names: Sequence[str]) -> np.ndarray:
    """Build a float64 matrix in ``names`` order. Missing/None values become NaN.

    Accepts an iterable of dicts (or objects with those attributes) or a pandas
    DataFrame. NO imputation, NO scaling, NO dropping of rows happens here.

    Raises:
        ValueError: empty ``names``, duplicate names, or a non-numeric value.
    """
    columns = list(names)
    if not columns:
        raise ValueError("names must be a non-empty feature-name list")
    if len(set(columns)) != len(columns):
        raise ValueError("names contains duplicates")
    if hasattr(records_or_dicts, "columns"):  # pandas DataFrame without importing pandas
        rows = records_or_dicts.to_dict("records")
    else:
        rows = list(records_or_dicts)
    matrix = np.full((len(rows), len(columns)), np.nan, dtype=np.float64)
    for i, row in enumerate(rows):
        for j, name in enumerate(columns):
            value = row.get(name) if isinstance(row, Mapping) else getattr(row, name, None)
            if value is None:
                continue
            if isinstance(value, (bool, np.bool_)):
                matrix[i, j] = float(value)
                continue
            try:
                matrix[i, j] = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"non-numeric feature {name!r} in row {i}: {value!r}") from exc
    return matrix


# --------------------------------------------------------------------------- inference
#: Features that cannot be derived from a ``QualityResult`` alone (they need the
#: extracted traces or the inter-harmonic disagreement mask). They are NaN at
#: inference time; the demo's training matrix keeps them so train/inference share
#: one vector, and the model must tolerate them (the imputer is fitted on train).
NOT_AVAILABLE_AT_INFERENCE: list[str] = [
    "freq_variance_mhz2",
    "disagreement_fraction",
]


def features_from_quality_result(quality: Any, *, duration_s: Optional[float] = None) -> dict:
    """Build exactly ``FEATURE_NAMES_QUALITY`` from a pydantic ``QualityResult``.

    Mapping (all values from the quality artifact, so inference needs no audio):

    ``duration_s``               caller-supplied (the evidence manifest's duration)
    ``valid_window_fraction``    ``QualityResult.valid_window_fraction``
    ``clipping_ratio``           ``QualityResult.clipping_ratio``
    ``noise_floor_db``           ``QualityResult.noise_floor_db``
    ``spectral_entropy_median``  ``QualityResult.spectral_entropy_median``
    ``harmonic_consistency_mhz`` ``QualityResult.harmonic_consistency_hz × 1000``
    ``tracking_continuity_*``    from ``harmonic_quality[*].tracking_continuity``
    ``n_harmonics``              ``len(QualityResult.harmonic_quality)``
    ``n_harmonics_usable``       ``len(QualityResult.usable_harmonics)``
    ``snr_db_median_hK``/``p10``/``peak_sharpness_median_hK``  per-harmonic entries
    ``*_mean``/``*_min``         aggregates over harmonics 2–4

    ``freq_variance_mhz2`` and ``disagreement_fraction`` are NaN (see
    :data:`NOT_AVAILABLE_AT_INFERENCE`). Missing numbers stay NaN — never 0.
    """
    row: dict[str, float] = {name: float("nan") for name in FEATURE_NAMES_QUALITY}
    if quality is None:
        return row
    row["duration_s"] = _float(duration_s)
    row["valid_window_fraction"] = _float(_get(quality, ("valid_window_fraction",)))
    row["clipping_ratio"] = _float(_get(quality, ("clipping_ratio",)))
    row["noise_floor_db"] = _float(_get(quality, ("noise_floor_db",)))
    row["spectral_entropy_median"] = _float(_get(quality, ("spectral_entropy_median",)))

    consistency = _float(_get(quality, ("harmonic_consistency_hz",)))
    if np.isfinite(consistency):
        row["harmonic_consistency_mhz"] = consistency * 1000.0

    harmonics = list(_get(quality, ("harmonic_quality",), []) or [])
    usable = list(_get(quality, ("usable_harmonics",), []) or [])
    row["n_harmonics"] = float(len(harmonics)) if harmonics else float("nan")
    row["n_harmonics_usable"] = float(len(usable)) if harmonics else float("nan")

    snr_medians: list[float] = []
    snr_p10s: list[float] = []
    sharpness: list[float] = []
    continuities: list[float] = []
    for entry in harmonics:
        number = int(_get(entry, ("harmonic",), 0) or 0)
        snr_median = _float(_get(entry, ("snr_db_median",)))
        snr_p10 = _float(_get(entry, ("snr_db_p10",)))
        peak = _float(_get(entry, ("peak_sharpness_median",)))
        continuity = _float(_get(entry, ("tracking_continuity",)))
        if number in REFERENCE_HARMONICS:
            row[f"snr_db_median_h{number}"] = snr_median
            row[f"snr_db_p10_h{number}"] = snr_p10
            row[f"peak_sharpness_median_h{number}"] = peak
        for values, bucket in ((snr_median, snr_medians), (snr_p10, snr_p10s),
                               (peak, sharpness), (continuity, continuities)):
            if np.isfinite(values):
                bucket.append(values)

    row["snr_db_median_mean"] = float(np.mean(snr_medians)) if snr_medians else float("nan")
    row["snr_db_median_min"] = float(np.min(snr_medians)) if snr_medians else float("nan")
    row["snr_db_p10_min"] = float(np.min(snr_p10s)) if snr_p10s else float("nan")
    row["peak_sharpness_median_mean"] = float(np.mean(sharpness)) if sharpness else float("nan")
    row["tracking_continuity_mean"] = float(np.mean(continuities)) if continuities else float("nan")
    row["tracking_continuity_min"] = float(np.min(continuities)) if continuities else float("nan")
    return row
