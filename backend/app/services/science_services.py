"""SAMAY science service layer (batch B5): thin orchestration over pure engines.

Engines (B2-D/B3/B4-D) and verdict (B6-D) are imported defensively: if a module
is not merged yet the symbol is None and calling it yields a TECHNICAL_FAILURE
final result (never a crash). Tests monkeypatch these module-level symbols.
All contract models are imported from the app.schemas package root (B0).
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
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np
import soundfile as sf
from pydantic import BaseModel, ValidationError

from app.dsp.reference_loader import load_reference_session, load_reference_trace_csv
from app.dsp.types import FrequencyTrace
from app.schemas import (
    EditsConfig, EditResult, ExtractionConfig, ExtractionResult, FinalResult,
    MatchConfig, MatchResult, QualityReport, ReferenceConfig, ReferenceHealth,
    ReferenceResult, VerdictConfig,
)
from app.schemas.api import DemoScenario, ExamineRequest, SpectrogramView

logger = logging.getLogger(__name__)

# --- guarded engine imports (monkeypatchable; None => not merged yet) --------
def _try_import(module: str, name: str):
    try:
        return getattr(__import__(module, fromlist=[name]), name)
    except ImportError:
        return None

extract_enf_array = _try_import("app.dsp.extraction", "extract_enf_array")
process_reference_raw = _try_import("app.dsp.reference_processing", "process_reference_raw")
run_match_search = _try_import("app.matching.search", "run_match_search")
detect_edits = _try_import("app.edits.detector", "detect_edits")
resample_trace_to_step = _try_import("app.dsp.resample", "resample_trace_to_step")
compute_spectrogram_view = _try_import("app.dsp.spectrogram", "compute_spectrogram_view")
decide_verdict = _try_import("app.services.verdict", "decide_verdict")

try:
    from app.core.paths import SAMAY_DATA_ROOT, DATASETS_DIR, RESULTS_DIR
except ImportError:  # pragma: no cover - fallback until B0 paths merged
    SAMAY_DATA_ROOT = Path(os.environ.get("SAMAY_DATA_ROOT", "data")).resolve()
    DATASETS_DIR = SAMAY_DATA_ROOT / "datasets"
    RESULTS_DIR = DATASETS_DIR / "results"
try:
    from app.core.config import ALGORITHM_VERSION
except ImportError:  # pragma: no cover
    ALGORITHM_VERSION = "0.1.0"

MIN_FUSED_VALID_FRACTION = 0.5  # documented choice; see Assumptions
_MAX_CURVE_POINTS = 2000
_MAX_SERIES_POINTS = 4000


class EngineError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# --- path safety -------------------------------------------------------------
def resolve_data_path(raw: str) -> Path:
    """Resolve inside SAMAY_DATA_ROOT; reject traversal and symlink escapes."""
    root = Path(SAMAY_DATA_ROOT).resolve()
    p = Path(raw)
    if ".." in p.parts:
        raise EngineError("PATH_NOT_ALLOWED", "path traversal is not allowed")
    resolved = (p if p.is_absolute() else root / p).resolve()
    if not resolved.is_relative_to(root):
        raise EngineError("PATH_NOT_ALLOWED", "path resolves outside the data root")
    return resolved


# --- config handling ---------------------------------------------------------
def _apply_overrides(model_cls, overrides: dict[str, Any] | None):
    try:
        return model_cls(**{**model_cls().model_dump(), **(overrides or {})})
    except ValidationError as exc:
        raise EngineError("INVALID_CONFIG", f"{model_cls.__name__}: {exc.errors(include_url=False)}") from exc


def build_configs(req: ExamineRequest) -> dict[str, Any]:
    return {
        "extraction": _apply_overrides(ExtractionConfig, req.extraction),
        "reference": _apply_overrides(ReferenceConfig, req.reference),
        "match": _apply_overrides(MatchConfig, req.match),
        "edits": _apply_overrides(EditsConfig, req.edits),
        "verdict": _apply_overrides(VerdictConfig, req.verdict),
    }


def config_hash(cfg: BaseModel) -> str:
    return hashlib.sha256(json.dumps(cfg.model_dump(mode="json"), sort_keys=True, default=str).encode()).hexdigest()


# --- generic dataclass/dict -> contract-model conversion ---------------------
def _filter_fields(model_cls, data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k in model_cls.model_fields}


def _as_model(model_cls, obj):
    if isinstance(obj, model_cls):
        return obj
    if isinstance(obj, BaseModel):
        return model_cls.model_validate(obj.model_dump(mode="json"))
    if is_dataclass(obj):
        return model_cls.model_validate(_filter_fields(model_cls, asdict(obj)))
    if isinstance(obj, dict):
        return model_cls.model_validate(_filter_fields(model_cls, obj))
    attrs = {k: getattr(obj, k) for k in model_cls.model_fields if hasattr(obj, k)}
    return model_cls.model_validate(attrs)


def _call(fn, *args, **kwargs):
    if fn is None:
        raise EngineError("INTERNAL_ERROR", "engine not available (module not merged)")
    try:
        return fn(*args, **kwargs)
    except EngineError:
        raise
    except FileNotFoundError as exc:
        raise EngineError("DECODE_FAILURE", str(exc)) from exc
    except ValueError as exc:
        raise EngineError("INVALID_INPUT", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - never crash the job
        logger.exception("engine call failed")
        raise EngineError("INTERNAL_ERROR", "internal engine error") from exc


def _read_audio_mono(path: Path) -> tuple[np.ndarray, float]:
    try:
        data, fs = sf.read(str(path), dtype="float64", always_2d=True)
    except Exception as exc:  # noqa: BLE001 - decode problems are DECODE_FAILURE
        raise EngineError("DECODE_FAILURE", f"cannot decode audio: {exc}") from exc
    return data.mean(axis=1), float(fs)


def _trace_to_engine(tm: Any) -> FrequencyTrace:
    d = tm.model_dump() if isinstance(tm, BaseModel) else dict(tm)
    d = _filter_fields(FrequencyTrace, d)
    for k in ("t_s", "freq_hz", "sigma_hz", "quality", "valid", "snr_db"):
        if d.get(k) is not None:
            d[k] = np.asarray(d[k], dtype=bool if k == "valid" else np.float64)
    return FrequencyTrace(**d)


def _trace_to_model(trace: Any) -> Any:
    from app.schemas import TraceModel
    if isinstance(trace, BaseModel):
        return _as_model(TraceModel, trace)
    d = {k: getattr(trace, k) for k in TraceModel.model_fields if hasattr(trace, k)}
    for k, v in list(d.items()):
        if isinstance(v, np.ndarray):
            d[k] = [None if isinstance(x, float) and not math.isfinite(x) else x for x in v.tolist()]
    return TraceModel.model_validate(_filter_fields(TraceModel, d))


# --- CONTRACT §3 service functions -------------------------------------------
def extract_enf(audio_path: str | Path, cfg: ExtractionConfig, *, data_kind: str = "measured") -> ExtractionResult:
    path = resolve_data_path(str(audio_path))
    samples, fs = _read_audio_mono(path)
    return _call(extract_enf_array, samples, fs, cfg, t0_utc=None, data_kind=data_kind)


def assess_signal_quality(audio_path: str | Path, cfg: ExtractionConfig) -> QualityReport:
    return extract_enf(audio_path, cfg).quality


# small thread-safe LRU for processed references
_REF_CACHE: "OrderedDict[tuple, ReferenceResult]" = OrderedDict()
_REF_CACHE_LOCK = threading.Lock()
_REF_CACHE_MAX = 8


def _reference_cache_key(source: Path, cfg: ReferenceConfig) -> tuple:
    stat_target = source / "manifest.json" if source.is_dir() else source
    st = stat_target.stat()
    return (str(source), st.st_mtime_ns, st.st_size, config_hash(cfg))


def _write_reference_cache(session_id: str, ref: ReferenceResult) -> None:
    from app.services.result_store import _validate
    _validate(session_id, "reference")  # reuse id regex for path safety
    out_dir = Path(DATASETS_DIR) / "results" / "_reference"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{session_id}.json"
    with tempfile.NamedTemporaryFile("w", dir=out_dir, suffix=".tmp", delete=False, encoding="utf-8") as fh:
        tmp = fh.name
        fh.write(ref.model_dump_json())
    os.replace(tmp, path)


def process_reference(reference_source: str | Path, cfg: ReferenceConfig, *, session_id: str | None = None) -> ReferenceResult:
    source = resolve_data_path(str(reference_source))
    key = _reference_cache_key(source, cfg)
    with _REF_CACHE_LOCK:
        if key in _REF_CACHE:
            _REF_CACHE.move_to_end(key)
            return _REF_CACHE[key]
    step = float(getattr(cfg, "step_s", 1.0))
    if source.is_dir():
        session = _call(load_reference_session, source)
        eng = _call(process_reference_raw, session, cfg)
        synthetic = session.data_kind == "synthetic" or session.manifest.get("data_kind") == "synthetic"
        health_src = getattr(eng, "health", None)
        if health_src is not None:
            hd = asdict(health_src) if is_dataclass(health_src) else dict(health_src)
            health = ReferenceHealth.model_validate(_filter_fields(ReferenceHealth, hd))
        else:
            health = ReferenceHealth.model_validate(_filter_fields(ReferenceHealth, {"passed": True, "warnings": []}))
        ref = ReferenceResult.model_validate(_filter_fields(ReferenceResult, {
            "session_id": session.session_id,
            "source_kind": "synthetic" if synthetic else "measured_raw",
            "trace": _trace_to_model(getattr(eng, "trace", None) or getattr(eng, "trace_a")),
            "trace_estimator_b": _trace_to_model(eng.trace_b) if getattr(eng, "trace_b", None) is not None else None,
            "health": health,
            "data_kind": session.data_kind,
            "meta": {"load_warnings": session.load_warnings},
        }))
    else:
        trace = _call(load_reference_trace_csv, source, step_s=step, session_id=session_id)
        synthetic = trace.data_kind == "synthetic" or "synthetic" in source.parts
        warns = list(trace.meta.get("warnings", []))
        health = ReferenceHealth.model_validate(_filter_fields(ReferenceHealth, {"passed": not warns, "warnings": warns}))
        ref = ReferenceResult.model_validate(_filter_fields(ReferenceResult, {
            "session_id": session_id or trace.meta.get("session_id") or source.stem,
            "source_kind": "synthetic" if synthetic else "prerecorded_trace",
            "trace": _trace_to_model(trace),
            "trace_estimator_b": None,
            "health": health,
            "data_kind": trace.data_kind,
            "meta": trace.meta,
        }))
    _write_reference_cache(ref.session_id, ref)
    with _REF_CACHE_LOCK:
        _REF_CACHE[key] = ref
        _REF_CACHE.move_to_end(key)
        while len(_REF_CACHE) > _REF_CACHE_MAX:
            _REF_CACHE.popitem(last=False)
    return ref


def select_match_trace(extraction: ExtractionResult) -> tuple[FrequencyTrace, str]:
    """Fused trace if valid_fraction >= threshold, else best harmonic by median SNR."""
    fused = getattr(extraction, "fused", None)
    if fused is not None:
        valid = np.asarray(fused.valid, dtype=bool)
        vf = float(valid.mean()) if valid.size else 0.0
        if vf >= MIN_FUSED_VALID_FRACTION:
            return _trace_to_engine(fused), f"match trace: fused (valid_fraction={vf:.3f})"
    harmonics = getattr(extraction, "harmonics", None) or getattr(extraction, "traces", [])
    if isinstance(harmonics, dict):
        harmonics = list(harmonics.values())
    best, best_snr = None, -np.inf
    for tm in harmonics:
        valid = np.asarray(tm.valid, dtype=bool)
        if not valid.any():
            continue
        snr = np.asarray(tm.snr_db, dtype=np.float64) if getattr(tm, "snr_db", None) is not None else np.array([])
        med = float(np.nanmedian(snr[valid])) if snr.size else -np.inf
        if med > best_snr:
            best, best_snr = tm, med
    if best is None:
        raise EngineError("INVALID_INPUT", "no usable harmonic trace for matching")
    return _trace_to_engine(best), f"match trace: harmonic {best.harmonic} (median SNR {best_snr:.1f} dB; fused below threshold)"


def _resample_if_needed(trace: FrequencyTrace, step_s: float) -> FrequencyTrace:
    if abs(trace.step_s - step_s) < 1e-9:
        return trace
    return _call(resample_trace_to_step, trace, step_s)


def _decimate_curve(lags: np.ndarray, rho: np.ndarray, max_points: int) -> tuple[list[float], list[float]]:
    """Max-|rho| per bucket so peaks survive."""
    n = lags.size
    if n <= max_points:
        return lags.tolist(), rho.tolist()
    keep = [int(b[np.argmax(np.abs(rho[b]))]) for b in np.array_split(np.arange(n), max_points)]
    return lags[keep].tolist(), rho[keep].tolist()


def _match_to_model(eng: Any) -> MatchResult:
    from app.schemas import CorrelationCurve, MatchCandidate
    curve = getattr(eng, "correlation_curve", None)
    curve_model = None
    if curve is not None:
        lags, rho = (curve if isinstance(curve, tuple) else (curve.lags_s, curve.rho))
        lags, rho = _decimate_curve(np.asarray(lags, dtype=np.float64), np.asarray(rho, dtype=np.float64), _MAX_CURVE_POINTS)
        curve_model = CorrelationCurve(lags_s=lags, rho=rho)
    cands = []
    for i, c in enumerate(getattr(eng, "candidates", []) or []):
        cd = c if isinstance(c, dict) else {k: getattr(c, k) for k in ("rank", "lag_s", "rho", "p_value") if hasattr(c, k)}
        cd.setdefault("rank", i + 1)
        if cd["rank"] == 1 and cd.get("p_value") is None:
            cd["p_value"] = getattr(eng, "p_value", None)
        cands.append(MatchCandidate.model_validate(_filter_fields(MatchCandidate, cd)))
    null = np.asarray(getattr(eng, "null_scores", []) or [], dtype=np.float64).ravel()
    data = {
        "lag_s": getattr(eng, "lag_s", None), "rho": getattr(eng, "rho", None),
        "p_value": getattr(eng, "p_value", None), "ambiguous": bool(getattr(eng, "ambiguous", False)),
        "accepted": bool(getattr(eng, "accepted", False)), "candidates": cands,
        "correlation_curve": curve_model,
        "null_scores": [float(v) for v in null if np.isfinite(v)],
        "n_overlap": int(getattr(eng, "n_overlap", 0)),
        "limitations": list(getattr(eng, "limitations", []) or []),
    }
    return MatchResult.model_validate(_filter_fields(MatchResult, data))


def evaluate_match(audio_trace: FrequencyTrace, reference_trace: FrequencyTrace, cfg: MatchConfig,
                   *, claimed_interval_utc=None) -> MatchResult:
    a = _resample_if_needed(audio_trace, float(cfg.step_s))
    r = _resample_if_needed(reference_trace, float(cfg.step_s))
    eng = _call(run_match_search, a, r, cfg, claimed_interval_utc=claimed_interval_utc)
    return _match_to_model(eng)


def _edit_to_model(eng: Any) -> EditResult:
    from app.schemas import EditEvent, EditSeries
    events = [_as_model(EditEvent, e) for e in (getattr(eng, "events", []) or [])]
    series_model = None
    s = getattr(eng, "series", None)
    if s is not None:
        t = np.asarray(s.t_s, dtype=np.float64)
        score = np.asarray(s.score, dtype=np.float64)
        if t.size > _MAX_SERIES_POINTS:
            idx = np.linspace(0, t.size - 1, _MAX_SERIES_POINTS).astype(int)
            t, score = t[idx], score[idx]
        series_model = EditSeries.model_validate(_filter_fields(EditSeries, {"t_s": t.tolist(), "score": score.tolist()}))
    data = {"events": events, "series": series_model, "limitations": list(getattr(eng, "limitations", []) or [])}
    return EditResult.model_validate(_filter_fields(EditResult, data))


def detect_edit_events(audio_trace: FrequencyTrace, reference_trace: FrequencyTrace,
                       match: MatchResult, cfg: EditsConfig) -> EditResult:
    eng = _call(detect_edits, audio_trace, reference_trace, match, cfg)
    return _edit_to_model(eng)


def decide(*, quality, reference, match, edits, cfg: VerdictConfig,
           config_hashes: dict[str, str], limitations: list[str]) -> FinalResult:
    return _call(decide_verdict, quality=quality, reference=reference, match=match, edits=edits,
                 cfg=cfg, config_hashes=config_hashes, limitations=limitations)


def _make_failure_final(code: str, message: str, hashes: dict[str, str], analysis_id: str) -> FinalResult:
    data = {
        "analysis_id": analysis_id, "status": "TECHNICAL_FAILURE", "state": "REPORT_READY",
        "summary": f"Technical failure ({code}).", "failure_code": code,
        "limitations": [f"{code}: {message}"], "config_hashes": hashes,
        "algorithm_version": ALGORITHM_VERSION, "created_utc": datetime.now(timezone.utc),
    }
    return FinalResult.model_validate(_filter_fields(FinalResult, data))


def run_examination(req: ExamineRequest, store, analysis_id: str,
                    progress: Callable[[str, float, str | None], None] | None = None) -> FinalResult:
    """Full pipeline with quality gate; saves every artifact as soon as it exists."""
    def report(stage: str, frac: float, msg: str | None = None) -> None:
        if progress is not None:
            progress(stage, frac, msg)

    hashes: dict[str, str] = {}
    store.save(analysis_id, "request", req)
    try:
        cfgs = build_configs(req)
        hashes = {k: config_hash(c) for k, c in cfgs.items()}
        resolve_data_path(req.audio_path)
        resolve_data_path(req.reference_source)

        report("quality_check", 0.05)
        extraction = extract_enf(req.audio_path, cfgs["extraction"])  # ONE extraction
        quality = extraction.quality
        store.save(analysis_id, "quality", quality)

        report("extraction", 0.35)
        store.save(analysis_id, "extraction", extraction)

        limitations: list[str] = []
        reference = match = edits = None
        if getattr(quality, "quality_class", "usable") != "usable":
            limitations.append("quality gate: signal not usable; reference search and edit analysis skipped")
        else:
            report("reference", 0.5)
            reference = process_reference(req.reference_source, cfgs["reference"])
            store.save(analysis_id, "reference", reference)

            report("reference_search", 0.8)
            audio_trace, note = select_match_trace(extraction)
            limitations.append(note)
            ref_trace = _trace_to_engine(reference.trace)
            match = evaluate_match(audio_trace, ref_trace, cfgs["match"],
                                   claimed_interval_utc=req.claimed_interval_utc)
            store.save(analysis_id, "match", match)

            report("edit_review", 0.9)
            edits = detect_edit_events(audio_trace, ref_trace, match, cfgs["edits"])
            store.save(analysis_id, "edits", edits)

        report("verdict", 1.0)
        final = decide(quality=quality, reference=reference, match=match, edits=edits,
                       cfg=cfgs["verdict"], config_hashes=hashes, limitations=limitations)
    except EngineError as exc:
        final = _make_failure_final(exc.code, exc.message, hashes, analysis_id)
    except Exception:  # noqa: BLE001
        logger.exception("examination failed")
        final = _make_failure_final("INTERNAL_ERROR", "internal error", hashes, analysis_id)
    store.save(analysis_id, "final", final)
    return final


# --- demo scenarios & spectrogram --------------------------------------------
def list_demo_scenarios(data_root: Path) -> list[DemoScenario]:
    synth = Path(data_root) / "datasets" / "synthetic"
    manifest = synth / "manifest.json"
    if not manifest.is_file():
        return []
    try:
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        entries = entries.get("scenarios", []) if isinstance(entries, dict) else entries
        out: list[DemoScenario] = []
        for e in entries:
            sid = e.get("scenario_id") or e.get("id")
            base = synth / e.get("dir", sid)
            truth = json.loads((base / "truth.json").read_text(encoding="utf-8"))
            audio = base / truth.get("audio_file", "audio.wav")
            ref = base / truth.get("reference_csv", truth.get("reference_session", "reference.csv"))
            ci = truth.get("claimed_interval_utc")
            out.append(DemoScenario(
                scenario_id=sid, title=e.get("title", truth.get("title", sid)),
                audio_path=str(audio), reference_source=str(ref),
                claimed_interval_utc=tuple(datetime.fromisoformat(x) for x in ci) if ci else None,
                data_kind="synthetic",
                expected_status_hint=truth.get("expected_status") or e.get("expected_status_hint"),
            ))
        return out
    except (OSError, ValueError, KeyError, TypeError):
        logger.exception("demo manifest unreadable")
        return []


def spectrogram_view(req_or_path: ExamineRequest | str | Path, harmonic: int, cfg) -> SpectrogramView:
    raw = req_or_path.audio_path if isinstance(req_or_path, ExamineRequest) else str(req_or_path)
    samples, fs = _read_audio_mono(resolve_data_path(raw))
    freqs, times, mag = _call(compute_spectrogram_view, samples, fs, cfg, harmonic=harmonic)
    mag_db = [[None if not math.isfinite(float(v)) else float(v) for v in row] for row in np.asarray(mag)]
    return SpectrogramView(freqs_hz=np.asarray(freqs).tolist(), times_s=np.asarray(times).tolist(),
                           mag_db=mag_db, harmonic=int(harmonic), data_kind="measured")
