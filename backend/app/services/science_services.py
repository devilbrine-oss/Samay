"""SAMAY science service layer (batch B5): thin orchestration over pure engines.

Engines are imported directly per CONTRACTS §3 (no defensive shims): a missing
module is an integration error, not a runtime state to paper over.

Contract models come from :mod:`app.schemas.science`; engine-internal dataclasses
(``ExtractionArtifacts``, ``MatchEngineResult``, ``EditEngineResult``,
``ReferenceHealthData``) are converted here and never leak to the API.

Path discipline: every filesystem location is resolved through
:mod:`app.core.paths` at CALL time (so ``SAMAY_DATA_ROOT`` can be redirected by
tests without import-time caching).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import tempfile
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
from pydantic import BaseModel, ValidationError

from app.core.paths import get_data_root, results_dir, uploads_dir
from app.detection.event_detection import EditEngineResult, detect_edits_array
from app.detection.phase import PhaseProduct
from app.dsp.audio_loader import AudioDecodeError, decode_with_ffmpeg, load_audio
from app.dsp.extraction import (
    ExtractionArtifacts,
    compute_spectrogram_view,
    extract_enf_array,
    resample_trace_to_step,
)
from app.dsp.reference_loader import load_reference_session, load_reference_trace_csv
from app.dsp.reference_processor import process_reference_raw
from app.dsp.types import AudioData, FrequencyTrace
from app.matching.search import MatchEngineResult, run_match_search
from app.physics.config import (
    ALGORITHM_VERSION,
    EditConfig,
    ExtractionConfig,
    MatchConfig,
    ReferenceConfig,
    VerdictConfig,
    config_hash as _config_hash,
)
from app.schemas.api import DemoScenario, ExamineRequest, SpectrogramView
from app.schemas.convert import audio_to_info, model_to_trace, trace_to_model
from app.schemas.science import (
    CorrelationCurve,
    EditEvent,
    EditResult,
    EditSeries,
    ExtractionResult,
    FinalResult,
    MatchCandidate,
    MatchResult,
    QualityResult,
    ReasonCode,
    ReferenceGap,
    ReferenceHealth,
    ReferenceResult,
)
from app.services.verdict import decide_verdict

logger = logging.getLogger(__name__)

MIN_FUSED_VALID_FRACTION = 0.5  # documented choice; see FIXES.md
_MAX_CURVE_POINTS = 2000
_MAX_SERIES_POINTS = 4000


class EngineError(Exception):
    """Typed engine/config failure surfaced to the API as an ErrorResponse."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# --- path safety -------------------------------------------------------------


def resolve_data_path(raw: str) -> Path:
    """Resolve a path inside the data root; reject traversal and symlink escapes."""
    root = get_data_root()
    p = Path(raw)
    if ".." in p.parts:
        raise EngineError("PATH_NOT_ALLOWED", "path traversal is not allowed")
    resolved = (p if p.is_absolute() else root / p).resolve()
    if not resolved.is_relative_to(root):
        raise EngineError("PATH_NOT_ALLOWED", "path resolves outside the data root")
    return resolved


def reference_cache_dir() -> Path:
    """Directory holding processed reference traces (``<results>/reference``)."""
    return results_dir() / "reference"


def reference_cache_path(session_id: str) -> Path:
    """Path of the cached ``ReferenceResult`` JSON for one session."""
    from app.services.result_store import _validate

    _validate(session_id, "reference")
    return reference_cache_dir() / f"{session_id}.json"


# --- config handling ---------------------------------------------------------


def _apply_overrides(model_cls, overrides: dict[str, Any] | None):
    try:
        return model_cls(**{**model_cls().model_dump(), **(overrides or {})})
    except ValidationError as exc:
        raise EngineError(
            "INVALID_CONFIG", f"{model_cls.__name__}: {exc.errors(include_url=False)}"
        ) from exc


def build_configs(req: ExamineRequest) -> dict[str, Any]:
    """Build every config for one examination (overrides validated, extra=forbid)."""
    return {
        "extraction": _apply_overrides(ExtractionConfig, req.extraction),
        "reference": _apply_overrides(ReferenceConfig, req.reference),
        "match": _apply_overrides(MatchConfig, req.match),
        "edits": _apply_overrides(EditConfig, req.edits),
        "verdict": _apply_overrides(VerdictConfig, req.verdict),
    }


def config_hash(cfg: BaseModel) -> str:
    """Contract config hash (single-model convenience wrapper)."""
    return _config_hash(cfg)


