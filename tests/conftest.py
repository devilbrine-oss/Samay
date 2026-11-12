"""Shared pytest fixtures for SAMAY (introduced in B0; signature is stable).

Rules honoured here:
  * deterministic: explicit seeds, fixed synthetic t0, no wall-clock / network / GPU;
  * every generated trace is labelled ``data_kind="synthetic"``;
  * gaps stay gaps (``valid=False`` + NaN), never bridged or interpolated.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest

from app.core import paths
from app.dsp.types import FrequencyTrace, TraceKind, utc

# Fixed synthetic origin (2026-11-10T10:00:00Z) — NOT "now".
_FIXTURE_T0 = utc(2026, 11, 10, 10, 0, 0.0)
_OU_TAU_S = 60.0  # mean-reversion time constant of the OU-like wander
_OU_STD_HZ = 0.010  # stationary std = 10 mHz, the ENF wander scale
_SIGMA_HZ = 0.002  # assumed per-window estimator sigma (2 mHz), synthetic
_QUALITY = 0.9  # synthetic per-window quality score


@pytest.fixture
def rng() -> np.random.Generator:
    """Deterministic generator (seed 12345). Never use the global numpy RNG."""
    return np.random.default_rng(12345)


@pytest.fixture
def tmp_data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Redirect all data paths into a temporary directory.

    Sets ``SAMAY_DATA_ROOT`` *and* patches the already-imported module constants
    (they are evaluated at import time), then creates the directory layout.
    Yields the temporary data root; monkeypatch restores everything on teardown.
    """
    root = tmp_path / "samay_data"
    root.mkdir(parents=True, exist_ok=True)
    datasets = root / "datasets"

    monkeypatch.setenv(paths.ENV_DATA_ROOT, str(root))
    monkeypatch.setattr(paths, "DATA_ROOT", root)
    monkeypatch.setattr(paths, "DATASETS_DIR", datasets)
    monkeypatch.setattr(paths, "RESULTS_DIR", datasets / "results")
    monkeypatch.setattr(paths, "REFERENCE_DIR", datasets / "reference")
    monkeypatch.setattr(paths, "SYNTHETIC_DIR", datasets / "synthetic")
    monkeypatch.setattr(paths, "ORIGINAL_DIR", datasets / "original")
    monkeypatch.setattr(paths, "MANIPULATED_DIR", datasets / "manipulated")
    monkeypatch.setattr(paths, "MODELS_DIR", root / "models")
    paths.ensure_dirs()
    yield root


@pytest.fixture
def make_trace() -> Callable[..., FrequencyTrace]:
    """Factory for synthetic fundamental-equivalent ENF traces.

    ``make_trace(n=300, step_s=1.0, kind="audio_fused", seed=0, with_gaps=False)``

    * freq_hz = 50 Hz + discrete Ornstein-Uhlenbeck wander, stationary std 10 mHz,
      tau = 60 s (exact AR(1) recursion: phi = exp(-step_s/tau)).
    * t_s = arange(n) * step_s (window-centre seconds relative to a fixed synthetic t0).
    * sigma_hz = 2 mHz where valid, NaN where invalid; quality = 0.9 / 0.0.
    * with_gaps=True invalidates 3 randomly placed runs of 5 samples (run length
      clamped to n; overlapping runs allowed; no-op when n == 0).
    * raw_freq_hz and snr_db are left None (callers may add them).
    * data_kind is always "synthetic".

    Raises:
        ValueError: n < 0 or not an integer, or step_s not finite and > 0.
    """

    def _make(
        n: int = 300,
        step_s: float = 1.0,
        kind: TraceKind = "audio_fused",
        seed: int = 0,
        with_gaps: bool = False,
    ) -> FrequencyTrace:
        if not isinstance(n, (int, np.integer)) or isinstance(n, bool) or n < 0:
            raise ValueError(f"make_trace: n must be a non-negative integer, got {n!r}")
        step = float(step_s)
        if not np.isfinite(step) or step <= 0.0:
            raise ValueError(f"make_trace: step_s must be finite and > 0, got {step_s!r}")
        n = int(n)

        g = np.random.default_rng(seed)
        phi = float(np.exp(-step / _OU_TAU_S))
        innov_sd = _OU_STD_HZ * float(np.sqrt(1.0 - phi * phi))

        wander = np.empty(n, dtype=np.float64)
        prev = 0.0
        for i in range(n):  # O(n) test-fixture recursion, not an engine hot path
            eps = float(g.standard_normal())
            prev = _OU_STD_HZ * eps if i == 0 else prev * phi + innov_sd * eps
            wander[i] = prev

        valid = np.ones(n, dtype=bool)
        if with_gaps and n > 0:
            run = min(5, n)
            starts = g.integers(0, n - run + 1, size=3)
            for s in starts:
                valid[int(s) : int(s) + run] = False

        return FrequencyTrace(
            kind=kind,
            t_s=np.arange(n, dtype=np.float64) * step,
            freq_hz=50.0 + wander,  # __post_init__ forces NaN where invalid
            sigma_hz=np.where(valid, _SIGMA_HZ, np.nan),
            quality=np.where(valid, _QUALITY, 0.0),
            valid=valid,
            step_s=step,
            t0_utc=_FIXTURE_T0,
            harmonic=1,
            raw_freq_hz=None,
            snr_db=None,
            data_kind="synthetic",
            meta={
                "generator": "tests.conftest.make_trace",
                "seed": int(seed),
                "ou_tau_s": _OU_TAU_S,
                "ou_stationary_std_hz": _OU_STD_HZ,
            },
        )

    return _make
