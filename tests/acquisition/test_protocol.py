"""Tests for app.acquisition.protocol (the v1 wire format)."""
from __future__ import annotations

import random

import pytest

from app.acquisition import protocol as p


def test_crc_check_value():
    assert p.crc16_ccitt_false(b"123456789") == 0x29B1


def test_ref_block_round_trip():
    samples = [0, 1, 2048, 4095]
    frame = p.encode_ref_block(7, 1234, samples, flags=p.FLAG_OVERRUN, ticks_us_start=10, ticks_us_end=20)
    parser = p.FrameParser()
    frames = parser.feed(frame)
    assert len(frames) == 1
    block = frames[0]
    assert isinstance(block, p.RefBlock)
    assert (block.seq, block.sample_index, block.n_samples, block.flags) == (7, 1234, 4, 1)
    assert (block.ticks_us_start, block.ticks_us_end) == (10, 20)
    assert list(block.samples()) == samples


def test_heartbeat_hello_and_audio_round_trip():
    parser = p.FrameParser()
    hb = parser.feed(p.encode_heartbeat(1000, 5, 2, 999))[0]
    assert isinstance(hb, p.Heartbeat) and hb.blocks_sent == 5

    hello = parser.feed(p.encode_hello("SAMAY-SIM-01", "sim-0.1", 2000, 12, 1000, 1))[0]
    assert isinstance(hello, p.Hello)
    assert (hello.device_id, hello.firmware, hello.fs_nominal_hz, hello.adc_bits,
            hello.block_samples, hello.stream_kind) == ("SAMAY-SIM-01", "sim-0.1", 2000, 12, 1000, 1)

    samples = b"\x01\x00\x02\x00"
    audio = parser.feed(p.encode_audio_block(1, 0, 2, 16000, p.FMT_INT16, samples))[0]
    assert isinstance(audio, p.AudioBlock)
    assert audio.samples_le == samples


def test_byte_at_a_time_equals_bulk_feeding():
    payload = p.encode_ref_block(0, 0, list(range(50)))
    bulk = p.FrameParser().feed(payload)
    drip = p.FrameParser()
    out = []
    for i in range(len(payload)):
        out.extend(drip.feed(payload[i:i + 1]))
    assert bulk == out


def test_garbage_before_and_between_frames_is_skipped_and_counted():
    frame = p.encode_heartbeat(1, 1, 0, 1)
    parser = p.FrameParser()
    frames = parser.feed(b"\x00\xffgarbage" + frame + b"\xde\xad\xbe\xef" + frame)
    assert len(frames) == 2
    assert parser.bytes_discarded >= 7
    assert parser.frames_ok == 2


def test_corruption_in_header_payload_or_crc_is_dropped_and_the_next_frame_decodes():
    good = p.encode_ref_block(1, 0, [10, 20, 30])
    for position in (3, len(good) // 2, len(good) - 1):
        damaged = bytearray(good)
        damaged[position] ^= 0x01
        parser = p.FrameParser()
        frames = parser.feed(bytes(damaged) + good)
        assert len(frames) == 1, position
        assert parser.crc_errors + parser.bad_frames >= 1
        assert frames[0].seq == 1


def test_declared_length_above_max_payload_is_rejected_without_waiting():
    import struct

    header = p.MAGIC + struct.pack("<BBH", p.VERSION, p.T_REF_BLOCK, p.MAX_PAYLOAD + 1)
    parser = p.FrameParser()
    assert parser.feed(header) == []
    assert parser.bad_frames == 1


def test_truncated_stream_yields_nothing_and_no_exception():
    frame = p.encode_ref_block(0, 0, [1, 2, 3, 4])
    parser = p.FrameParser()
    assert parser.feed(frame[: len(frame) // 2]) == []


def test_seeded_fuzz_never_raises():
    rng = random.Random(1234)
    parser = p.FrameParser()
    for _ in range(200):
        blob = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 400)))
        parsed = parser.feed(blob)
        assert isinstance(parsed, list)
    for _ in range(100):
        samples = [rng.randrange(0, 4096) for _ in range(rng.randrange(1, 40))]
        frame = p.encode_ref_block(rng.randrange(0, 2 ** 32), rng.randrange(0, 2 ** 40), samples)
        assert parser.feed(frame)


def test_encode_rejects_an_impossible_audio_block():
    with pytest.raises(ValueError):
        p.encode_audio_block(0, 0, 4, 16000, p.FMT_INT16, b"\x00" * 4)