# --- generic conversion helpers ---------------------------------------------


def _coerce_datetime(value: Any) -> datetime:
    """Aware datetime from an ISO-8601 string (JSON/agent callers) or datetime."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))


def _coerce_claim(claim: Any) -> tuple[datetime, datetime] | None:
    """Normalise a claimed interval to a pair of aware datetimes.

    The engines take datetimes, but JSON/agent callers hand the service layer
    ISO strings (the API parses them through ExamineRequest; direct service calls
    used to fail with `TypeError: unsupported operand type(s) for -: 'str'`).
    """
    if claim is None:
        return None
    start, end = claim
    return (_coerce_datetime(start), _coerce_datetime(end))


def _call(fn, *args, **kwargs):
    """Call an engine function, mapping failures onto typed EngineError codes."""
    try:
        return fn(*args, **kwargs)
    except EngineError:
        raise
    except AudioDecodeError as exc:
        raise EngineError("DECODE_FAILURE", str(exc)) from exc
    except FileNotFoundError as exc:
        raise EngineError("DECODE_FAILURE", str(exc)) from exc
    except ValueError as exc:
        raise EngineError("INVALID_INPUT", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - never crash the job worker
        logger.exception("engine call failed")
        raise EngineError("INTERNAL_ERROR", "internal engine error") from exc


def _json_safe(values: Any) -> list[Optional[float]]:
    arr = np.asarray(values, dtype=np.float64)
    return [None if not math.isfinite(float(v)) else float(v) for v in arr]


def _filter_fields(model_cls, data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k in model_cls.model_fields}


def _reason_codes(values: Any) -> list[ReasonCode]:
    from typing import get_args

    allowed = set(get_args(ReasonCode))
    return [v for v in (values or []) if v in allowed]


# --- data provenance --------------------------------------------------------


def _infer_data_kind(path: Path) -> str:
    """Best-effort provenance from the tree: synthetic unless proven measured.

    A scenario directory carries ``truth.json`` (CONTRACTS §2.4); a reference
    session carries ``manifest.json`` with ``data_kind``; the legacy directory
    name ``synthetic`` also marks generated data. Anything else is ``measured``.
    """
    for parent in (path,) + tuple(path.parents):
        truth = parent / "truth.json"
        if truth.is_file():
            return "synthetic"
        manifest = parent / "manifest.json"
        if manifest.is_file():
            try:
                kind = json.loads(manifest.read_text(encoding="utf-8")).get("data_kind")
            except (OSError, ValueError):
                kind = None
            if kind in ("live", "measured", "synthetic", "placeholder"):
                return str(kind)
        if parent.name in (".", ""):
            break
    if "synthetic" in path.parts:
        return "synthetic"
    return "measured"


# --- extraction -------------------------------------------------------------


def _quality_from_dict(raw: dict[str, Any], cfg: ExtractionConfig, *, evidence_id: str | None) -> QualityResult:
    data: dict[str, Any] = dict(raw)
    data["evidence_id"] = evidence_id
    data["algorithm_version"] = ALGORITHM_VERSION
    data["config_hash"] = config_hash(cfg)
    return QualityResult.model_validate(_filter_fields(QualityResult, data))


def extract_enf(
    audio_path: str | Path,
    cfg: ExtractionConfig,
    *,
    evidence_id: str | None = None,
    source_sha256: str | None = None,
    analysis_id: str | None = None,
    data_kind: str | None = None,
) -> ExtractionResult:
    """Load audio, extract harmonics, fuse, classify quality → ExtractionResult."""
    path = resolve_data_path(str(audio_path))
    audio = _call(
        load_audio, path, evidence_id=evidence_id, source_sha256=source_sha256
    )
    inferred = data_kind or _infer_data_kind(path)
    if inferred == "synthetic":
        audio.data_kind = "synthetic"
    artifacts = _call(extract_enf_array, audio, cfg)
    quality = _quality_from_dict(artifacts.quality, cfg, evidence_id=evidence_id)
    result = ExtractionResult.model_validate(
        _filter_fields(
            ExtractionResult,
            {
                "analysis_id": analysis_id,
                "evidence_id": evidence_id,
                "audio": audio_to_info(audio),
                "harmonic_traces": {
                    str(k): trace_to_model(t) for k, t in artifacts.harmonic_traces.items()
                },
                "fused": None if artifacts.fused is None else trace_to_model(artifacts.fused),
                "fusion_weights": {str(k): float(v) for k, v in artifacts.fusion_weights.items()},
                "fusion_method": cfg.fusion_method,
                "disagreement_mask": (
                    None
                    if artifacts.disagreement_mask is None
                    else [bool(v) for v in artifacts.disagreement_mask]
                ),
                "quality": quality,
                "work_fs_hz": {str(k): float(v) for k, v in artifacts.work_fs_hz.items()},
                "config": cfg.model_dump(mode="json"),
                "algorithm_version": ALGORITHM_VERSION,
                "config_hash": config_hash(cfg),
            },
        )
    )
    return result


def assess_signal_quality(
    audio_path: str | Path,
    cfg: ExtractionConfig,
    *,
    evidence_id: str | None = None,
    source_sha256: str | None = None,
) -> QualityResult:
    """Quality gate only (contract §3). Runs one extraction and returns its quality."""
    return extract_enf(
        audio_path, cfg, evidence_id=evidence_id, source_sha256=source_sha256
    ).quality


# --- reference --------------------------------------------------------------

_REF_CACHE: "OrderedDict[tuple, ReferenceResult]" = OrderedDict()
_REF_CACHE_LOCK = threading.Lock()
_REF_CACHE_MAX = 8


def _reference_cache_key(source: Path, cfg: ReferenceConfig) -> tuple:
    stat_target = source / "manifest.json" if source.is_dir() else source
    st = stat_target.stat()
    return (str(source), st.st_mtime_ns, st.st_size, config_hash(cfg))


def _write_reference_cache(session_id: str, ref: ReferenceResult) -> None:
    out_dir = reference_cache_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{session_id}.json"
    with tempfile.NamedTemporaryFile(
        "w", dir=out_dir, suffix=".tmp", delete=False, encoding="utf-8"
    ) as fh:
        tmp = fh.name
        fh.write(ref.model_dump_json())
    os.replace(tmp, path)


def _health_from_dataclass(health: Any) -> ReferenceHealth:
    if health is None:
        return ReferenceHealth()
    if isinstance(health, BaseModel):
        data = health.model_dump()
    elif hasattr(health, "__dataclass_fields__"):
        from dataclasses import asdict

        data = asdict(health)
    else:
        data = dict(health)
    data["gaps"] = [
        ReferenceGap.model_validate(_filter_fields(ReferenceGap, g))
        for g in (data.get("gaps") or [])
    ]
    return ReferenceHealth.model_validate(_filter_fields(ReferenceHealth, data))


def process_reference(
    source: str | Path,
    cfg: ReferenceConfig,
    *,
    session_id: str | None = None,
) -> ReferenceResult:
    """Process a raw reference session directory or a prerecorded trace CSV."""
    path = resolve_data_path(str(source))
    key = _reference_cache_key(path, cfg)
    with _REF_CACHE_LOCK:
        if key in _REF_CACHE:
            _REF_CACHE.move_to_end(key)
            return _REF_CACHE[key]

    common = {
        "config": cfg.model_dump(mode="json"),
        "algorithm_version": ALGORITHM_VERSION,
        "config_hash": config_hash(cfg),
    }

    if path.is_dir():
        session = _call(load_reference_session, path)
        trace_a, trace_b, health_data = _call(process_reference_raw, session, cfg)
        kind = "synthetic" if session.data_kind == "synthetic" else "measured_raw"
        data = {
            "session_id": session.session_id,
            "device_id": session.manifest.get("device_id"),
            "source_kind": kind,
            "data_kind": session.data_kind,
            "calibration_id": session.manifest.get("calibration_id"),
            "trace": trace_to_model(trace_a),
            "trace_estimator_b": None if trace_b is None else trace_to_model(trace_b),
            "health": _health_from_dataclass(health_data),
            **common,
        }
    else:
        trace = _call(
            load_reference_trace_csv, path, step_s=float(cfg.output_step_s), session_id=session_id
        )
        warnings = list(trace.meta.get("warnings") or [])
        synthetic = trace.data_kind == "synthetic" or "synthetic" in path.parts
        data = {
            "session_id": session_id or trace.meta.get("session_id") or path.stem,
            "source_kind": "synthetic" if synthetic else "prerecorded_trace",
            "data_kind": trace.data_kind,
            "trace": trace_to_model(trace),
            "trace_estimator_b": None,
            "health": ReferenceHealth(passed=not warnings, warnings=warnings),
            **common,
        }

    ref = ReferenceResult.model_validate(_filter_fields(ReferenceResult, data))
    _write_reference_cache(ref.session_id, ref)
    with _REF_CACHE_LOCK:
        _REF_CACHE[key] = ref
        _REF_CACHE.move_to_end(key)
        while len(_REF_CACHE) > _REF_CACHE_MAX:
            _REF_CACHE.popitem(last=False)
    return ref


# --- matching ---------------------------------------------------------------


def select_match_trace(extraction: ExtractionResult) -> tuple[FrequencyTrace, str]:
    """Fused trace when usable, else the harmonic whose median SNR is highest."""
    fused = extraction.fused
    if fused is not None:
        valid = np.asarray(fused.valid, dtype=bool)
        fraction = float(valid.mean()) if valid.size else 0.0
        if fraction >= MIN_FUSED_VALID_FRACTION:
            return model_to_trace(fused), f"match trace: fused (valid_fraction={fraction:.3f})"

    best, best_snr = None, -np.inf
    for trace in extraction.harmonic_traces.values():
        valid = np.asarray(trace.valid, dtype=bool)
        if not valid.any():
            continue
        snr = trace.snr_db
        snr_values = np.asarray([v for v in (snr or [])], dtype=np.float64)
        median = (
            float(np.nanmedian(snr_values[valid])) if snr_values.size == len(valid) else -np.inf
        )
        if median > best_snr:
            best, best_snr = trace, median
    if best is None:
        raise EngineError("INVALID_NO_TRACE", "no usable harmonic trace for matching")
    return (
        model_to_trace(best),
        f"match trace: harmonic {best.harmonic} (median SNR {best_snr:.1f} dB; fused below threshold)",
    )


def _resample_if_needed(trace: FrequencyTrace, step_s: float) -> FrequencyTrace:
    if abs(float(trace.step_s) - float(step_s)) < 1e-9:
        return trace
    return _call(resample_trace_to_step, trace, step_s)


def _decimate_curve(
    lags: np.ndarray, rho: np.ndarray, max_points: int
) -> tuple[list[float], list[float]]:
    """Max-|rho| per bucket so sharp peaks survive decimation (never averaged away)."""
    n = lags.size
    if n == 0:
        return [], []
    finite = np.isfinite(rho)
    if not finite.any():
        return [], []
    if n <= max_points:
        idx = np.flatnonzero(finite)
        return lags[idx].tolist(), rho[idx].tolist()
    keep = [
        int(bucket[np.argmax(np.abs(rho[bucket]))])
        for bucket in np.array_split(np.arange(n), max_points)
        if np.isfinite(rho[bucket]).any()
    ]
    return lags[keep].tolist(), rho[keep].tolist()


def _match_to_model(
    eng: MatchEngineResult,
    cfg: MatchConfig,
    analysis_id: str | None,
    note: str | None = None,
) -> MatchResult:
    candidates = [
        MatchCandidate(
            rank=int(c.rank),
            lag_s=float(c.lag_s),
            start_utc=c.start_utc,
            end_utc=c.end_utc,
            correlation=float(c.correlation),
            overlap_count=int(c.overlap_count),
            valid_fraction=float(c.valid_fraction),
            p_value=None if c.p_value is None else float(c.p_value),
        )
        for c in (eng.candidates or [])
    ]
    lags, rho = _decimate_curve(
        np.asarray(eng.lags_s, dtype=np.float64),
        np.asarray(eng.rho, dtype=np.float64),
        _MAX_CURVE_POINTS,
    )
    curve = CorrelationCurve(lags_s=lags, rho=rho) if lags else None
    null_scores = [float(v) for v in np.asarray(eng.null_scores, dtype=np.float64).ravel() if np.isfinite(v)]
    data = {
        "analysis_id": analysis_id,
        "searched": bool(eng.searched),
        "search_start_utc": eng.search_start_utc,
        "search_end_utc": eng.search_end_utc,
        "n_lags_tested": int(eng.n_lags_tested),
        "candidates": candidates,
        "best_correlation": eng.best_correlation,
        "secondary_correlation": eng.secondary_correlation,
        "null_method": eng.null_method if eng.null_method in ("segment", "phase_randomized", "block_shuffle") else None,
        "null_replicates": len(null_scores),
        "null_scores": null_scores,
        "empirical_p_value": eng.empirical_p_value,
        "p_value_unavailable_reason": eng.p_value_unavailable_reason,
        "candidate_interval_utc": eng.candidate_interval_utc,
        "timestamp_uncertainty_ms": eng.timestamp_uncertainty_ms,
        "uncertainty_status": eng.uncertainty_status,
        "uncertainty_components_ms": dict(eng.uncertainty_components_ms or {}),
        "correlation_curve": curve,
        "claimed_interval_utc": eng.claimed_interval_utc,
        "claim_correlation": eng.claim_correlation,
        "reference_coverage_fraction": eng.reference_coverage_fraction,
        "limitations": ([*eng.limitations, note] if note else list(eng.limitations or [])),
        "reason_codes": _reason_codes(eng.reason_codes),
        "config": cfg.model_dump(mode="json"),
        "algorithm_version": ALGORITHM_VERSION,
        "config_hash": config_hash(cfg),
        "runtime_s": float(eng.runtime_s),
    }
    return MatchResult.model_validate(_filter_fields(MatchResult, data))


def evaluate_match(
    extraction: ExtractionResult,
    reference: ReferenceResult,
    cfg: MatchConfig,
    claimed_interval_utc: tuple[datetime, datetime] | None = None,
    analysis_id: str | None = None,
) -> MatchResult:
    """Search the extraction's match trace against the reference trace."""
    audio_trace, note = select_match_trace(extraction)
    a = _resample_if_needed(audio_trace, float(cfg.step_s))
    r = _resample_if_needed(model_to_trace(reference.trace), float(cfg.step_s))
    eng = _call(run_match_search, a, r, cfg, _coerce_claim(claimed_interval_utc))
    # Which trace was matched belongs to the match artifact, not to the
    # orchestrator: decide_verdict folds MatchResult.limitations into the final
    # result, so the agent-style sequence (extract -> match -> decide) and
    # run_examination produce the same record.
    return _match_to_model(eng, cfg, analysis_id, note=note)


