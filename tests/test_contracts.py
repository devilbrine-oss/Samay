"""B0 smoke tests: the four verbatim CONTRACT v1.0 modules import and behave.

No algorithms are exercised here — only imports, FrequencyTrace invariants,
JSON round-tripping, config hashing/validation, closed vocabularies, time mapping.
All data is synthetic and deterministic (fixed seeds, fixed t0, no wall-clock).
"""
from __future__ import annotations

import importlib
import json
from dataclasses import replace
from datetime import timedelta
from typing import Any, get_args

import numpy as np
import pytest
from pydantic import ValidationError

from app.dsp.types import FrequencyTrace, TimeMapping, utc
from app.physics.config import (
    ALGORITHM_VERSION,
    ExtractionConfig,
    MatchConfig,
    QualityConfig,
    config_hash,
)
from app.schemas.convert import model_to_trace, trace_to_model
from app.schemas.science import FinalResult, Status, TraceModel

_CONTRACT_MODULES = (
    "app.dsp.types",
    "app.physics.config",
    "app.schemas.science",
    "app.schemas.convert",
)


def _mk(freq: Any, valid: Any, **kwargs: Any) -> FrequencyTrace:
    """Small explicit trace builder (independent of the make_trace fixture)."""
    freq_arr = np.asarray(freq, dtype=np.float64)
    n = int(freq_arr.shape[0])
    fields: dict[str, Any] = {
        "kind": "audio_fused",
        "t_s": np.arange(n, dtype=np.float64),
        "freq_hz": freq_arr,
        "sigma_hz": np.full(n, 0.002, dtype=np.float64),
        "quality": np.full(n, 0.9, dtype=np.float64),
        "valid": np.asarray(valid, dtype=bool),
        "step_s": 1.0,
    }
    fields.update(kwargs)
    return FrequencyTrace(**fields)


def _reject_constant(token: str) -> Any:
    raise AssertionError(f"non-standard JSON constant in payload: {token}")


def test_imports() -> None:
    modules = [importlib.import_module(name) for name in _CONTRACT_MODULES]
    for mod in modules:
        assert mod.__doc__, f"{mod.__name__} lost its contract docstring"
    assert hasattr(modules[0], "FrequencyTrace")
    assert hasattr(modules[0], "TimeMapping")
    assert hasattr(modules[1], "config_hash")
    assert hasattr(modules[2], "FinalResult")
    assert hasattr(modules[3], "trace_to_model")


def test_frequency_trace_invariants() -> None:
    # invalid entries are forced to NaN, valid ones stay finite
    tr = _mk([50.0, 50.01, 50.02, 50.03, 50.04], [True, False, True, False, True])
    assert np.isnan(tr.freq_hz[[1, 3]]).all()
    assert np.isfinite(tr.freq_hz[[0, 2, 4]]).all()
    assert tr.freq_hz.dtype == np.float64
    assert tr.valid.dtype == np.bool_
    assert len(tr) == 5
    assert tr.duration_s == pytest.approx(5.0)
    assert tr.valid_fraction == pytest.approx(0.6)
    np.testing.assert_allclose(tr.deviation_hz()[[0, 2, 4]], [0.0, 0.02, 0.04], atol=1e-12)

    # length mismatches
    with pytest.raises(ValueError, match="must be 1-D with length"):
        _mk([50.0, 50.1, 50.2], [True, True, True], sigma_hz=np.full(2, 0.002))
    with pytest.raises(ValueError, match="must be 1-D with length"):
        _mk([50.0, 50.1, 50.2], [True, True])
    # valid=True with a NaN frequency
    with pytest.raises(ValueError, match="valid=True requires finite freq_hz"):
        _mk([50.0, np.nan], [True, True])
    # bad grid / bad optional array shape
    with pytest.raises(ValueError, match="step_s must be > 0"):
        _mk([50.0], [True], step_s=0.0)
    with pytest.raises(ValueError, match=r"raw_freq_hz must have shape"):
        _mk([50.0, 50.1], [True, True], raw_freq_hz=np.array([100.0]))

    # slice_time keeps every array aligned, including the optional ones
    n = 10
    freq = 50.0 + np.linspace(-0.01, 0.01, n)
    valid = np.ones(n, dtype=bool)
    valid[[3, 7]] = False
    full = _mk(
        freq,
        valid,
        kind="audio_harmonic",
        harmonic=2,
        raw_freq_hz=2.0 * freq,
        snr_db=np.linspace(5.0, 20.0, n),
        t0_utc=utc(2026, 11, 10, 10, 0, 0.0),
        data_kind="synthetic",
        meta={"note": "synthetic smoke trace"},
    )
    window = full.slice_time(2.0, 6.0)  # half-open [2, 6) on window-centre times
    idx = slice(2, 6)
    assert len(window) == 4
    for name in ("t_s", "freq_hz", "sigma_hz", "quality", "valid", "raw_freq_hz", "snr_db"):
        np.testing.assert_array_equal(getattr(window, name), getattr(full, name)[idx])
    assert np.isnan(window.freq_hz[1])  # original index 3 was invalid
    assert window.kind == full.kind
    assert window.harmonic == 2
    assert window.step_s == full.step_s
    assert window.t0_utc == full.t0_utc
    assert window.data_kind == "synthetic"
    assert window.meta == full.meta and window.meta is not full.meta

    # empty slice / empty trace edge cases
    empty = full.slice_time(100.0, 200.0)
    assert len(empty) == 0
    assert empty.valid_fraction == 0.0
    assert empty.duration_s == 0.0
    assert empty.raw_freq_hz is not None and empty.raw_freq_hz.shape == (0,)
    assert empty.snr_db is not None and empty.snr_db.shape == (0,)
    assert full.utc_at(0.0) == full.t0_utc


