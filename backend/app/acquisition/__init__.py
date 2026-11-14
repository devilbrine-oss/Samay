"""Laptop-side acquisition: wire protocol, ingestor, simulator, sessions, transports (E3).

The ESP32 firmware itself belongs to Engineer 01 (``firmware/esp32/``); everything
here runs on the laptop and speaks the same byte protocol.
"""
from __future__ import annotations

from app.acquisition.device_monitor import DeviceMonitor
from app.acquisition.protocol import (
    FLAG_CLIP, FLAG_OVERRUN, FLAG_RESET, FrameParser, Hello, Heartbeat, RefBlock,
    crc16_ccitt_false, encode_audio_block, encode_frame, encode_heartbeat, encode_hello,
    encode_ref_block,
)
from app.acquisition.reference_ingest import IngestStats, ReferenceIngestor
from app.acquisition.session_manager import SessionManager
from app.acquisition.simulator import FaultPlan, SimulatedDevice

__all__ = [
    "DeviceMonitor", "FLAG_CLIP", "FLAG_OVERRUN", "FLAG_RESET", "FaultPlan", "FrameParser",
    "Hello", "Heartbeat", "IngestStats", "RefBlock", "ReferenceIngestor", "SessionManager",
    "SimulatedDevice", "crc16_ccitt_false", "encode_audio_block", "encode_frame",
    "encode_heartbeat", "encode_hello", "encode_ref_block",
]