# --- edits ------------------------------------------------------------------


def _edit_to_model(
    eng: EditEngineResult, cfg: EditConfig, analysis_id: str | None
) -> EditResult:
    events = [
        EditEvent.model_validate(
            _filter_fields(
                EditEvent,
                {
                    "event_id": e.event_id,
                    "time_start_s": float(e.time_start_s),
                    "time_end_s": float(e.time_end_s),
                    "detectors": list(e.detectors),
                    "score": float(e.score),
                    "class_hint": e.class_hint,
                    "features": {k: float(v) for k, v in (e.features or {}).items()},
                },
            )
        )
        for e in (eng.events or [])
    ]
    series = None
    t = np.asarray(eng.t_s, dtype=np.float64)
    if t.size:
        residual = np.asarray(eng.residual_z, dtype=np.float64)
        cusum_pos = np.asarray(eng.cusum_pos, dtype=np.float64)
        cusum_neg = np.asarray(eng.cusum_neg, dtype=np.float64)
        phase_z = None if eng.phase_residual_z is None else np.asarray(eng.phase_residual_z, dtype=np.float64)
        phase_t = None if eng.phase_t_s is None else np.asarray(eng.phase_t_s, dtype=np.float64)
        idx = np.arange(t.size)
        if t.size > _MAX_SERIES_POINTS:
            idx = np.linspace(0, t.size - 1, _MAX_SERIES_POINTS).astype(int)
        p_idx = None
        if phase_z is not None and phase_z.size:
            p_idx = np.arange(phase_z.size)
            if phase_z.size > _MAX_SERIES_POINTS:
                p_idx = np.linspace(0, phase_z.size - 1, _MAX_SERIES_POINTS).astype(int)
        pt_idx = None
        if phase_t is not None and phase_t.size:
            pt_idx = np.arange(phase_t.size)
            if phase_t.size > _MAX_SERIES_POINTS:
                pt_idx = np.linspace(0, phase_t.size - 1, _MAX_SERIES_POINTS).astype(int)
        series = EditSeries(
            t_s=t[idx].tolist(),
            residual_z=_json_safe(residual[idx]),
            cusum_pos=_json_safe(cusum_pos[idx]),
            cusum_neg=_json_safe(cusum_neg[idx]),
            phase_residual_z=None if p_idx is None else _json_safe(phase_z[p_idx]),
            phase_t_s=None if pt_idx is None else phase_t[pt_idx].tolist(),
        )
    data = {
        "analysis_id": analysis_id,
        "events": events,
        "series": series,
        "time_scale_estimate": eng.time_scale,
        "time_scale_sigma": eng.time_scale_sigma,
        "detector_validated": bool(cfg.detector_validated),
        "limitations": list(eng.limitations or []),
        "reason_codes": _reason_codes(eng.reason_codes),
        "config": cfg.model_dump(mode="json"),
        "algorithm_version": ALGORITHM_VERSION,
        "config_hash": config_hash(cfg),
    }
    return EditResult.model_validate(_filter_fields(EditResult, data))


