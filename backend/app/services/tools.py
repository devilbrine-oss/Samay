"""Typed, allow-listed tools for the examiner (and Engineer 01's future agent).

Each tool is a deterministic wrapper over one service function. ``call_tool`` is
the only entry point an automated caller should use: it rejects unknown names,
validates arguments (``extra="forbid"``), refuses path-like ids, enforces a
timeout, audits the call and never leaks a stack trace.

Tools never decide a verdict. Only ``app.services.verdict.decide_verdict`` (via
``science_services.decide``) produces a status.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.ids import is_valid_analysis_id, is_valid_evidence_id, is_valid_session_id
from app.core.paths import reference_dir
from app.schemas.platform import AuditEvent
from app.schemas.science import EditResult, ExtractionResult, MatchResult, QualityResult

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 60.0
_PATHLIKE = re.compile(r"[\\/]|\.\.|^[A-Za-z]:")


class ToolError(Exception):
    """A tool failed in a way the caller may report (no stack trace leaves this module)."""

    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- input models
class InspectAudioInput(_Input):
    evidence_id: str


class CalculateSha256Input(_Input):
    evidence_id: str


class AssessQualityInput(_Input):
    analysis_id: str
    evidence_id: str
    extraction_overrides: Optional[dict[str, Any]] = None


class ExtractEnfInput(_Input):
    analysis_id: str
    evidence_id: str
    extraction_overrides: Optional[dict[str, Any]] = None


class SearchReferenceInput(_Input):
    analysis_id: str
    reference_source: str
    match_overrides: Optional[dict[str, Any]] = None
    claimed_interval_utc: Optional[tuple[datetime, datetime]] = None


class AnalysisOnlyInput(_Input):
    analysis_id: str


class GenerateReportInput(_Input):
    analysis_id: str
    lang: str = "en"


@dataclass
class ToolSpec:
    name: str
    description: str
    input_model: type[_Input]
    fn: Callable[..., Any]


@dataclass
class ToolContext:
    """Everything a tool may touch. Injected, never global."""

    store: Any
    db: Any = None
    evidence_service: Any = None
    report_hook: Optional[Callable[[str], Any]] = None
    audit_actor: str = "tool"
    extra: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- helpers
def _audit(ctx: ToolContext, name: str, arguments: dict[str, Any], ok: bool,
           details: Optional[dict[str, Any]] = None) -> None:
    if ctx.db is None:
        return
    from app.database import repositories as repo

    object_id = str(arguments.get("analysis_id") or arguments.get("evidence_id") or "tool")
    try:
        with ctx.db.session() as session:
            repo.append_audit(session, AuditEvent(
                event_utc=datetime.now(timezone.utc), actor=f"{ctx.audit_actor}:{name}",
                action="tool.call", object_type="tool", object_id=object_id,
                details={"tool": name, "ok": ok, "arguments": sorted(arguments), **(details or {})},
            ))
    except Exception:  # noqa: BLE001 - auditing must never break a tool call
        logger.warning("could not audit tool %s", name, exc_info=True)


def _validate_ids(arguments: dict[str, Any]) -> None:
    for key, value in arguments.items():
        if not isinstance(value, str):
            continue
        if key.endswith("_id"):
            if _PATHLIKE.search(value):
                raise ToolError("INVALID_ID", f"{key} must be an id, not a path")
            if key == "evidence_id" and not is_valid_evidence_id(value):
                raise ToolError("INVALID_ID", f"invalid evidence id {value!r}")
            if key == "analysis_id" and not is_valid_analysis_id(value):
                raise ToolError("INVALID_ID", f"invalid analysis id {value!r}")
            if key == "session_id" and not is_valid_session_id(value):
                raise ToolError("INVALID_ID", f"invalid session id {value!r}")


def _resolve_reference(ctx: ToolContext, reference_source: str) -> str:
    """Accept a session id, a session directory or a CSV — always inside the data root."""
    from app.services import science_services as ss

    raw = str(reference_source).strip()
    if not raw:
        raise ToolError("INVALID_INPUT", "reference_source is empty")
    if is_valid_session_id(raw) and _PATHLIKE.search(raw) is None:
        candidate = reference_dir() / raw
        if candidate.is_dir():
            return str(candidate)
        raise ToolError("REFERENCE_MISSING", f"no reference session {raw!r} under the data root")
    try:
        path = ss.resolve_data_path(raw)
    except ss.EngineError as exc:
        raise ToolError("PATH_NOT_ALLOWED", exc.message) from exc
    if not path.exists():
        raise ToolError("REFERENCE_MISSING", "reference source does not exist inside the data root")
    return str(path)


def _extraction_cfg(overrides: Optional[dict[str, Any]]):
    from pydantic import ValidationError as PydValidationError

    from app.physics.config import ExtractionConfig

    try:
        return ExtractionConfig(**{**ExtractionConfig().model_dump(), **(overrides or {})})
    except PydValidationError as exc:
        raise ToolError("INVALID_CONFIG", f"ExtractionConfig: {exc.error_count()} invalid field(s)") from exc


def _load_artifact(ctx: ToolContext, analysis_id: str, name: str, model_cls):
    from app.services.result_store import ResultNotFound

    try:
        return ctx.store.load(analysis_id, name, model_cls)
    except ResultNotFound as exc:
        raise ToolError("RESULT_NOT_FOUND", f"{name} is not available for {analysis_id}") from exc


def _evidence_manifest(ctx: ToolContext, evidence_id: str):
    if ctx.evidence_service is None:
        raise ToolError("EVIDENCE_UNAVAILABLE", "no evidence service is configured")
    try:
        return ctx.evidence_service.get(evidence_id)
    except Exception as exc:  # noqa: BLE001 - EvidenceError and friends
        code = getattr(exc, "code", None)
        message = getattr(exc, "message", None)
        if not isinstance(code, str) or not isinstance(message, str):
            # Never forward an arbitrary exception's text: it may contain paths.
            raise ToolError("EVIDENCE_NOT_FOUND", f"unknown evidence {evidence_id}") from exc
        raise ToolError(code, message) from exc


# --------------------------------------------------------------------------- tools
def inspect_audio(ctx: ToolContext, evidence_id: str) -> dict:
    """Probe metadata + manifest fields for one evidence record (no decode of the audio)."""
    manifest = _evidence_manifest(ctx, evidence_id)
    return {
        "evidence_id": manifest.evidence_id,
        "original_filename": manifest.original_filename,
        "size_bytes": manifest.size_bytes,
        "sha256": manifest.sha256,
        "codec": manifest.codec,
        "sample_rate_hz": manifest.sample_rate_hz,
        "n_channels": manifest.n_channels,
        "duration_s": manifest.duration_s,
        "bit_depth": manifest.bit_depth,
        "data_kind": manifest.data_kind,
        "recording_start_utc": manifest.recording_start_utc.isoformat() if manifest.recording_start_utc else None,
        "clock_uncertainty_ms": manifest.clock_uncertainty_ms,
        "status": manifest.status,
        "consent_recorded": manifest.consent_recorded,
    }


def calculate_sha256(ctx: ToolContext, evidence_id: str) -> dict:
    """Re-hash the *original* file and compare it with the manifest (evidence integrity)."""
    manifest = _evidence_manifest(ctx, evidence_id)
    if ctx.evidence_service is None:
        raise ToolError("EVIDENCE_UNAVAILABLE", "no evidence service is configured")
    result = ctx.evidence_service.verify(evidence_id)
    return {
        "sha256": result["sha256_actual"],
        "size_bytes": manifest.size_bytes,
        "matches_manifest": bool(result["ok"]),
    }


def assess_signal_quality(ctx: ToolContext, analysis_id: str, evidence_id: str,
                          extraction_overrides: Optional[dict[str, Any]] = None) -> QualityResult:
    """Assess (and store) the deterministic quality of the evidence's working copy."""
    from app.services import science_services as ss

    if ctx.evidence_service is None:
        raise ToolError("EVIDENCE_UNAVAILABLE", "no evidence service is configured")
    cfg = _extraction_cfg(extraction_overrides)
    audio = ctx.evidence_service.audio_path(evidence_id)
    quality = ss.assess_signal_quality(audio, cfg, evidence_id=evidence_id)
    ctx.store.save(analysis_id, "quality", quality)
    return quality


