"""SAMAY serial/TCP frame protocol v1 (CONTRACT v1.1). Pure python; the firmware MUST match this exactly.

Frame (little-endian):
    magic[2]="SM" | version u8 | type u8 | payload_len u16 | payload[payload_len] | crc16 u16
CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection, xorout 0) over bytes version..payload (everything
between magic and crc). Check value: crc16(b"123456789") == 0x29B1.

Payloads:
  REF_BLOCK (type 1): seq u32 | sample_index u64 | n_samples u16 | flags u8 | reserved u8 | ticks_us_start u64 |
                      ticks_us_end u64 | n_samples x uint16 LE (raw 12-bit ADC counts)             [32-byte header]
  HEARTBEAT (type 2): uptime_ms u32 | blocks_sent u32 | overruns u32 | ticks_us u64                [20 bytes]
  AUDIO_BLOCK (type 3): seq u32 | sample_index u64 | n_samples u16 | fs_hz u32 | sample_format u8 (1=int16,
                      2=int32 with 24-bit data left-justified) | flags u8 | ticks_us_start u64 | samples LE
                                                                                                  [28-byte header]
  HELLO (type 4): device_id char[16] | firmware char[8] | fs_nominal_hz u32 | adc_bits u8 | block_samples u16 |
                      stream_kind u8 (1=reference, 2=audio)                                       [32 bytes]
flags bits: 1 = overrun/dropped samples inside block, 2 = clipping suspected, 4 = device reset before this block.
ticks_us_* are the device monotonic microsecond counter, UNWRAPPED by the firmware (u64; MicroPython's
time.ticks_us() wraps, so the firmware accumulates time.ticks_diff() deltas).
"""
from __future__ import annotations

import struct
import sys
from array import array
from dataclasses import dataclass
from typing import Union

MAGIC = b"SM"
VERSION = 1
T_REF_BLOCK, T_HEARTBEAT, T_AUDIO_BLOCK, T_HELLO = 1, 2, 3, 4
FMT_INT16, FMT_INT32 = 1, 2
STREAM_REFERENCE, STREAM_AUDIO = 1, 2
MAX_PAYLOAD = 16384  # receiver rejects larger declared lengths (and resynchronises)
FLAG_OVERRUN, FLAG_CLIP, FLAG_RESET = 1, 2, 4

_HDR = struct.Struct("<2sBBH")
_REF = struct.Struct("<IQHBBQQ")
_HB = struct.Struct("<IIIQ")
_AUD = struct.Struct("<IQHIBBQ")
_HELLO = struct.Struct("<16s8sIBHB")


def crc16_ccitt_false(data: bytes, init: int = 0xFFFF) -> int:
    crc = init
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def encode_frame(ftype: int, payload: bytes) -> bytes:
    if len(payload) > 0xFFFF:
        raise ValueError("payload too large")
    body = struct.pack("<BBH", VERSION, ftype, len(payload)) + payload
    return MAGIC + body + struct.pack("<H", crc16_ccitt_false(body))


@dataclass(frozen=True)
class RefBlock:
    seq: int
    sample_index: int
    n_samples: int
    flags: int
    ticks_us_start: int
    ticks_us_end: int
    samples_le: bytes  # n_samples * 2 bytes, uint16 little-endian

    def samples(self) -> array:
        a = array("H")
        a.frombytes(self.samples_le)
        if sys.byteorder == "big":
            a.byteswap()
        return a


@dataclass(frozen=True)
class Heartbeat:
    uptime_ms: int
    blocks_sent: int
    overruns: int
    ticks_us: int


@dataclass(frozen=True)
class AudioBlock:
    seq: int
    sample_index: int
    n_samples: int
    fs_hz: int
    sample_format: int
    flags: int
    ticks_us_start: int
    samples_le: bytes


@dataclass(frozen=True)
class Hello:
    device_id: str
    firmware: str
    fs_nominal_hz: int
    adc_bits: int
    block_samples: int
    stream_kind: int


Frame = Union[RefBlock, Heartbeat, AudioBlock, Hello]


def encode_ref_block(seq, sample_index, samples_u16, *, flags=0, ticks_us_start=0, ticks_us_end=0) -> bytes:
    a = array("H", samples_u16)
    if sys.byteorder == "big":
        a.byteswap()
    payload = _REF.pack(seq, sample_index, len(a), flags, 0, ticks_us_start, ticks_us_end) + a.tobytes()
    return encode_frame(T_REF_BLOCK, payload)