def _detect_edits_from_trace(
    trace: FrequencyTrace,
    cfg: EditConfig,
    *,
    narrowband_phase: PhaseProduct | None = None,
    analysis_id: str | None = None,
) -> EditResult:
    eng = _call(detect_edits_array, trace, cfg, narrowband_phase=narrowband_phase)
    return _edit_to_model(eng, cfg, analysis_id)


def detect_edit_events(
    extraction: ExtractionResult,
    cfg: EditConfig,
    analysis_id: str | None = None,
) -> EditResult:
    """Run the edit detectors on the extraction's match trace (contract §3)."""
    trace, _note = select_match_trace(extraction)
    return _detect_edits_from_trace(trace, cfg, analysis_id=analysis_id)


# --- verdict ----------------------------------------------------------------


def decide(
    *,
    quality: QualityResult,
    match: MatchResult | None,
    edits: EditResult | None,
    reference: ReferenceResult | None,
    extraction: ExtractionResult | None,
    cfg: VerdictConfig,
    analysis_id: str,
    evidence_id: str,
    claimed_interval_utc=None,
    failure_code: ReasonCode | None = None,
    failure_message: str | None = None,
    config_hashes: list[str] | None = None,
) -> FinalResult:
    """Thin wrapper around :func:`app.services.verdict.decide_verdict`."""
    return _call(
        decide_verdict,
        quality=quality,
        match=match,
        edits=edits,
        reference=reference,
        extraction=extraction,
        cfg=cfg,
        analysis_id=analysis_id,
        evidence_id=evidence_id,
        claimed_interval_utc=_coerce_claim(claimed_interval_utc),
        failure_code=failure_code,
        failure_message=failure_message,
        config_hashes=config_hashes,
    )


