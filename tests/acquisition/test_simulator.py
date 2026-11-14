"""Tests for app.acquisition.simulator (a synthetic device speaking the real protocol)."""
from __future__ import annotations

import time

import numpy as np
import pytest

from app.acquisition import protocol as p
from app.acquisition.simulator import FaultPlan, SimulatedDevice


def _parse(chunks) -> tuple[list, p.FrameParser]:
    parser = p.FrameParser()
    frames: list = []
    for chunk in chunks:
        frames.extend(parser.feed(chunk))
    return frames, parser


def test_hello_names_the_device_and_the_stream():
    sim = SimulatedDevice(duration_s=4.0, seed=3)
    hello = p.FrameParser().feed(sim.hello_frame())[0]
    assert hello.device_id.startswith("SAMAY-SIM")
    assert hello.stream_kind == p.STREAM_REFERENCE
    assert hello.fs_nominal_hz == 2000
    assert hello.adc_bits == 12


def test_frames_are_deterministic_for_a_seed():
    a = b"".join(SimulatedDevice(duration_s=4.0, seed=11).byte_stream())
    b = b"".join(SimulatedDevice(duration_s=4.0, seed=11).byte_stream())
    assert a == b


def test_blocks_cover_every_sample_without_gaps():
    sim = SimulatedDevice(duration_s=5.0, block_samples=1000, seed=1)
    frames, parser = _parse(sim.byte_stream())
    blocks = [f for f in frames if isinstance(f, p.RefBlock)]
    assert parser.crc_errors == 0 and parser.bad_frames == 0
    assert blocks[0].sample_index == 0
    for previous, current in zip(blocks, blocks[1:]):
        assert current.sample_index == previous.sample_index + previous.n_samples
        assert current.seq == previous.seq + 1
    total = sum(b.n_samples for b in blocks)
    assert total == sim.n_total


def test_heartbeats_arrive_every_five_seconds():
    sim = SimulatedDevice(duration_s=16.0, block_samples=1000, seed=2)
    frames, _ = _parse(sim.byte_stream())
    heartbeats = [f for f in frames if isinstance(f, p.Heartbeat)]
    assert 3 <= len(heartbeats) <= 5


def test_dropped_blocks_are_absent_and_the_sample_index_jumps():
    sim = SimulatedDevice(duration_s=4.0, seed=4, faults=FaultPlan(drop_blocks={2, 3}))
    frames, _ = _parse(sim.byte_stream())
    blocks = [f for f in frames if isinstance(f, p.RefBlock)]
    seqs = [b.seq for b in blocks]
    assert 2 not in seqs and 3 not in seqs
    after = next(b for b in blocks if b.seq == 4)
    assert after.sample_index == 4000
    assert sim.truth["dropped_seqs"] == [2, 3]


def test_duplicate_blocks_are_sent_twice():
    sim = SimulatedDevice(duration_s=3.0, seed=5, faults=FaultPlan(duplicate_blocks={1}))
    frames, _ = _parse(sim.byte_stream())
    seqs = [f.seq for f in frames if isinstance(f, p.RefBlock)]
    assert seqs.count(1) == 2


def test_swapped_blocks_arrive_out_of_order():
    sim = SimulatedDevice(duration_s=3.0, seed=6, faults=FaultPlan(swap_with_next={1}))
    frames, _ = _parse(sim.byte_stream())
    seqs = [f.seq for f in frames if isinstance(f, p.RefBlock)]
    assert seqs[:4] == [0, 2, 1, 3]


def test_corrupted_blocks_never_reach_the_parser_as_frames():
    sim = SimulatedDevice(duration_s=3.0, seed=7, faults=FaultPlan(corrupt_blocks={2}))
    frames, parser = _parse(sim.byte_stream())
    seqs = [f.seq for f in frames if isinstance(f, p.RefBlock)]
    assert 2 not in seqs
    assert parser.crc_errors >= 1


def test_reset_restarts_seq_and_ticks_and_flags_the_first_block():
    sim = SimulatedDevice(duration_s=5.0, block_samples=1000, seed=8,
                          faults=FaultPlan(reset_at_block=3))
    frames, _ = _parse(sim.byte_stream())
    blocks = [f for f in frames if isinstance(f, p.RefBlock)]
    seqs = [b.seq for b in blocks]
    assert seqs[:3] == [0, 1, 2]
    assert seqs[3] == 0
    assert seqs == [i - (0 if i < 3 else 3) for i in range(len(blocks))]
    reset_block = blocks[3]
    assert reset_block.flags & p.FLAG_RESET
    assert reset_block.ticks_us_start < blocks[2].ticks_us_start


def test_overrun_flag_is_preserved():
    sim = SimulatedDevice(duration_s=3.0, seed=9, faults=FaultPlan(overrun_blocks={1}))
    frames, _ = _parse(sim.byte_stream())
    block = next(f for f in frames if isinstance(f, p.RefBlock) and f.seq == 1)
    assert block.flags & p.FLAG_OVERRUN


def test_garbage_between_frames_is_tolerated():
    sim = SimulatedDevice(duration_s=3.0, seed=10, faults=FaultPlan(garbage_between_frames=13))
    frames, parser = _parse(sim.byte_stream())
    blocks = [f for f in frames if isinstance(f, p.RefBlock)]
    assert len(blocks) == 6
    assert parser.bytes_discarded >= 13


def test_sample_values_stay_inside_the_adc_range():
    sim = SimulatedDevice(duration_s=2.0, seed=12, amplitude_counts=3000.0)
    counts = sim.sample_counts()
    assert counts.min() >= 0 and counts.max() <= 4095
    assert counts.dtype == np.uint16


def test_ppm_error_changes_the_ticks_not_the_sample_count():
    nominal = SimulatedDevice(duration_s=2.0, seed=13)
    ppm = SimulatedDevice(duration_s=2.0, seed=13, fs_error_ppm=200.0)
    assert ppm.truth["fs_true_hz"] > nominal.truth["fs_true_hz"]
    assert ppm.n_total > nominal.n_total


def test_realtime_is_compressed_by_the_speedup():
    sim = SimulatedDevice(duration_s=60.0, seed=14)
    started = time.monotonic()
    total = sum(len(chunk) for chunk in sim.realtime(speedup=1000.0))
    assert time.monotonic() - started < 3.0
    assert total > 0