def extract_enf(ctx: ToolContext, analysis_id: str, evidence_id: str,
                extraction_overrides: Optional[dict[str, Any]] = None) -> ExtractionResult:
    """Extract the harmonic traces and the fused fundamental-equivalent trace."""
    from app.services import science_services as ss

    if ctx.evidence_service is None:
        raise ToolError("EVIDENCE_UNAVAILABLE", "no evidence service is configured")
    cfg = _extraction_cfg(extraction_overrides)
    audio = ctx.evidence_service.audio_path(evidence_id)
    extraction = ss.extract_enf(audio, cfg, evidence_id=evidence_id, analysis_id=analysis_id)
    ctx.store.save(analysis_id, "extraction", extraction)
    return extraction


def search_reference_database(ctx: ToolContext, analysis_id: str, reference_source: str,
                              match_overrides: Optional[dict[str, Any]] = None,
                              claimed_interval_utc=None) -> MatchResult:
    """Process the reference and search it for the audio trace (same full search as the pipeline)."""
    from app.physics.config import MatchConfig, ReferenceConfig
    from app.services import science_services as ss

    extraction = _load_artifact(ctx, analysis_id, "extraction", ExtractionResult)
    source = _resolve_reference(ctx, reference_source)
    try:
        cfg = MatchConfig(**{**MatchConfig().model_dump(), **(match_overrides or {})})
    except Exception as exc:  # noqa: BLE001 - pydantic ValidationError
        raise ToolError("INVALID_CONFIG", f"MatchConfig: {exc}") from exc
    reference = ss.process_reference(source, ReferenceConfig())
    ctx.store.save(analysis_id, "reference", reference)
    match = ss.evaluate_match(extraction, reference, cfg, claimed_interval_utc, analysis_id)
    ctx.store.save(analysis_id, "match", match)
    return match


