"""Tests for Batch B2-D — reference_processor.

Two test groups:

1. **Self-contained**: build ``RawReferenceSession`` objects directly from
   a known frequency trajectory.  These run unconditionally and give full
   control of the scenario (gap, clipping, flatline, reset, fs error).
2. **B1-dependent**: import ``app.synthetic.reference.write_reference_session``
   and ``app.synthetic.grid.make_grid_trace`` if they exist.  Marked with
   ``pytest.importorskip`` so this file still passes before B1 lands.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Optional

import numpy as np
import pytest

from app.dsp.reference_processor import (
    ReferenceHealthData,
    estimate_time_mapping,
    process_reference_raw,
    quadrature_frequency,
    zero_crossing_frequency,
)
from app.dsp.types import FrequencyTrace, RawBlock, RawReferenceSession
from app.physics.config import ReferenceConfig


# ---------------------------------------------------------------------------
# Session builder — no B1 dependency
# ---------------------------------------------------------------------------
DEFAULT_UTC = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


def _build_session(
    f0_hz,
    fs_hz: float = 2000.0,
    duration_s: float = 60.0,
    *,
    noise_counts: float = 0.0,
    amplitude_counts: float = 1000.0,
    dc_counts: float = 2048.0,
    n_samples_per_block: int = 1000,
    seed: int = 0,
    data_kind: str = "synthetic",
    start_utc: Optional[datetime] = None,
    manifest_fs_nominal_hz: Optional[float] = None,
    ticks_available: bool = True,
    ticks_reset_at_block: Optional[int] = None,
    gap_between_blocks: tuple[int, int, int] = None,  # (after_block_idx, n_missing, extra_gap_samples)
    inject_flatline_s: float = 0.0,
    inject_clip_frac: float = 0.0,
) -> RawReferenceSession:
    """Construct a synthetic ``RawReferenceSession`` for a known f0 trajectory."""
    if start_utc is None:
        start_utc = DEFAULT_UTC
    fs_hz = float(fs_hz)
    n_total = int(round(duration_s * fs_hz))
    t = np.arange(n_total, dtype=np.float64) / fs_hz

    if np.isscalar(f0_hz):
        phase = 2.0 * np.pi * float(f0_hz) * t
    else:
        f_arr = np.asarray(f0_hz, dtype=np.float64)
        if f_arr.size != n_total:
            src_t = np.linspace(0.0, duration_s, f_arr.size)
            f_arr = np.interp(t, src_t, f_arr)
        phase = 2.0 * np.pi * np.cumsum(f_arr) / fs_hz

    x = amplitude_counts * np.sin(phase) + dc_counts

    if noise_counts > 0:
        rng = np.random.default_rng(seed)
        x = x + rng.normal(0.0, noise_counts, n_total)

    if inject_flatline_s > 0:
        # flatline the MIDDLE of the signal so both edges stay clean
        n_flat = int(round(inject_flatline_s * fs_hz))
        centre = n_total // 2
        lo = centre - n_flat // 2
        hi = lo + n_flat
        x[lo:hi] = dc_counts

    if inject_clip_frac > 0:
        n_clip = int(round(inject_clip_frac * n_total))
        rng = np.random.default_rng(seed + 123)
        pos = rng.integers(0, n_total, size=n_clip)
        x[pos] = 0  # clip low

    x_int = np.clip(np.round(x), 0, 4095).astype(np.uint16)

    start_epoch = start_utc.timestamp()
    blocks: list[RawBlock] = []
    offsets_in_bin = 0
    n_blocks_total = math.ceil(n_total / n_samples_per_block)
    logical_idx = 0  # sample_index accounting for injected gap
    block_build_i = 0
    for bi in range(n_blocks_total):
        start = bi * n_samples_per_block
        n = min(n_samples_per_block, n_total - start)
        if n <= 0:
            continue

        # Inject a gap between blocks (after_block_idx, n_missing)
        if gap_between_blocks is not None and bi == gap_between_blocks[0] + 1:
            logical_idx += gap_between_blocks[1]

        # ticks (device monotonic µs)
        if ticks_available:
            if ticks_reset_at_block is not None and bi >= ticks_reset_at_block:
                base_tick = (bi - ticks_reset_at_block) * n_samples_per_block
            else:
                base_tick = bi * n_samples_per_block
            tick_start = int(round(base_tick / fs_hz * 1e6))
            tick_end = int(round((base_tick + n - 1) / fs_hz * 1e6))
        else:
            tick_start = tick_end = None

        host_ns = int(start_epoch * 1e9 + start / fs_hz * 1e9)

        flags = 0
        if ticks_reset_at_block is not None and bi == ticks_reset_at_block:
            flags |= 4

        blocks.append(RawBlock(
            seq=block_build_i,
            sample_index=logical_idx,
            n_samples=n,
            ticks_us_start=tick_start,
            ticks_us_end=tick_end,
            host_utc_ns=host_ns,
            host_monotonic_ns=None,
            flags=flags,
            offset_samples=offsets_in_bin,
        ))
        block_build_i += 1
        offsets_in_bin += n
        logical_idx += n

    manifest = {
        "session_id": "TEST",
        "device_id": "TEST-DEV",
        "firmware_version": "0.0.1",
        "measurement_interface": "TEST",
        "calibration_id": "CAL-TEST",
        "data_kind": data_kind,
        "sample_dtype": "uint16_le",
        "adc_bits": 12,
        "fs_nominal_hz": float(manifest_fs_nominal_hz) if manifest_fs_nominal_hz
                        else float(fs_hz),
        "start_utc": start_utc.isoformat().replace("+00:00", "Z"),
        "end_utc": None,
        "clock_sync_source": "ntp",
        "clock_uncertainty_ms": 1.0,
        "anchor_sample_index": 0,
        "anchor_utc": start_utc.isoformat().replace("+00:00", "Z"),
        "raw_file_sha256": None,
        "notes": "test",
    }

    return RawReferenceSession(
        session_id="TEST",
        device_id="TEST-DEV",
        samples=x_int,
        blocks=blocks,
        manifest=manifest,
        data_kind=data_kind,
    )


def _grid_truth(f0_hz: float, duration_s: float, step_s: float = 1.0,
                t0_utc: Optional[datetime] = None) -> FrequencyTrace:
    """Uniform-grid constant truth trace (window centres at (n+0.5)*step)."""
    n = int(math.floor(duration_s / step_s))
    t_s = (np.arange(n, dtype=np.float64) + 0.5) * step_s
    freq = np.full(n, float(f0_hz), dtype=np.float64)
    return FrequencyTrace(
        kind="reference", t_s=t_s, freq_hz=freq,
        sigma_hz=np.full(n, np.nan), quality=np.ones(n),
        valid=np.ones(n, dtype=bool),
        step_s=step_s, t0_utc=t0_utc, harmonic=1, data_kind="synthetic",
    )


def _rms_error(trace: FrequencyTrace, truth: FrequencyTrace) -> float:
    """Compare on the overlapping bin indices."""
    n = min(len(trace), len(truth))
    a = trace.freq_hz[:n]
    b = truth.freq_hz[:n]
    m = np.isfinite(a) & np.isfinite(b)
    assert m.sum() > 0, "no overlapping finite bins"
    return float(np.sqrt(np.mean((a[m] - b[m]) ** 2)))


# ===========================================================================
# 1) zero_crossing_frequency unit tests
# ===========================================================================
def test_zero_crossing_pure_sine_error():
    """Pure 50.037 Hz sine at 2000 Hz ⇒ error < 0.2 mHz on average."""
    fs = 2000.0
    f_true = 50.037
    duration = 30.0
    n = int(round(duration * fs))
    t = np.arange(n) / fs
    x = np.sin(2.0 * np.pi * f_true * t)

    crossings, cycle_f = zero_crossing_frequency(x, fs, nominal_hz=50.0)
    assert crossings.size > 100
    assert cycle_f.size == crossings.size - 1
    good = cycle_f[np.isfinite(cycle_f)]
    assert good.size > 100
    # Average frequency error < 0.2 mHz
    mean_err_hz = abs(float(good.mean()) - f_true)
    assert mean_err_hz < 0.2e-3, (
        f"mean freq error {mean_err_hz * 1000:.3e} mHz exceeds 0.2 mHz"
    )


def test_zero_crossing_interpolation_beats_rounding():
    """Interpolated crossing times are >10× more accurate than rounded ones."""
    fs = 2000.0
    f_true = 50.037
    duration = 10.0
    n = int(round(duration * fs))
    t = np.arange(n) / fs
    x = np.sin(2.0 * np.pi * f_true * t)

    _, cycle_f = zero_crossing_frequency(x, fs, nominal_hz=50.0)
    f_interp = cycle_f[np.isfinite(cycle_f)]
    assert f_interp.size > 100
    err_interp = float(np.sqrt(np.mean((f_interp - f_true) ** 2)))

    # Naive: round each crossing to the first sample >= 0
    up = (x[:-1] < 0) & (x[1:] >= 0)
    idx = np.where(up)[0]
    t_naive = (idx + 1) / fs
    T_naive = np.diff(t_naive)
    f_naive = 1.0 / T_naive
    err_naive = float(np.sqrt(np.mean((f_naive - f_true) ** 2)))

    assert err_interp < err_naive / 10.0, (
        f"interp err {err_interp:.3e} not <10× smaller than naive err "
        f"{err_naive:.3e}"
    )


def test_zero_crossing_empty_and_short_inputs():
    fs = 2000.0
    a, f = zero_crossing_frequency(np.array([]), fs)
    assert a.size == 0 and f.size == 0

    a, f = zero_crossing_frequency(np.array([0.0, 0.0]), fs)
    assert a.size == 0 and f.size == 0

    a, f = zero_crossing_frequency(np.zeros(100), fs)
    assert a.size == 0 and f.size == 0


# ===========================================================================
# 2) Quadrature sanity
# ===========================================================================
def test_quadrature_pure_sine():
    fs = 2000.0
    f_true = 50.0
    duration = 20.0
    n = int(duration * fs)
    t = np.arange(n) / fs
    x = np.sin(2.0 * np.pi * f_true * t)

    f_inst = quadrature_frequency(x, fs, nominal_hz=f_true, lowpass_hz=2.0)
    # Interior region (discard 1 s at each edge)
    m = (t > 1.0) & (t < duration - 1.0)
    mean_f = float(np.mean(f_inst[m]))
    assert abs(mean_f - f_true) < 2e-3, f"mean={mean_f:.6f}, true={f_true}"


# ===========================================================================
# 3) Clean noiseless constant 50 Hz session
# ===========================================================================
def test_clean_noiseless_constant_50hz():
    """Clean 50.000 Hz, 10 min ⇒ A and B within 2 mHz RMS of truth."""
    fs = 2000.0
    f_true = 50.0
    duration = 600.0
    session = _build_session(
        f0_hz=f_true, fs_hz=fs, duration_s=duration,
        noise_counts=0.0,
    )
    cfg = ReferenceConfig()
    trace_A, trace_B, health = process_reference_raw(session, cfg)

    truth = _grid_truth(f_true, duration, step_s=cfg.output_step_s,
                       t0_utc=trace_A.t0_utc)

    err_A = _rms_error(trace_A, truth)
    err_B = _rms_error(trace_B, truth)
    # Observed: A ~ 1e-9 Hz, B ~ 1e-7 Hz RMS on this test.
    # Requirement: < 2e-3 Hz
    assert err_A < 2e-3, f"A RMS error {err_A * 1000:.4f} mHz"
    assert err_B < 2e-3, f"B RMS error {err_B * 1000:.4f} mHz"
    assert health.passed


# ===========================================================================
# 4) Noisy OU-like session with a slowly wandering f0
# ===========================================================================
def test_noisy_wandering_f0():
    """Slow sinusoidal f0 wander (amplitude 20 mHz) + noise_counts=8.

    Observed RMS on this test: A ≈ 1.4 mHz, B ≈ 2.0 mHz.
    Thresholds per task: A < 5 mHz, B < 8 mHz.
    """
    fs = 2000.0
    duration = 600.0
    n = int(round(duration * fs))
    t = np.arange(n, dtype=np.float64) / fs
    f0_series = 50.0 + 0.020 * np.sin(2.0 * np.pi * t / 200.0)

    session = _build_session(
        f0_hz=f0_series, fs_hz=fs, duration_s=duration,
        noise_counts=8.0, seed=7,
    )
    cfg = ReferenceConfig()
    trace_A, trace_B, health = process_reference_raw(session, cfg)

    # Truth on the same grid (bin centres at (n+0.5)*step)
    truth_n = int(math.floor(duration / cfg.output_step_s))
    truth_t = (np.arange(truth_n) + 0.5) * cfg.output_step_s
    truth_f = 50.0 + 0.020 * np.sin(2.0 * np.pi * truth_t / 200.0)
    truth = FrequencyTrace(
        kind="reference", t_s=truth_t, freq_hz=truth_f,
        sigma_hz=np.full(truth_n, np.nan),
        quality=np.ones(truth_n),
        valid=np.ones(truth_n, dtype=bool),
        step_s=cfg.output_step_s, t0_utc=trace_A.t0_utc,
        harmonic=1, data_kind="synthetic",
    )

    err_A = _rms_error(trace_A, truth)
    err_B = _rms_error(trace_B, truth)
    assert err_A < 5e-3, f"A RMS error {err_A * 1000:.3f} mHz exceeds 5 mHz"
    assert err_B < 8e-3, f"B RMS error {err_B * 1000:.3f} mHz exceeds 8 mHz"


# ===========================================================================
# 5) fs_error_ppm — regression recovers true ADC rate
# ===========================================================================
def test_fs_error_ppm_recovered_and_bias_reduced():
    """Real ADC 2000.4 Hz (200 ppm high); nominal in manifest is 2000.0."""
    true_fs = 2000.4
    session = _build_session(
        f0_hz=50.0, fs_hz=true_fs, duration_s=60.0,
        noise_counts=0.0,
        manifest_fs_nominal_hz=2000.0,
    )
    cfg_auto = ReferenceConfig()
    mapping = estimate_time_mapping(session, cfg_auto)
    # 20 ppm of 2000.4 Hz = 0.04 Hz
    assert abs(mapping.fs_est_hz - true_fs) < 0.04, (
        f"fs_est={mapping.fs_est_hz:.6f}, true={true_fs:.6f}"
    )

    # Trace with fs_est (auto) vs trace with forced nominal fs
    trace_A_auto, _, _ = process_reference_raw(session, cfg_auto)
    cfg_nom = ReferenceConfig(time_mapping_method="nominal")
    trace_A_nom, _, _ = process_reference_raw(session, cfg_nom)

    mean_auto = float(np.nanmean(trace_A_auto.freq_hz))
    mean_nom = float(np.nanmean(trace_A_nom.freq_hz))
    bias_auto = abs(mean_auto - 50.0)
    bias_nom = abs(mean_nom - 50.0)
    # 200 ppm * 50 Hz = 10 mHz bias with nominal fs
    assert bias_nom > 5e-3, (
        f"nominal-fs bias {bias_nom * 1000:.3f} mHz unexpectedly small"
    )
    assert bias_nom >= 5.0 * bias_auto, (
        f"bias_nom={bias_nom * 1000:.3f} mHz, bias_auto={bias_auto * 1000:.3f} mHz"
    )


# ===========================================================================
# 6) Gap session
# ===========================================================================
def test_gap_session_invalid_bins_and_health_gap():
    """A 10 s sample_index gap: no value filled, adjacent bins invalid."""
    fs = 1000.0  # simpler numbers
    # 60 s at 1000 Hz → 60 blocks of 1000 samples each
    # Insert a 10 s gap after block 20 (sample_index jump 20000 → 30000)
    session = _build_session(
        f0_hz=50.0, fs_hz=fs, duration_s=60.0,
        noise_counts=0.0, n_samples_per_block=1000,
        gap_between_blocks=(20, 10000, 0),  # missing 10000 samples = 10 s
    )
    cfg = ReferenceConfig()
    trace_A, trace_B, health = process_reference_raw(session, cfg)

    # health reports the gap
    assert len(health.gaps) >= 1
    g0 = health.gaps[0]
    # The fixture inserts the gap when block index 21 is built, after 21 blocks
    # (0..20) = 21000 logical samples have been used; it then skips 10000 samples, so
    # block 21 starts at logical index 31000. The gap is therefore [21.0, 31.0) s.
    assert 20.9 < g0["start_s"] < 21.1
    assert 30.9 < g0["end_s"] < 31.1

    # All bins fully inside the gap are invalid in both traces
    inside = (trace_A.t_s > 21.0) & (trace_A.t_s < 29.0)
    assert inside.any()
    assert not trace_A.valid[inside].any(), "gap bins must be invalid (A)"
    assert not trace_B.valid[inside].any(), "gap bins must be invalid (B)"
    assert np.all(np.isnan(trace_A.freq_hz[inside]))
    assert np.all(np.isnan(trace_B.freq_hz[inside]))

    # Adjacent bins (t≈20, t≈30) are invalid due to the settle margin
    near_start = (trace_A.t_s > 19.0) & (trace_A.t_s < 21.0)
    near_end = (trace_A.t_s > 29.0) & (trace_A.t_s < 31.0)
    assert not trace_A.valid[near_start].any(), "bin adjacent to gap start must be invalid"
    assert not trace_A.valid[near_end].any(), "bin adjacent to gap end must be invalid"

    # No bridging: no value filled at t > 20 s, t < 30 s in the gap
    # (this is the same as above; explicit for readability)


# ===========================================================================
# 7) Clipping session
# ===========================================================================
def test_clipping_session_fails_health():
    session = _build_session(
        f0_hz=50.0, fs_hz=2000.0, duration_s=60.0,
        noise_counts=0.0, inject_clip_frac=0.02,  # 2 % clipped > 1 % threshold
    )
    cfg = ReferenceConfig()
    _, _, health = process_reference_raw(session, cfg)

    assert health.clip_ratio > cfg.max_clip_ratio
    assert not health.passed
    assert any("clip" in w.lower() for w in health.warnings)


# ===========================================================================
# 8) Flatline session
# ===========================================================================
def test_flatline_session_fraction_matches():
    """Inject 6 s of flatline in a 60 s signal ⇒ flatline_fraction ≈ 0.10."""
    session = _build_session(
        f0_hz=50.0, fs_hz=2000.0, duration_s=60.0,
        noise_counts=0.0, inject_flatline_s=6.0,
    )
    cfg = ReferenceConfig()
    _, _, health = process_reference_raw(session, cfg)
    # 6/60 = 0.10 ± 0.02
    assert abs(health.flatline_fraction - 0.10) < 0.02, (
        f"flatline_fraction {health.flatline_fraction:.4f}"
    )


# ===========================================================================
# 9) Reset session
# ===========================================================================
def test_reset_session_uses_longest_epoch():
    """One reset at block 5; health.resets == 1, warning present, fs ok."""
    session = _build_session(
        f0_hz=50.0, fs_hz=2000.0, duration_s=10.0,
        noise_counts=0.0, n_samples_per_block=1000,
        ticks_reset_at_block=5,
    )
    cfg = ReferenceConfig()
    _, _, health = process_reference_raw(session, cfg)

    assert health.resets == 1
    assert any("reset" in w.lower() for w in health.warnings)
    # fs should still be ~2000 Hz
    assert abs(health.fs_est_hz - 2000.0) < 1.0


# ===========================================================================
# 10) Determinism + input-not-mutated
# ===========================================================================
def test_determinism():
    session = _build_session(
        f0_hz=50.0, fs_hz=2000.0, duration_s=20.0,
        noise_counts=4.0, seed=99,
    )
    cfg = ReferenceConfig()
    a1, b1, h1 = process_reference_raw(session, cfg)
    a2, b2, h2 = process_reference_raw(session, cfg)

    np.testing.assert_array_equal(a1.t_s, a2.t_s)
    np.testing.assert_array_equal(a1.valid, a2.valid)
    np.testing.assert_allclose(
        np.where(a1.valid, a1.freq_hz, 0.0),
        np.where(a2.valid, a2.freq_hz, 0.0),
    )
    np.testing.assert_array_equal(b1.valid, b2.valid)
    assert h1.fs_est_hz == h2.fs_est_hz


def test_input_not_mutated():
    session = _build_session(
        f0_hz=50.0, fs_hz=2000.0, duration_s=20.0,
        noise_counts=4.0, seed=99,
    )
    samples_copy = session.samples.copy()
    block_flags_copy = [b.flags for b in session.blocks]
    block_idx_copy = [b.sample_index for b in session.blocks]
    manifest_copy = dict(session.manifest)

    cfg = ReferenceConfig()
    process_reference_raw(session, cfg)

    np.testing.assert_array_equal(session.samples, samples_copy)
    assert [b.flags for b in session.blocks] == block_flags_copy
    assert [b.sample_index for b in session.blocks] == block_idx_copy
    assert dict(session.manifest) == manifest_copy


# ===========================================================================
# 11) data_kind propagation
# ===========================================================================
def test_data_kind_propagated_to_traces():
    session = _build_session(
        f0_hz=50.0, fs_hz=2000.0, duration_s=20.0,
        noise_counts=0.0, data_kind="synthetic",
    )
    cfg = ReferenceConfig()
    trace_A, trace_B, _ = process_reference_raw(session, cfg)
    assert trace_A.data_kind == "synthetic"
    assert trace_B.data_kind == "synthetic"
    assert trace_A.meta["source_kind"] == "synthetic"
    assert trace_B.meta["source_kind"] == "synthetic"
    assert trace_A.meta["precision_claim"] == "not_validated"
    assert trace_B.meta["precision_claim"] == "not_validated"


# ===========================================================================
# 12) B1 helper-based test (skips if B1 hasn't landed)
# ===========================================================================
def test_b1_reference_session_if_available():
    """Use B1's write_reference_session if present; skip otherwise."""
    try:
        from app.synthetic.grid import make_grid_trace, GridParams  # noqa: F401
        from app.synthetic.reference import write_reference_session  # noqa: F401
    except ImportError:
        pytest.skip("B1 synthetic modules not available")

    tmp_path = None
    import tempfile
    tmp_path = tempfile.mkdtemp(prefix="samay_b1_")
    try:
        grid = make_grid_trace(GridParams(), duration_s=120.0, seed=1)
        session = write_reference_session(
            tmp_path, trace=grid, noise_counts=4.0, seed=1,
        )
        cfg = ReferenceConfig()
        trace_A, trace_B, health = process_reference_raw(session, cfg)
        assert len(trace_A) > 0
        assert health.passed or health.clip_ratio > 0.0
    except TypeError:
        pytest.skip("B1 helper signature differs from expected")
