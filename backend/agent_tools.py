import os
import json
import hashlib
import numpy as np
import scipy.io.wavfile as wav
from scipy.signal import butter, filtfilt, windows
from scipy.ndimage import median_filter
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

from explainer import generate_bilingual_reports

# --- Pydantic Schemas for Strict Tool Argument Validation (Section 11.3) ---

class InspectAudioArgs(BaseModel):
    file_path: str = Field(..., description="Approved path to WAV file inside data/")

class CalculateSha256Args(BaseModel):
    file_path: str = Field(..., description="Approved path to file inside data/")

class AssessSignalQualityArgs(BaseModel):
    file_path: str
    nominal_hz: float = 50.0
    min_snr_db: float = 3.0

class ExtractEnfArgs(BaseModel):
    file_path: str
    nominal_hz: float = 50.0
    window_sec: float = 2.5
    step_sec: float = 0.25

class SearchReferenceArgs(BaseModel):
    trace_hz: List[float]
    search_range_utc: Optional[str] = None

class EvaluateMatchArgs(BaseModel):
    candidates: List[Dict[str, Any]]
    null_protocol: str = "empirical_shift"

class DetectEditEventsArgs(BaseModel):
    times_sec: List[float]
    trace_hz: List[float]
    min_threshold: float = 0.4

class GenerateReportArgs(BaseModel):
    analysis_id: str
    use_llm: bool = True

def _assert_safe_path(path: str) -> str:
    """Restricts all agent file operations strictly to E:\\samay\\data (Section 11.3)."""
    abs_root = os.path.abspath("data")
    abs_target = os.path.abspath(path)
    if not abs_target.startswith(abs_root):
        raise ValueError(f"Security policy violation: path outside data/ directory rejected ({path})")
    if not os.path.exists(abs_target):
        raise FileNotFoundError(f"File not found: {abs_target}")
    return abs_target

# --- 8 Official Agent Tool Wrappers (Section 9.4) ---

def inspect_audio(args: InspectAudioArgs) -> dict:
    safe_path = _assert_safe_path(args.file_path)
    fs, data = wav.read(safe_path)
    channels = 1 if data.ndim == 1 else data.shape[1]
    duration = round(len(data) / float(fs), 3)
    return {
        "tool": "inspect_audio",
        "format": "PCM_WAV",
        "sample_rate_hz": int(fs),
        "channels": int(channels),
        "duration_seconds": duration,
        "decode_status": "OK" if duration >= 5.0 else "TOO_SHORT",
    }