def evaluate_match(ctx: ToolContext, analysis_id: str) -> dict:
    """Summarise the **stored** match result. Never recomputes anything."""
    match = _load_artifact(ctx, analysis_id, "match", MatchResult)
    return {
        "searched": match.searched,
        "empirical_p_value": match.empirical_p_value,
        "null_replicates": match.null_replicates,
        "null_method": match.null_method,
        "best_correlation": match.best_correlation,
        "secondary_correlation": match.secondary_correlation,
        "candidate_interval_utc": (
            None if match.candidate_interval_utc is None
            else [match.candidate_interval_utc[0].isoformat(), match.candidate_interval_utc[1].isoformat()]
        ),
        "timestamp_uncertainty_ms": match.timestamp_uncertainty_ms,
        "uncertainty_status": match.uncertainty_status,
        "reason_codes": list(match.reason_codes),
        "limitations": list(match.limitations),
        "p_value_unavailable_reason": match.p_value_unavailable_reason,
    }


def detect_edit_events(ctx: ToolContext, analysis_id: str) -> EditResult:
    """Run the edit detectors on the stored extraction and save the result."""
    from app.physics.config import EditConfig
    from app.services import science_services as ss

    extraction = _load_artifact(ctx, analysis_id, "extraction", ExtractionResult)
    edits = ss.detect_edit_events(extraction, EditConfig(), analysis_id=analysis_id)
    ctx.store.save(analysis_id, "edits", edits)
    return edits