def _make_failure_final(
    code: str,
    message: str,
    hashes: dict[str, str],
    analysis_id: str,
    evidence_id: str = "",
) -> FinalResult:
    """TECHNICAL_FAILURE FinalResult for decode/config/internal errors.

    Built directly (not through the patchable verdict helper) so a failure is
    always reported as a failure.
    """
    from typing import get_args

    reason: ReasonCode = code if code in get_args(ReasonCode) else "INTERNAL_ERROR"
    payload = "|".join(hashes.values()) + _config_hash(VerdictConfig())
    return FinalResult(
        analysis_id=analysis_id,
        evidence_id=evidence_id,
        status="TECHNICAL_FAILURE",
        limitations=[f"{code}: {message}"],
        algorithm_version=ALGORITHM_VERSION,
        reason_codes=[reason],
        config_hash=hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        created_utc=datetime.now(timezone.utc),
    )


def _narrowband_phase(
    artifacts: ExtractionArtifacts,
    cfg: ExtractionConfig,
    audio: AudioData | None = None,
) -> PhaseProduct | None:
    """Build an edge-trimmed analytic PhaseProduct for the primary harmonic."""
    product = artifacts.products.get(int(cfg.primary_harmonic))
    existing = getattr(product, "phase", None) if product is not None else None
    if existing is not None or audio is None or audio.samples.size == 0:
        return existing
    from app.detection.phase import phase_product
    from app.dsp.filtering import narrowband_filter, settle_time_s
    from app.dsp.preprocessing import remove_dc, to_work_rate

    k = int(cfg.primary_harmonic)
    centre = k * float(cfg.nominal_hz)
    x = remove_dc(audio.samples)
    work, work_fs = to_work_rate(x, float(audio.sample_rate_hz), centre_hz=centre, factor=cfg.work_fs_factor)
    nb_sig = narrowband_filter(
        work, work_fs, centre_hz=centre, half_width_hz=cfg.band_half_width_hz, order=cfg.bandpass_order
    )
    pp = phase_product(nb_sig, work_fs, harmonic=k, centre_hz=centre)
    trim_s = max(2.0, float(settle_time_s(work_fs, max(1.0, centre - cfg.band_half_width_hz), cfg.bandpass_order)))
    trim_n = int(round(trim_s * work_fs))
    if 2 * trim_n < pp.phase_rad.shape[0]:
        pp.phase_rad[:trim_n] = np.nan
        pp.phase_rad[-trim_n:] = np.nan
    return pp


