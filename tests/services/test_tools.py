"""Tools: registry, argument/ID validation, error mapping, timeouts (batch E4-D)."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from app.schemas.platform import EvidenceManifest
from app.schemas.science import FinalResult
from app.services.result_store import InMemoryResultStore
from app.services.tools import TOOL_REGISTRY, ToolContext, call_tool

T0 = datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)
EID = "EV-20261110-100000"
AID = "AN-20261110-100000"


class FakeEvidence:
    def __init__(self, delay_s: float = 0.0) -> None:
        self.delay_s = delay_s
        self.verify_calls = 0

    def get(self, evidence_id: str) -> EvidenceManifest:
        time.sleep(self.delay_s)
        return EvidenceManifest(
            evidence_id=evidence_id, original_filename="deed.wav",
            original_path=f"evidence/{evidence_id}/original.wav",
            working_copy_path=f"evidence/{evidence_id}/working.wav",
            size_bytes=1234, sha256="a" * 64, intake_utc=T0,
            codec="PCM_16", sample_rate_hz=16000.0, n_channels=1, duration_s=30.0,
            recording_start_utc=T0, clock_uncertainty_ms=250.0, consent_recorded=True,
        )

    def verify(self, evidence_id: str) -> dict:
        self.verify_calls += 1
        return {"ok": True, "sha256_expected": "a" * 64, "sha256_actual": "a" * 64,
                "checked_utc": T0}


def _ctx(**kwargs) -> ToolContext:
    return ToolContext(store=InMemoryResultStore(), evidence_service=FakeEvidence(), **kwargs)


def test_registry_exposes_only_documented_tools() -> None:
    assert set(TOOL_REGISTRY) == {
        "inspect_audio", "calculate_sha256", "assess_signal_quality", "extract_enf",
        "search_reference_database", "evaluate_match", "detect_edit_events", "generate_report",
    }
    for spec in TOOL_REGISTRY.values():
        assert spec.description and spec.input_model is not None and callable(spec.fn)


def test_unknown_tool_is_refused() -> None:
    out = call_tool("rm_rf", {}, _ctx())
    assert out["ok"] is False and out["error"]["code"] == "UNKNOWN_TOOL"


def test_extra_arguments_are_refused() -> None:
    out = call_tool("inspect_audio", {"evidence_id": EID, "shell": "rm -rf /"}, _ctx())
    assert out["ok"] is False and out["error"]["code"] == "INVALID_ARGUMENTS"


def test_missing_argument_is_refused() -> None:
    out = call_tool("inspect_audio", {}, _ctx())
    assert out["ok"] is False and out["error"]["code"] == "INVALID_ARGUMENTS"


def test_path_like_analysis_id_is_refused() -> None:
    out = call_tool("evaluate_match", {"analysis_id": "../../etc/passwd"}, _ctx())
    assert out["ok"] is False and out["error"]["code"] == "INVALID_ID"


def test_inspect_audio_returns_manifest_fields() -> None:
    out = call_tool("inspect_audio", {"evidence_id": EID}, _ctx())
    assert out["ok"] is True
    assert out["result"]["codec"] == "PCM_16"
    assert out["result"]["recording_start_utc"].startswith("2026-11-10T10:00:00")


def test_calculate_sha256_reports_a_match() -> None:
    ctx = _ctx()
    out = call_tool("calculate_sha256", {"evidence_id": EID}, ctx)
    assert out["ok"] is True
    assert out["result"]["matches_manifest"] is True
    assert ctx.evidence_service.verify_calls == 1


def test_missing_artifact_is_reported_not_raised() -> None:
    out = call_tool("evaluate_match", {"analysis_id": "AN-20261110-100001"}, _ctx())
    assert out["ok"] is False and out["error"]["code"] == "RESULT_NOT_FOUND"


def test_stored_match_summary_never_recomputes() -> None:
    ctx = _ctx()
    final = FinalResult(analysis_id=AID, evidence_id=EID, status="INCONCLUSIVE",
                        algorithm_version="test-1.0")
    ctx.store.save(AID, "final", final)
    out = call_tool("evaluate_match", {"analysis_id": AID}, ctx)
    assert out["ok"] is False and out["error"]["code"] == "RESULT_NOT_FOUND"  # no match artifact


def test_generate_report_requires_a_hook() -> None:
    out = call_tool("generate_report", {"analysis_id": AID}, _ctx())
    assert out["ok"] is False and out["error"]["code"] == "REPORT_UNAVAILABLE"


def test_generate_report_delegates_to_the_hook() -> None:
    seen: list[str] = []
    ctx = _ctx(report_hook=lambda analysis_id: seen.append(analysis_id) or "manifest.json")
    out = call_tool("generate_report", {"analysis_id": AID}, ctx)
    assert out["ok"] is True and seen == [AID]


def test_tool_timeout_is_enforced() -> None:
    ctx = ToolContext(store=InMemoryResultStore(), evidence_service=FakeEvidence(delay_s=0.5))
    out = call_tool("inspect_audio", {"evidence_id": EID}, ctx, timeout_s=0.05)
    assert out["ok"] is False and out["error"]["code"] == "TOOL_TIMEOUT"


def test_missing_evidence_service_is_reported() -> None:
    out = call_tool("inspect_audio", {"evidence_id": EID}, ToolContext(store=InMemoryResultStore()))
    assert out["ok"] is False and out["error"]["code"] == "EVIDENCE_UNAVAILABLE"


def test_broken_evidence_service_never_leaks_a_traceback() -> None:
    class Boom:
        def get(self, evidence_id: str):
            raise RuntimeError("secret internal detail")

    out = call_tool("inspect_audio", {"evidence_id": EID},
                    ToolContext(store=InMemoryResultStore(), evidence_service=Boom()))
    assert out["ok"] is False
    assert out["error"]["code"] == "EVIDENCE_NOT_FOUND"
    assert "secret internal detail" not in out["error"]["message"]