def generate_report(ctx: ToolContext, analysis_id: str, lang: str = "en") -> dict:
    """Delegate to the injected deterministic report hook."""
    if ctx.report_hook is None:
        raise ToolError("REPORT_UNAVAILABLE", "no report generator is configured")
    if lang not in ("en", "ne"):
        raise ToolError("INVALID_REQUEST", "lang must be 'en' or 'ne'")
    result = ctx.report_hook(analysis_id)
    return {"generated": True, "analysis_id": analysis_id, "detail": str(result) if result else None}


TOOL_REGISTRY: dict[str, ToolSpec] = {
    "inspect_audio": ToolSpec(
        "inspect_audio", "Probe one evidence record (format, duration, manifest fields).",
        InspectAudioInput, inspect_audio),
    "calculate_sha256": ToolSpec(
        "calculate_sha256", "Re-hash the original bytes and compare with the manifest.",
        CalculateSha256Input, calculate_sha256),
    "assess_signal_quality": ToolSpec(
        "assess_signal_quality", "Deterministic signal-quality gate for one evidence record.",
        AssessQualityInput, assess_signal_quality),
    "extract_enf": ToolSpec(
        "extract_enf", "Extract harmonic ENF traces and the fused trace.",
        ExtractEnfInput, extract_enf),
    "search_reference_database": ToolSpec(
        "search_reference_database", "Process the reference and search it for the audio trace.",
        SearchReferenceInput, search_reference_database),
    "evaluate_match": ToolSpec(
        "evaluate_match", "Summarise the stored match result (no recomputation).",
        AnalysisOnlyInput, evaluate_match),
    "detect_edit_events": ToolSpec(
        "detect_edit_events", "Run the edit detectors on the stored extraction.",
        AnalysisOnlyInput, detect_edit_events),
    "generate_report": ToolSpec(
        "generate_report", "Build the deterministic EN/NE report for an analysis.",
        GenerateReportInput, generate_report),
}


def call_tool(name: str, arguments: dict[str, Any], ctx: ToolContext,
              *, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """Validate, run and audit one tool call. Always returns ``{"ok": ...}``, never raises.

    The timeout is enforced with a worker thread: a slow tool is abandoned (its
    thread cannot be killed, so the result is discarded) and the caller gets
    ``TOOL_TIMEOUT``. Tools therefore must be safe to leave running.
    """
    spec = TOOL_REGISTRY.get(name)
    if spec is None:
        return {"ok": False, "error": {"code": "UNKNOWN_TOOL", "message": f"unknown tool {name!r}"}}
    try:
        parsed = spec.input_model.model_validate(arguments or {})
    except ValidationError as exc:
        return {"ok": False, "error": {"code": "INVALID_ARGUMENTS",
                                       "message": f"{name}: {exc.error_count()} invalid argument(s)"}}
    payload = parsed.model_dump()
    try:
        _validate_ids(payload)
    except ToolError as exc:
        _audit(ctx, name, payload, False, {"error": exc.code})
        return {"ok": False, "error": {"code": exc.code, "message": exc.message}}

    outcome: dict[str, Any] = {}

    def _run() -> None:
        try:
            result = spec.fn(ctx, **payload)
            outcome["result"] = result.model_dump(mode="json") if isinstance(result, BaseModel) else result
        except ToolError as exc:
            outcome["error"] = {"code": exc.code, "message": exc.message}
        except Exception as exc:  # noqa: BLE001 - never leak a traceback
            logger.exception("tool %s failed", name)
            outcome["error"] = {"code": "TOOL_ERROR", "message": f"{name} failed ({type(exc).__name__})"}

    thread = threading.Thread(target=_run, daemon=True, name=f"samay-tool-{name}")
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        _audit(ctx, name, payload, False, {"error": "TOOL_TIMEOUT"})
        return {"ok": False, "error": {"code": "TOOL_TIMEOUT",
                                       "message": f"{name} did not finish within {timeout_s:g} s"}}
    if "error" in outcome:
        _audit(ctx, name, payload, False, {"error": outcome["error"]["code"]})
        return {"ok": False, "error": outcome["error"]}
    _audit(ctx, name, payload, True)
    return {"ok": True, "result": outcome.get("result")}
