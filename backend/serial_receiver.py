import os
import json
import hashlib
from datetime import datetime, timezone
from frame_parser import parse_reference_block, ReferenceBlock

class ReferenceSessionReceiver:
    def __init__(
        self,
        device_id: str = "SAMAY-ESP32-01",
        firmware_version: str = "0.1.0",
        measurement_interface: str = "ISOLATED-LV-SENSOR-01",
        fs_nominal_hz: int = 1000,
    ):
        self.session_id = f"REF-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        self.device_id = device_id
        self.firmware_version = firmware_version
        self.measurement_interface = measurement_interface
        self.fs_nominal_hz = fs_nominal_hz

        self.start_utc = datetime.now(timezone.utc).isoformat()
        self.end_utc = None
        self.expected_seq = 0
        self.expected_sample_index = 0
        self.total_blocks = 0
        self.total_samples = 0
        self.gaps = []
        self.anomalies = []

        self.session_dir = os.path.join("data", "reference", self.session_id)
        self.blocks_dir = os.path.join(self.session_dir, "raw_blocks")
        os.makedirs(self.blocks_dir, exist_ok=True)
        self.raw_bin_path = os.path.join(self.session_dir, "raw_stream.bin")

    def ingest_frame(self, frame: bytes) -> dict:
        block: ReferenceBlock = parse_reference_block(frame)

        # Detect duplicate, out-of-order, or dropped sequence numbers
        if block.sequence < self.expected_seq:
            msg = f"Duplicate/out-of-order block seq={block.sequence} (expected {self.expected_seq})"
            self.anomalies.append(msg)
            return {"accepted": False, "reason": msg}

        if block.sequence > self.expected_seq:
            gap_entry = {
                "missing_seq_from": self.expected_seq,
                "missing_seq_to": block.sequence - 1,
                "expected_sample_index": self.expected_sample_index,
                "resumed_sample_index": block.first_sample_index,
                "recorded_utc": datetime.now(timezone.utc).isoformat(),
            }
            self.gaps.append(gap_entry)

        # Check clipping (ESP32 12-bit ADC range 0..4095)
        if any(s == 0 or s >= 4095 for s in block.samples):
            self.anomalies.append(f"ADC clipping detected in seq={block.sequence}")

        # Persist raw block & append to contiguous stream
        block_file = os.path.join(self.blocks_dir, f"blk_{block.sequence:06d}.bin")
        with open(block_file, "wb") as bf:
            bf.write(frame)
        with open(self.raw_bin_path, "ab") as sf:
            sf.write(frame)

        self.expected_seq = block.sequence + 1
        self.expected_sample_index = block.first_sample_index + block.sample_count
        self.total_blocks += 1
        self.total_samples += block.sample_count

        return {"accepted": True, "sequence": block.sequence, "samples": block.sample_count}

    def finalize_session(self, clock_sync_source: str = "NTP-LAPTOP-UTC", clock_uncertainty_ms: float = 15.0) -> dict:
        self.end_utc = datetime.now(timezone.utc).isoformat()
        raw_sha256 = None
        if os.path.exists(self.raw_bin_path):
            with open(self.raw_bin_path, "rb") as f:
                raw_sha256 = hashlib.sha256(f.read()).hexdigest()

        manifest = {
            "session_id": self.session_id,
            "device_id": self.device_id,
            "firmware_version": self.firmware_version,
            "measurement_interface": self.measurement_interface,
            "calibration_id": "CAL-PENDING",
            "start_utc": self.start_utc,
            "end_utc": self.end_utc,
            "clock_sync_source": clock_sync_source,
            "clock_uncertainty_ms": clock_uncertainty_ms,
            "sampling_rate_nominal_hz": self.fs_nominal_hz,
            "sampling_rate_estimated_hz": None,
            "total_blocks": self.total_blocks,
            "total_samples": self.total_samples,
            "raw_file_sha256": raw_sha256,
            "gaps": self.gaps,
            "anomalies": self.anomalies,
        }
        manifest_path = os.path.join(self.session_dir, "reference_manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as mf:
            json.dump(manifest, mf, indent=2)

        print(f"[OK] Reference session saved: {manifest_path}")
        return manifest

if __name__ == "__main__":
    # Offline self-test with synthetic gap injection
    from frame_parser import pack_reference_block
    rx = ReferenceSessionReceiver()
    print(rx.ingest_frame(pack_reference_block(0, 0, [2048, 2100, 2150, 2040])))
    # Simulate dropped block seq=1 -> jump straight to seq=2
    print(rx.ingest_frame(pack_reference_block(2, 8, [2050, 2090, 2140, 2030])))
    summary = rx.finalize_session()
    print("Detected gaps:", summary["gaps"])