def encode_heartbeat(uptime_ms, blocks_sent, overruns, ticks_us) -> bytes:
    return encode_frame(T_HEARTBEAT, _HB.pack(uptime_ms, blocks_sent, overruns, ticks_us))


def encode_audio_block(seq, sample_index, n_samples, fs_hz, sample_format, samples_le: bytes, *,
                       flags=0, ticks_us_start=0) -> bytes:
    width = 2 if sample_format == FMT_INT16 else 4
    if sample_format not in (FMT_INT16, FMT_INT32) or len(samples_le) != n_samples * width:
        raise ValueError("bad audio block")
    return encode_frame(
        T_AUDIO_BLOCK,
        _AUD.pack(seq, sample_index, n_samples, fs_hz, sample_format, flags, ticks_us_start) + samples_le,
    )


def encode_hello(device_id: str, firmware: str, fs_nominal_hz: int, adc_bits: int, block_samples: int,
                 stream_kind: int) -> bytes:
    return encode_frame(
        T_HELLO,
        _HELLO.pack(device_id.encode("ascii")[:16], firmware.encode("ascii")[:8],
                    fs_nominal_hz, adc_bits, block_samples, stream_kind),
    )


def _decode(ftype: int, p: bytes) -> Frame:
    if ftype == T_REF_BLOCK:
        seq, idx, n, flags, _r, t0, t1 = _REF.unpack_from(p)
        data = p[_REF.size:]
        if len(data) != n * 2:
            raise ValueError("ref block length mismatch")
        return RefBlock(seq, idx, n, flags, t0, t1, bytes(data))
    if ftype == T_HEARTBEAT:
        if len(p) != _HB.size:
            raise ValueError("heartbeat length")
        return Heartbeat(*_HB.unpack(p))
    if ftype == T_AUDIO_BLOCK:
        seq, idx, n, fs, fmt, flags, t0 = _AUD.unpack_from(p)
        data = p[_AUD.size:]
        width = 2 if fmt == FMT_INT16 else 4 if fmt == FMT_INT32 else 0
        if width == 0 or len(data) != n * width:
            raise ValueError("audio block length mismatch")
        return AudioBlock(seq, idx, n, fs, fmt, flags, t0, bytes(data))
    if ftype == T_HELLO:
        if len(p) != _HELLO.size:
            raise ValueError("hello length")
        did, fw, fs, bits, bs, kind = _HELLO.unpack(p)
        return Hello(did.rstrip(b"\x00").decode("ascii", "replace"),
                     fw.rstrip(b"\x00").decode("ascii", "replace"), fs, bits, bs, kind)
    raise ValueError(f"unknown frame type {ftype}")


class FrameParser:
    """Incremental parser with resynchronisation. feed() returns the typed frames completed by the new bytes."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.frames_ok = 0
        self.crc_errors = 0
        self.bad_frames = 0
        self.bytes_discarded = 0

    def feed(self, data: bytes) -> list[Frame]:
        self._buf.extend(data)
        out: list[Frame] = []
        buf = self._buf
        while True:
            i = buf.find(MAGIC)
            if i < 0:
                keep = 1 if buf.endswith(MAGIC[:1]) else 0
                self.bytes_discarded += len(buf) - keep
                del buf[: len(buf) - keep]
                break
            if i > 0:
                self.bytes_discarded += i
                del buf[:i]
            if len(buf) < _HDR.size:
                break
            _m, ver, ftype, plen = _HDR.unpack_from(buf)
            if ver != VERSION or plen > MAX_PAYLOAD:
                self.bad_frames += 1
                self.bytes_discarded += 1
                del buf[:1]
                continue
            total = _HDR.size + plen + 2
            if len(buf) < total:
                break
            body = bytes(buf[2: _HDR.size + plen])
            (crc,) = struct.unpack_from("<H", buf, _HDR.size + plen)
            if crc != crc16_ccitt_false(body):
                self.crc_errors += 1
                self.bytes_discarded += 1
                del buf[:1]
                continue
            try:
                out.append(_decode(ftype, bytes(buf[_HDR.size: _HDR.size + plen])))
                self.frames_ok += 1
                del buf[:total]
            except (ValueError, struct.error):
                self.bad_frames += 1
                self.bytes_discarded += 1
                del buf[:1]
        return out
