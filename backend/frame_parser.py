import struct
import zlib
from dataclasses import dataclass
from typing import List

MAGIC_BYTES = b"SM"
PROTOCOL_VERSION = 1
HEADER_FORMAT = "!2sBBIIHH"  # magic(2), ver(1), flags(1), seq(4), first_idx(4), count(2), crc16(2)
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)  # 16 bytes
MAX_SAMPLES_PER_BLOCK = 2048

@dataclass
class ReferenceBlock:
    protocol_version: int
    flags: int
    sequence: int
    first_sample_index: int
    sample_count: int
    samples: List[int]

def crc16_ccitt(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFF

def pack_reference_block(sequence: int, first_sample_index: int, samples: List[int], flags: int = 0) -> bytes:
    """Packs uint16 ADC samples into a versioned SAMAY binary frame."""
    count = len(samples)
    if count == 0 or count > MAX_SAMPLES_PER_BLOCK:
        raise ValueError(f"Invalid sample count: {count}")

    payload = struct.pack(f"!{count}H", *samples)
    header_no_crc = struct.pack(
        "!2sBBIIH",
        MAGIC_BYTES,
        PROTOCOL_VERSION,
        flags,
        sequence,
        first_sample_index,
        count,
    )
    checksum = crc16_ccitt(header_no_crc + payload)
    header = struct.pack(
        HEADER_FORMAT,
        MAGIC_BYTES,
        PROTOCOL_VERSION,
        flags,
        sequence,
        first_sample_index,
        count,
        checksum,
    )
    return header + payload

def parse_reference_block(frame: bytes) -> ReferenceBlock:
    """Validates frame header, length, protocol version, and checksum."""
    if len(frame) < HEADER_SIZE:
        raise ValueError("Frame shorter than header size")

    magic, ver, flags, seq, first_idx, count, expected_crc = struct.unpack(
        HEADER_FORMAT, frame[:HEADER_SIZE]
    )

    if magic != MAGIC_BYTES:
        raise ValueError(f"Invalid magic bytes: {magic!r}")
    if ver != PROTOCOL_VERSION:
        raise ValueError(f"Unsupported protocol version: {ver}")
    if count == 0 or count > MAX_SAMPLES_PER_BLOCK:
        raise ValueError(f"Invalid sample count: {count}")

    expected_len = HEADER_SIZE + (count * 2)
    if len(frame) != expected_len:
        raise ValueError(f"Payload length mismatch: got {len(frame)}, expected {expected_len}")

    payload = frame[HEADER_SIZE:]
    header_no_crc = struct.pack("!2sBBIIH", magic, ver, flags, seq, first_idx, count)
    actual_crc = crc16_ccitt(header_no_crc + payload)

    if actual_crc != expected_crc:
        raise ValueError(f"CRC mismatch: got {actual_crc:#06x}, expected {expected_crc:#06x}")

    samples = list(struct.unpack(f"!{count}H", payload))
    return ReferenceBlock(
        protocol_version=ver,
        flags=flags,
        sequence=seq,
        first_sample_index=first_idx,
        sample_count=count,
        samples=samples,
    )