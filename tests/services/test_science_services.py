"""B5 service tests with fake engines (monkeypatched). Deterministic, no network."""
from __future__ import annotations

import types as _types
import typing as _t
from datetime import datetime, timezone
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile as sf
from annotated_types import Ge, Gt
from pydantic import BaseModel

from app.dsp.types import FrequencyTrace
from app.schemas import (
    EditResult, ExtractionResult, FinalResult, MatchResult, QualityReport, ReferenceResult,
)
from app.schemas.api import ExamineRequest
from app.services import science_services as ss
from app.services.result_store import InMemoryResultStore


# --- contract-model factory (same as test_jobs; duplicated to avoid cross-dir imports)
def _mk(model_cls, **over):
    data = dict(over)
    for name, f in model_cls.model_fields.items():
        if name in data or not f.is_required():
            continue
        data[name] = _fill(name, f)
    return model_cls.model_validate(data)


def _fill(name, f):
    ann, args, origin = f.annotation, _t.get_args(f.annotation), _t.get_origin(f.annotation)
    if origin in (_t.Union, _types.UnionType):
        if type(None) in args:
            return None
        ann = args[0]; args = _t.get_args(ann); origin = _t.get_origin(ann)
    if origin is _t.Literal:
        return args[0]
    if isinstance(ann, type) and issubclass(ann, BaseModel):
        return _mk(ann)
    if origin in (list, set, frozenset):
        return []
    if origin is tuple:
        return ()
    if origin is dict:
        return {}
    if ann is datetime:
        return datetime.now(timezone.utc)
    if ann is bool:
        return False
    if ann in (int, float):
        v = 0 if ann is int else 0.0
        for m in f.metadata:
            if isinstance(m, Gt):
                v = m.gt + (1 if ann is int else 0.5)
            elif isinstance(m, Ge):
                v = m.ge
        return v
    if ann is str:
        return "AN-00000001" if name == "analysis_id" else "x"
    return None


def _ftrace(n: int = 10, step: float = 1.0) -> FrequencyTrace:
    return FrequencyTrace(
        kind="audio", t_s=np.arange(n) * step + 0.5, freq_hz=np.full(n, 50.0),
        sigma_hz=np.full(n, np.nan), quality=np.ones(n), valid=np.ones(n, dtype=bool),
        step_s=step, t0_utc=None, harmonic=1, data_kind="measured", meta={},
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "SAMAY_DATA_ROOT", tmp_path)
    monkeypatch.setattr(ss, "DATASETS_DIR", tmp_path / "datasets")
    ss._REF_CACHE.clear()
    sf.write(tmp_path / "audio.wav", np.zeros(1600, dtype=np.float64), 8000)
    (tmp_path / "ref.csv").write_text(
        "timestamp_utc,frequency_hz\n2026-11-10T10:00:00Z,50.0\n", encoding="utf-8")
    return tmp_path


def _req(env) -> ExamineRequest:
    return ExamineRequest(audio_path=str(env / "audio.wav"), reference_source=str(env / "ref.csv"))


def _patch_full_path(monkeypatch, *, quality_class="usable", extract_mock=None):
    ext = _mk(ExtractionResult, quality=_mk(QualityReport, quality_class=quality_class))
    stub = extract_mock or Mock(return_value=ext)
    monkeypatch.setattr(ss, "extract_enf_array", stub)
    monkeypatch.setattr(ss, "select_match_trace", lambda ex: (_ftrace(), "match trace: stub"))
    monkeypatch.setattr(ss, "process_reference", Mock(return_value=_mk(ReferenceResult)))
    monkeypatch.setattr(ss, "evaluate_match", Mock(return_value=_mk(MatchResult)))
    monkeypatch.setattr(ss, "detect_edit_events", Mock(return_value=_mk(EditResult)))
    monkeypatch.setattr(ss, "decide_verdict",
                        lambda **k: _mk(FinalResult, status="CONSISTENT" if quality_class == "usable" else "INCONCLUSIVE"))
    return stub


def test_full_path_saves_all_artifacts_and_reuses_one_extraction(env, monkeypatch):
    stub = _patch_full_path(monkeypatch)
    store = InMemoryResultStore()
    stages: list[tuple[str, float]] = []
    final = ss.run_examination(_req(env), store, "AN-00000001",
                               progress=lambda s, f, m: stages.append((s, f)))
    assert final.status == "CONSISTENT"
    assert stub.call_count == 1  # ONE extraction for quality + extraction
    for name in ("request", "quality", "extraction", "reference", "match", "edits", "final"):
        assert store.exists("AN-00000001", name), name
    assert [s for s, _ in stages] == [
        "quality_check", "extraction", "reference", "reference_search", "edit_review", "verdict"]
    assert stages[-1][1] == 1.0


def test_quality_gate_short_circuits(env, monkeypatch):
    _patch_full_path(monkeypatch, quality_class="unusable")
    ref_mock, match_mock = Mock(), Mock()
    monkeypatch.setattr(ss, "process_reference", ref_mock)
    monkeypatch.setattr(ss, "run_match_search", match_mock)
    store = InMemoryResultStore()
    final = ss.run_examination(_req(env), store, "AN-00000002")
    assert final.status == "INCONCLUSIVE"
    ref_mock.assert_not_called()
    match_mock.assert_not_called()
    assert store.exists("AN-00000002", "quality")
    assert store.exists("AN-00000002", "final")
    for name in ("reference", "match", "edits"):
        assert not store.exists("AN-00000002", name)


def test_engine_valueerror_becomes_technical_failure(env, monkeypatch):
    _patch_full_path(monkeypatch, extract_mock=Mock(side_effect=ValueError("bad input")))
    store = InMemoryResultStore()
    final = ss.run_examination(_req(env), store, "AN-00000003")
    assert final.status == "TECHNICAL_FAILURE"
    assert store.exists("AN-00000003", "final")
    assert not store.exists("AN-00000003", "match")


def test_partial_artifacts_saved_when_match_fails(env, monkeypatch):
    _patch_full_path(monkeypatch)
    monkeypatch.setattr(ss, "evaluate_match", Mock(side_effect=ValueError("no overlap")))
    store = InMemoryResultStore()
    final = ss.run_examination(_req(env), store, "AN-00000004")
    assert final.status == "TECHNICAL_FAILURE"
    for name in ("quality", "extraction", "reference", "final"):
        assert store.exists("AN-00000004", name)
    assert not store.exists("AN-00000004", "match")


def test_decimation_preserves_max_peak():
    lags = np.arange(10_000, dtype=np.float64)
    rng = np.random.default_rng(1)
    rho = rng.uniform(-0.2, 0.2, 10_000)
    rho[7123] = 0.99  # sharp peak must survive bucket decimation
    dl, dr = ss._decimate_curve(lags, rho, 2000)
    assert len(dl) == len(dr) <= 2000
    assert max(dr) == pytest.approx(0.99)
    assert 7123.0 in dl


def test_path_safety(env):
    assert ss.resolve_data_path(str(env / "audio.wav")) == (env / "audio.wav").resolve()
    with pytest.raises(ss.EngineError) as exc:
        ss.resolve_data_path("../outside.wav")
    assert exc.value.code == "PATH_NOT_ALLOWED"
    with pytest.raises(ss.EngineError):
        ss.resolve_data_path("/etc/passwd")