def _load_audio_with_ffmpeg_fallback(
    audio_path: Path,
    *,
    evidence_id: Optional[str],
    source_sha256: Optional[str],
):
    try:
        return load_audio(audio_path, evidence_id=evidence_id, source_sha256=source_sha256)
    except AudioDecodeError as orig_exc:
        import tempfile

        try:
            with tempfile.TemporaryDirectory() as td:
                tmp_wav = Path(td) / "decoded.wav"
                decode_with_ffmpeg(audio_path, tmp_wav)
                audio = load_audio(
                    tmp_wav,
                    evidence_id=evidence_id,
                    source_sha256=source_sha256,
                    sidecar=False,
                )
                audio.source_path = str(audio_path)
                audio.transformations.append("ffmpeg_decode_to_wav")
                return audio
        except Exception:
            raise orig_exc


def run_examination(
    req: ExamineRequest,
    store,
    analysis_id: str,
    progress: Callable[[str, float, str | None], None] | None = None,
) -> FinalResult:
    """Full pipeline with the quality gate; saves every artifact as it exists."""
    def report(stage: str, frac: float, msg: str | None = None) -> None:
        if progress is not None:
            progress(stage, frac, msg)

    hashes: dict[str, str] = {}
    evidence_id = req.evidence_id or ""
    store.save(analysis_id, "request", req)
    try:
        cfgs = build_configs(req)
        hashes = {k: config_hash(c) for k, c in cfgs.items()}
        audio_path = resolve_data_path(req.audio_path)
        reference_source = resolve_data_path(req.reference_source)

        report("quality_check", 0.05)
        # ONE extraction for quality + extraction (never decode twice).
        path_data_kind = _infer_data_kind(audio_path)
        audio = _call(
            _load_audio_with_ffmpeg_fallback,
            audio_path,
            evidence_id=req.evidence_id,
            source_sha256=req.source_sha256,
        )
        if path_data_kind == "synthetic":
            audio.data_kind = "synthetic"
        evidence_id = evidence_id or (audio.evidence_id or "")
        artifacts = _call(extract_enf_array, audio, cfgs["extraction"])
        quality = _quality_from_dict(artifacts.quality, cfgs["extraction"], evidence_id=evidence_id)
        store.save(analysis_id, "quality", quality)

        report("extraction", 0.35)
        extraction = ExtractionResult.model_validate(
            _filter_fields(
                ExtractionResult,
                {
                    "analysis_id": analysis_id,
                    "evidence_id": evidence_id,
                    "audio": audio_to_info(audio),
                    "harmonic_traces": {
                        str(k): trace_to_model(t)
                        for k, t in artifacts.harmonic_traces.items()
                    },
                    "fused": None if artifacts.fused is None else trace_to_model(artifacts.fused),
                    "fusion_weights": {
                        str(k): float(v) for k, v in artifacts.fusion_weights.items()
                    },
                    "fusion_method": cfgs["extraction"].fusion_method,
                    "disagreement_mask": (
                        None
                        if artifacts.disagreement_mask is None
                        else [bool(v) for v in artifacts.disagreement_mask]
                    ),
                    "quality": quality,
                    "work_fs_hz": {
                        str(k): float(v) for k, v in artifacts.work_fs_hz.items()
                    },
                    "config": cfgs["extraction"].model_dump(mode="json"),
                    "algorithm_version": ALGORITHM_VERSION,
                    "config_hash": hashes["extraction"],
                },
            )
        )
        store.save(analysis_id, "extraction", extraction)

        limitations: list[str] = []
        reference = match = edits = None
        if quality.quality_class != "usable":
            limitations.append(
                "quality gate: signal not usable; reference search and edit analysis skipped"
            )
        else:
            report("reference", 0.5)
            reference = process_reference(reference_source, cfgs["reference"])
            store.save(analysis_id, "reference", reference)

            report("reference_search", 0.8)
            audio_trace, _note = select_match_trace(extraction)
            match = evaluate_match(
                extraction, reference, cfgs["match"], req.claimed_interval_utc, analysis_id
            )
            store.save(analysis_id, "match", match)

            report("edit_review", 0.9)
            edits = _detect_edits_from_trace(
                audio_trace,
                cfgs["edits"],
                narrowband_phase=_narrowband_phase(artifacts, cfgs["extraction"], audio=audio),
                analysis_id=analysis_id,
            )
            store.save(analysis_id, "edits", edits)

        report("verdict", 1.0)
        final = decide(
            quality=quality,
            match=match,
            edits=edits,
            reference=reference,
            extraction=extraction,
            cfg=cfgs["verdict"],
            analysis_id=analysis_id,
            evidence_id=evidence_id,
            claimed_interval_utc=req.claimed_interval_utc,
            config_hashes=list(hashes.values()),
        )
        for limitation in limitations:
            if limitation not in final.limitations:
                final.limitations.append(limitation)
    except EngineError as exc:
        final = _make_failure_final(exc.code, exc.message, hashes, analysis_id, evidence_id)
    except Exception:  # noqa: BLE001 - never leak a stack trace to the API
        logger.exception("examination failed")
        final = _make_failure_final("INTERNAL_ERROR", "internal error", hashes, analysis_id, evidence_id)
    store.save(analysis_id, "final", final)
    return final