@pytest.mark.parametrize("with_gaps", [False, True])
def test_trace_roundtrip(make_trace: Any, with_gaps: bool) -> None:
    base = make_trace(n=90, with_gaps=with_gaps)
    tr = replace(
        base,
        raw_freq_hz=2.0 * base.freq_hz,
        snr_db=np.where(base.valid, 12.0, np.nan),
    )

    model = trace_to_model(tr)
    blob = model.model_dump_json()
    assert "NaN" not in blob
    assert "Infinity" not in blob
    payload = json.loads(blob, parse_constant=_reject_constant)

    back = model_to_trace(model)
    for name in ("t_s", "freq_hz", "sigma_hz", "quality", "raw_freq_hz", "snr_db"):
        original = getattr(tr, name)
        restored = getattr(back, name)
        assert restored is not None, name
        np.testing.assert_array_equal(np.isnan(original), np.isnan(restored))
        # assert_array_equal treats NaNs in identical positions as equal
        np.testing.assert_array_equal(original, restored)
    np.testing.assert_array_equal(tr.valid, back.valid)
    assert back.kind == tr.kind
    assert back.harmonic == tr.harmonic
    assert back.step_s == tr.step_s
    assert back.t0_utc == tr.t0_utc
    assert back.data_kind == tr.data_kind == "synthetic"
    assert back.meta == tr.meta

    # JSON null sits exactly at the invalid positions
    for i, ok in enumerate(tr.valid):
        assert (payload["freq_hz"][i] is None) == (not bool(ok))

    # and a full JSON -> model -> internal round-trip is stable too
    again = model_to_trace(TraceModel.model_validate_json(blob))
    np.testing.assert_array_equal(again.freq_hz, back.freq_hz)
    np.testing.assert_array_equal(again.valid, back.valid)


def test_config_hash_stable() -> None:
    h1 = config_hash(ExtractionConfig())
    h2 = config_hash(ExtractionConfig())
    assert h1 == h2
    assert len(h1) == 64 and all(c in "0123456789abcdef" for c in h1)

    assert config_hash(ExtractionConfig(window_s=12.0)) != h1
    assert config_hash(ExtractionConfig(quality=QualityConfig(snr_usable_db=9.0))) != h1

    # order of arguments is part of the hashed payload -> no accidental collision
    assert config_hash(ExtractionConfig(), MatchConfig()) != config_hash(
        MatchConfig(), ExtractionConfig()
    )
    assert config_hash(ExtractionConfig(), MatchConfig()) == config_hash(
        ExtractionConfig(), MatchConfig()
    )


def test_config_extra_forbidden() -> None:
    with pytest.raises(ValidationError):
        ExtractionConfig(not_a_field=1)
    with pytest.raises(ValidationError):
        ExtractionConfig(quality={"snr_usable_db": 8.0, "bogus": 1})
    cfg = ExtractionConfig()
    with pytest.raises(ValidationError):
        cfg.not_a_field = 1  # validate_assignment=True
    cfg.window_s = 8.0
    assert cfg.window_s == 8.0


def test_final_result_minimal() -> None:
    final = FinalResult(
        analysis_id="AN-B0-0001",
        evidence_id="EV-B0-0001",
        status="INCONCLUSIVE",
        algorithm_version=ALGORITHM_VERSION,
    )
    dumped = final.model_dump(mode="json")
    assert dumped["status"] == "INCONCLUSIVE"
    assert dumped["uncertainty_status"] == "uncalibrated"
    assert FinalResult.model_validate(dumped) == final
    assert FinalResult.model_validate_json(final.model_dump_json()) == final

    with pytest.raises(ValidationError):
        FinalResult(
            analysis_id="AN-B0-0001",
            evidence_id="EV-B0-0001",
            status="FAKE",  # outside the closed vocabulary
            algorithm_version=ALGORITHM_VERSION,
        )
    with pytest.raises(ValidationError):
        FinalResult.model_validate({**dumped, "not_a_field": 1})


def test_time_mapping() -> None:
    anchor = utc(2026, 11, 10, 10, 0, 0.0)
    mapping = TimeMapping(
        fs_nominal_hz=2000.0,
        fs_est_hz=2000.0,
        anchor_sample_index=1000,
        anchor_utc=anchor,
        uncertainty_ms=50.0,
        residual_rms_ms=1.0,
        method="nominal_only",
    )
    assert mapping.sample_to_utc(1000) == anchor
    assert mapping.sample_to_utc(5000) == anchor + timedelta(seconds=2)
    assert mapping.sample_to_utc(-3000) == anchor - timedelta(seconds=2)
    # microsecond-exact (integer microseconds, zero rounding error)
    delta = mapping.sample_to_utc(5000) - (anchor + timedelta(seconds=2))
    assert delta == timedelta(0)
    assert mapping.sample_to_utc(1000).tzinfo is not None
    # the utc() helper rounds fractional seconds to whole microseconds
    assert utc(2026, 11, 10, 10, 0, 0.12).microsecond == 120000


def test_vocabulary_closed() -> None:
    expected = {
        "CONSISTENT_WITH_CLAIMED_INTERVAL",
        "INCONSISTENT_WITH_CLAIMED_INTERVAL",
        "EDIT_INDICATORS",
        "INCONCLUSIVE",
        "TECHNICAL_FAILURE",
    }
    values = get_args(Status)
    assert len(values) == 5
    assert set(values) == expected
