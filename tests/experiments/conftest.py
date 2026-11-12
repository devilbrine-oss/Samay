"""Shared fixtures: deterministic fake engine for the B5-Q experiment tests.

IMPORTANT: these fakes verify the *harness bookkeeping* (labels, denominators,
Wilson CIs, caching, artifacts). They say nothing about SAMAY's real detection
performance, which only the real-engine smoke tests measure. The synthetic
audio/reference generators are the real ones from app.experiments._common.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from app.dsp.types import FrequencyTrace
from app.experiments._common import EngineHooks, fallback_reference, fallback_scenario


class FakeEngine:
    """Predictable stand-in for extract/search/detect.

    positives: every ``miss_every``-th trial is located correctly, the rest are off
    by 120 s; negatives: every ``false_accept_every``-th trial is a false accept.
    detect: reports each truth event shifted by ``detect_offset_s``; cuts are
    skipped according to ``skip_cuts``; unedited clips get one false alarm.
    """

    def __init__(self, *, miss_every: int = 2, false_accept_every: int = 2,
                 no_trace: bool = False, detect_offset_s: float = 0.2,
                 skip_cuts: str = "first_or_period_multiple") -> None:
        self.miss_every = miss_every
        self.false_accept_every = false_accept_every
        self.no_trace = no_trace
        self.detect_offset_s = detect_offset_s
        self.skip_cuts = skip_cuts
        self.by_id: dict = {}
        self.calls = {"scenario": 0, "extract": 0, "search": 0, "detect": 0}
        self._pos = 0
        self._neg = 0

    def make_reference(self, duration_s, seed, step_s):
        return fallback_reference(duration_s, seed, step_s)

    def make_scenario(self, reference, **kwargs):
        self.calls["scenario"] += 1
        scenario = fallback_scenario(reference, **kwargs)
        self.by_id[scenario.audio.source_path] = scenario
        return scenario

    def extract(self, audio, cfg):
        self.calls["extract"] += 1
        if self.no_trace:
            return SimpleNamespace(fused=None, harmonic_traces={}, fusion_weights={},
                                   disagreement_mask=None, quality={}, work_fs_hz={})
        n = max(2, int(round(audio.duration_s)))
        t = np.arange(n, dtype=np.float64)
        trace = FrequencyTrace(kind="audio_fused", t_s=t, freq_hz=50.0 + 0.01 * np.sin(t / 30.0),
                               sigma_hz=np.full(n, 0.002), quality=np.full(n, 0.9),
                               valid=np.ones(n, dtype=bool), step_s=1.0, data_kind="synthetic",
                               meta={"source_path": audio.source_path})
        return SimpleNamespace(fused=trace, harmonic_traces={}, fusion_weights={},
                               disagreement_mask=None, quality={}, work_fs_hz={})

    def search(self, audio_trace, reference, cfg):
        self.calls["search"] += 1
        scenario = self.by_id[audio_trace.meta["source_path"]]
        if scenario.kind == "positive":
            correct = (self._pos % self.miss_every) == 0
            self._pos += 1
            lag = scenario.true_start_s if correct else scenario.true_start_s + 120.0
            rho, p = (0.85, 1.0 / (cfg.n_null + 1)) if correct else (0.35, 0.2)
        else:
            accept = (self._neg % self.false_accept_every) == 0
            self._neg += 1
            lag = 17.0
            rho, p = (0.5, 0.001) if accept else (0.1, 0.4)
        return SimpleNamespace(searched=True, empirical_p_value=p, reason_codes=[],
                               candidates=[SimpleNamespace(rank=1, lag_s=lag, correlation=rho)])

    def detect(self, trace, cfg):
        self.calls["detect"] += 1
        scenario = self.by_id[trace.meta["source_path"]]
        events = []
        for truth in scenario.edits:
            if scenario.kind == "cut" and self.skip_cuts == "first_or_period_multiple":
                if scenario.params.get("period_multiple") or scenario.scenario_id.endswith("0"):
                    continue  # honest miss (period-multiple cuts are phase-preserving)
            events.append(SimpleNamespace(time_start_s=truth.t_start_s + self.detect_offset_s,
                                          time_end_s=truth.t_end_s + self.detect_offset_s))
        if scenario.kind == "unedited":
            events.append(SimpleNamespace(time_start_s=5.0, time_end_s=5.0))
        return SimpleNamespace(events=events, detector_validated=False, reason_codes=[])

    def hooks(self) -> EngineHooks:
        return EngineHooks(self.make_reference, self.make_scenario, self.extract,
                           self.search, self.detect, generator_id="tests.fake")


@pytest.fixture
def make_fake_engine():
    """Factory so a test can build a second, independent engine instance."""
    def _make(**kwargs) -> FakeEngine:
        return FakeEngine(**kwargs)
    return _make


@pytest.fixture
def fake_engine() -> FakeEngine:
    return FakeEngine()