# --- demo scenarios & spectrogram -------------------------------------------


def _scenario_root(data_root: Path | None = None) -> Path:
    """The directory holding scenario subdirectories.

    Accepts either the data root (``<root>/synthetic``) or the synthetic
    directory itself (as written by ``build_dataset --out``).
    """
    root = Path(data_root) if data_root is not None else get_data_root()
    nested = root / "synthetic"
    return nested if nested.is_dir() else root


def list_demo_scenarios(data_root: Path | None = None) -> list[DemoScenario]:
    """Synthetic scenarios available for the demo picker (labelled synthetic)."""
    synth = _scenario_root(data_root)
    manifest = synth / "manifest.json"
    try:
        if manifest.is_file():
            entries = json.loads(manifest.read_text(encoding="utf-8"))
            entries = entries.get("scenarios", []) if isinstance(entries, dict) else entries
        else:
            entries = [p.name for p in sorted(synth.iterdir()) if (p / "truth.json").is_file()]
        out: list[DemoScenario] = []
        for entry in entries:
            if isinstance(entry, str):
                sid = entry
                base = synth / entry
            else:
                sid = entry.get("scenario_id") or entry.get("id")
                base = synth / entry.get("dir", sid)
            truth_path = base / "truth.json"
            if not truth_path.is_file():
                continue
            truth = json.loads(truth_path.read_text(encoding="utf-8"))
            audio = base / truth.get("audio_file", "audio.wav")
            source = _resolve_scenario_reference(base, synth, truth)
            claim = truth.get("claimed_interval_utc")
            out.append(
                DemoScenario(
                    scenario_id=sid,
                    title=truth.get("title", sid),
                    audio_path=str(audio),
                    reference_source=str(source),
                    claimed_interval_utc=(
                        tuple(datetime.fromisoformat(x.replace("Z", "+00:00")) for x in claim)
                        if claim
                        else None
                    ),
                    data_kind="synthetic",
                    expected_status_hint=truth.get("expected_status_hint"),
                )
            )
        return out
    except (OSError, ValueError, KeyError, TypeError):
        logger.exception("demo manifest unreadable")
        return []