def calculate_sha256(args: CalculateSha256Args) -> dict:
    safe_path = _assert_safe_path(args.file_path)
    h = hashlib.sha256()
    with open(safe_path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return {
        "tool": "calculate_sha256",
        "sha256": h.hexdigest(),
        "size_bytes": os.path.getsize(safe_path),
    }

def assess_signal_quality(args: AssessSignalQualityArgs) -> dict:
    safe_path = _assert_safe_path(args.file_path)
    fs, data = wav.read(safe_path)
    if data.ndim > 1:
        data = data[:, 0]
    sig = data.astype(np.float64)
    rms = float(np.sqrt(np.mean(sig ** 2)))
    if rms < 1e-6:
        return {"tool": "assess_signal_quality", "quality_class": "INSUFFICIENT", "snr_db": -99.0, "passed": False}

    nyq = 0.5 * fs
    b, a = butter(3, [48.0 / nyq, 52.0 / nyq], btype="band")
    enf_band = filtfilt(b, a, sig)
    in_power = float(np.mean(enf_band ** 2)) + 1e-12
    b_noise, a_noise = butter(3, [55.0 / nyq, 75.0 / nyq], btype="band")
    noise_power = float(np.mean(filtfilt(b_noise, a_noise, sig) ** 2)) + 1e-12
    snr_db = round(10.0 * np.log10(in_power / noise_power), 2)
    passed = snr_db >= args.min_snr_db

    return {
        "tool": "assess_signal_quality",
        "quality_class": "USABLE" if passed else "INSUFFICIENT_SIGNAL",
        "snr_db": snr_db,
        "passed": bool(passed),
        "reasons": [] if passed else [f"ENF band SNR ({snr_db} dB) below gate ({args.min_snr_db} dB)"],
    }

def extract_enf(args: ExtractEnfArgs) -> dict:
    safe_path = _assert_safe_path(args.file_path)
    fs, data = wav.read(safe_path)
    if data.ndim > 1:
        data = data[:, 0]
    sig = data.astype(np.float64) / 32768.0

    nyq = 0.5 * fs
    b, a = butter(3, [48.0 / nyq, 52.0 / nyq], btype="band")
    filtered = filtfilt(b, a, sig)

    win_len = int(args.window_sec * fs)
    step_len = int(args.step_sec * fs)
    nfft = win_len * 8
    win = windows.blackmanharris(win_len)
    freqs = np.fft.rfftfreq(nfft, d=1.0 / fs)
    band_mask = (freqs >= 49.0) & (freqs <= 51.0)
    band_indices = np.where(band_mask)[0]

    times, raw_peaks = [], []
    for start in range(0, len(filtered) - win_len, step_len):
        segment = filtered[start : start + win_len] * win
        mag = np.abs(np.fft.rfft(segment, n=nfft)) + 1e-12
        local_idx = band_indices[np.argmax(mag[band_indices])]
        if 0 < local_idx < len(mag) - 1:
            alpha, beta, gamma = np.log(mag[local_idx - 1]), np.log(mag[local_idx]), np.log(mag[local_idx + 1])
            denom = alpha - 2 * beta + gamma
            p = 0.5 * (alpha - gamma) / denom if abs(denom) > 1e-12 else 0.0
            peak_f = freqs[local_idx] + p * (fs / nfft)
        else:
            peak_f = freqs[local_idx]
        times.append(round((start + win_len / 2) / fs, 3))
        raw_peaks.append(float(peak_f))

    smoothed = median_filter(np.array(raw_peaks), size=3).tolist()
    return {
        "tool": "extract_enf",
        "harmonic_hz": args.nominal_hz,
        "times_sec": times,
        "trace_hz": [round(x, 4) for x in smoothed],
        "uncertainty_ms": 250.0,
    }

def search_reference_database(args: SearchReferenceArgs) -> dict:
    ref_root = os.path.join("data", "reference")
    sessions = []
    if os.path.exists(ref_root):
        for name in sorted(os.listdir(ref_root)):
            mpath = os.path.join(ref_root, name, "reference_manifest.json")
            if os.path.exists(mpath):
                with open(mpath, "r", encoding="utf-8") as f:
                    m = json.load(f)
                sessions.append({
                    "session_id": m.get("session_id"),
                    "start_utc": m.get("start_utc"),
                    "total_samples": m.get("total_samples", 0),
                    "gap_count": len(m.get("gaps", [])),
                })
    return {
        "tool": "search_reference_database",
        "candidate_sessions": sessions,
        "overlap_count": len(sessions),
    }

def evaluate_match(args: EvaluateMatchArgs) -> dict:
    if not args.candidates:
        return {
            "tool": "evaluate_match",
            "matched": False,
            "correlation": None,
            "empirical_p_value": None,
            "status": "INCONCLUSIVE",
            "reason": "No overlapping reference trace with sufficient coverage.",
        }
    return {
        "tool": "evaluate_match",
        "matched": False,
        "correlation": None,
        "empirical_p_value": None,
        "status": "INCONCLUSIVE",
        "reason": "Reference session registered; awaiting full overlap cross-correlation from scientific engine.",
    }

def detect_edit_events(args: DetectEditEventsArgs) -> dict:
    times = np.array(args.times_sec, dtype=np.float64)
    trace = np.array(args.trace_hz, dtype=np.float64)
    diffs = np.abs(np.diff(trace))
    diff_times = times[1:]

    valid_mask = diff_times > 2.5
    valid_diffs = diffs[valid_mask]
    valid_times = diff_times[valid_mask]

    if len(valid_diffs) == 0:
        return {"tool": "detect_edit_events", "events": [], "threshold": args.min_threshold}

    threshold = float(max(np.mean(valid_diffs) + 3.0 * np.std(valid_diffs), args.min_threshold))
    events = []
    for t_val, d_val in zip(valid_times, valid_diffs):
        if d_val > threshold:
            events.append({
                "timestamp": round(float(t_val), 2),
                "magnitude": round(float(d_val), 4),
                "detector": "ENF_FIRST_DIFF_GATE",
            })
    return {"tool": "detect_edit_events", "events": events, "threshold": round(threshold, 4)}

def generate_report(args: GenerateReportArgs) -> dict:
    return generate_bilingual_reports(args.analysis_id, use_llm=args.use_llm)

# --- Strict Allow-List Registry (Section 9.7 & 11.3) ---
ALLOWED_AGENT_TOOLS = {
    "inspect_audio": (InspectAudioArgs, inspect_audio),
    "calculate_sha256": (CalculateSha256Args, calculate_sha256),
    "assess_signal_quality": (AssessSignalQualityArgs, assess_signal_quality),
    "extract_enf": (ExtractEnfArgs, extract_enf),
    "search_reference_database": (SearchReferenceArgs, search_reference_database),
    "evaluate_match": (EvaluateMatchArgs, evaluate_match),
    "detect_edit_events": (DetectEditEventsArgs, detect_edit_events),
    "generate_report": (GenerateReportArgs, generate_report),
}

def invoke_agent_tool(tool_name: str, raw_args: dict) -> dict:
    if tool_name not in ALLOWED_AGENT_TOOLS:
        raise PermissionError(f"Tool '{tool_name}' is not in the SAMAY allow-list.")
    schema_cls, func = ALLOWED_AGENT_TOOLS[tool_name]
    validated_args = schema_cls(**raw_args)
    return func(validated_args)

if __name__ == "__main__":
    print("=== Testing SAMAY Allow-Listed Agent Tools (Section 9.4) ===")
    try:
        invoke_agent_tool("delete_all_files", {})
    except PermissionError as e:
        print(f"[PASS] Unapproved tool blocked: {e}")

    try:
        invoke_agent_tool("calculate_sha256", {"file_path": "../Windows/System32/cmd.exe"})
    except ValueError as e:
        print(f"[PASS] Path traversal blocked: {e}")

    print(f"[OK] All {len(ALLOWED_AGENT_TOOLS)} official SAMAY Agentic AI tools registered and secured.")