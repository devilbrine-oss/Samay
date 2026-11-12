"""B8 test: the --quick synthetic demo runs end to end with a fake engine.

The fake engine verifies the plumbing (labels, files, denominators). It says
nothing about real model performance.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.dsp.types import FrequencyTrace
from app.experiments import ml_synthetic_demo as demo
from app.experiments._common import EngineHooks, fallback_reference, fallback_scenario


class _FakeEngine:
    def __init__(self) -> None:
        self.by_id: dict = {}

    def make_reference(self, duration_s, seed, step_s):
        return fallback_reference(duration_s, seed, step_s)

    def make_scenario(self, reference, **kwargs):
        scenario = fallback_scenario(reference, **kwargs)
        self.by_id[scenario.audio.source_path] = scenario
        return scenario

    def extract(self, audio, cfg):
        scenario = self.by_id[audio.source_path]
        n = max(4, int(round(audio.duration_s)))
        t = np.arange(n, dtype=np.float64)
        snr = float(scenario.params["enf_to_noise_db"])
        freq = 50.0 + 0.01 * np.sin(t / 25.0) + (0.002 if snr < -15 else 0.0)
        fused = FrequencyTrace(kind="audio_fused", t_s=t, freq_hz=freq,
                               sigma_hz=np.full(n, 0.002), quality=np.full(n, 0.9),
                               valid=np.ones(n, dtype=bool), step_s=1.0,
                               snr_db=np.full(n, snr), data_kind="synthetic",
                               meta={"source_path": audio.source_path})
        harmonics = {k: fused for k in (2, 3, 4)}
        quality = {"clipping_ratio": 0.0, "noise_floor_db": -60.0,
                   "spectral_entropy_median": 0.6, "harmonic_consistency_hz": 0.003,
                   "harmonic_quality": [{"harmonic": k, "snr_db_median": snr, "snr_db_p10": snr - 2,
                                         "peak_sharpness_median": 3.0, "tracking_continuity": 0.99,
                                         "usable": snr > 3.0} for k in (2, 3, 4)]}
        return SimpleNamespace(fused=fused, harmonic_traces=harmonics, quality=quality,
                               fusion_weights={}, disagreement_mask=None, work_fs_hz={})

    def search(self, *args, **kwargs):  # not used by the ML demo
        raise AssertionError("the ML demo must not run a match search")

    def detect(self, trace, cfg):
        scenario = self.by_id[trace.meta["source_path"]]
        events = [SimpleNamespace(time_start_s=e.t_start_s + 0.2, time_end_s=e.t_end_s + 0.2,
                                  score=6.0, features={}) for e in scenario.edits]
        if not scenario.edits:
            events = [SimpleNamespace(time_start_s=7.0, time_end_s=7.0, score=2.0, features={})]
        return SimpleNamespace(events=events, series=None, time_scale_estimate=None)

    def hooks(self) -> EngineHooks:
        return EngineHooks(self.make_reference, self.make_scenario, self.extract,
                           self.search, self.detect, generator_id="tests.fake")


def test_quick_demo_completes_and_is_labelled_synthetic(tmp_path: Path) -> None:
    started = time.monotonic()
    report = demo.run_ml_demo(out_dir=tmp_path, quick=True, seed=42,
                              hooks=_FakeEngine().hooks(), cv_splits=3, include_hist=False)
    assert time.monotonic() - started < 180.0  # DoD: --quick under 3 minutes

    assert report["data_kind"] == "synthetic"
    assert report["n_sessions"] == 12 and report["n_records"] == 48
    assert (tmp_path / "ml_demo_report.md").is_file()
    assert (tmp_path / "ml_demo_summary.json").is_file()
    assert (tmp_path / "corpus" / "manifest.jsonl").is_file()
    text = (tmp_path / "ml_demo_summary.json").read_text(encoding="utf-8")
    assert "NaN" not in text and "Infinity" not in text
    json.loads(text)

    manifest = [json.loads(line) for line in
                (tmp_path / "corpus" / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(row["data_kind"] == "synthetic" for row in manifest)
    assert all(row["label_quality"] in ("usable", "weak", "unusable") for row in manifest)

    quality = report["models"]["quality"]
    assert quality["trained"] is True
    assert quality["metrics"]["test"]["accuracy"]["n"] > 0
    assert "verdict" in quality["metrics"]["baseline_comparison"]
    # 12 sessions < 20 groups per class -> Model B must refuse honestly
    assert report["models"]["edit"]["trained"] is False
    assert "too few groups" in report["models"]["edit"]["reason"]

    markdown = (tmp_path / "ml_demo_report.md").read_text(encoding="utf-8")
    assert "SYNTHETIC" in markdown and "fewer than 30 samples" in markdown
    assert report["event_level"]["tolerance_s"] == 1.0