def _resolve_scenario_reference(base: Path, synth: Path, truth: dict) -> Path:
    """Locate the reference CSV (or raw session dir) a scenario should be matched to."""
    for key in ("reference_csv", "reference_source", "reference_trace"):
        value = truth.get(key)
        if value:
            for candidate in (base / str(value), synth / Path(str(value)).name, Path(str(value))):
                if candidate.is_file():
                    return candidate
    for candidate in (
        synth / "reference_trace.csv",
        synth / "reference.csv",
        base / "reference_trace.csv",
        base / "reference.csv",
    ):
        if candidate.is_file():
            return candidate
    session_id = truth.get("reference_session_id")
    if session_id and (synth / "reference" / str(session_id)).is_dir():
        return synth / "reference" / str(session_id)
    return synth / "reference_trace.csv"


def spectrogram_view(
    req_or_path: ExamineRequest | str | Path, harmonic: int, cfg: ExtractionConfig
) -> SpectrogramView:
    """Narrow-band spectrogram view for the dashboard (invalid cells → null)."""
    raw = req_or_path.audio_path if isinstance(req_or_path, ExamineRequest) else str(req_or_path)
    path = resolve_data_path(raw)
    audio = _call(load_audio, path, sidecar=False)
    view = _call(compute_spectrogram_view, audio, cfg, harmonic=int(harmonic))
    mag = np.asarray(view.get("mag_db", []), dtype=np.float64)
    mag_db = (
        [[None if not math.isfinite(float(v)) else float(v) for v in row] for row in mag]
        if mag.size
        else []
    )
    return SpectrogramView(
        freqs_hz=[float(v) for v in view.get("freqs_hz", [])],
        times_s=[float(v) for v in view.get("times_s", [])],
        mag_db=mag_db,
        harmonic=int(harmonic),
        data_kind=str(view.get("data_kind", audio.data_kind)),
    )
