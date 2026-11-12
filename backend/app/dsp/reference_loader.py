"""SAMAY reference data loaders (CONTRACT v1.0 §2.1/§2.2, batch B2-Q).

Pure loaders: read, validate, REPORT. Sample data is never repaired,
interpolated or bridged. Integrity problems become human-readable strings in
``RawReferenceSession.load_warnings`` / ``FrequencyTrace.meta["warnings"]``.

No estimation happens here (that is B2-D). Complexity:
load_reference_session  O(n_blocks + n_samples), vectorised ADC range check;
load_reference_trace_csv O(n_rows log n_rows) (sort) + vectorised binning.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.dsp.types import DataKind, FrequencyTrace, RawBlock, RawReferenceSession

# All §2.1 manifest keys are required EXCEPT data_kind, which defaults to
# "measured" when absent or null (per B2-Q spec). end_utc / raw_file_sha256
# are required keys but their values may be null. Unknown keys are preserved.
_MANIFEST_REQUIRED: tuple[str, ...] = (
    "session_id", "device_id", "firmware_version", "measurement_interface",
    "calibration_id", "sample_dtype", "adc_bits", "fs_nominal_hz",
    "start_utc", "end_utc", "clock_sync_source", "clock_uncertainty_ms",
    "anchor_sample_index", "anchor_utc", "raw_file_sha256", "notes",
)
_DATA_KINDS = {"live", "measured", "synthetic", "placeholder"}
_BLOCK_REQUIRED_INT: tuple[str, ...] = ("seq", "sample_index", "n_samples", "flags", "offset_samples")
_BLOCK_OPTIONAL_INT: tuple[str, ...] = ("ticks_us_start", "ticks_us_end", "host_utc_ns", "host_monotonic_ns")


def _read_manifest(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ValueError(f"missing manifest.json: {path}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"manifest.json is not valid JSON: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("manifest.json must contain a JSON object")
    for key in _MANIFEST_REQUIRED:
        if key not in manifest:
            raise ValueError(f"manifest.json missing required key: {key}")
    dk = manifest.get("data_kind")
    if dk is None:
        dk = "measured"
    if dk not in _DATA_KINDS:
        raise ValueError(f"manifest.json data_kind invalid: {dk!r} (allowed: {sorted(_DATA_KINDS)})")
    if manifest["sample_dtype"] != "uint16_le":
        raise ValueError(f"manifest.json sample_dtype must be 'uint16_le', got {manifest['sample_dtype']!r}")
    adc_bits = manifest["adc_bits"]
    if not isinstance(adc_bits, int) or isinstance(adc_bits, bool) or not (1 <= adc_bits <= 16):
        raise ValueError(f"manifest.json adc_bits must be an int in 1..16, got {adc_bits!r}")
    fs = manifest["fs_nominal_hz"]
    if not isinstance(fs, (int, float)) or isinstance(fs, bool) or not np.isfinite(fs) or fs <= 0:
        raise ValueError(f"manifest.json fs_nominal_hz must be a finite number > 0, got {fs!r}")
    if not isinstance(manifest["session_id"], str) or not manifest["session_id"]:
        raise ValueError("manifest.json session_id must be a non-empty string")
    if not isinstance(manifest["device_id"], str):
        raise ValueError("manifest.json device_id must be a string")
    asi = manifest["anchor_sample_index"]
    if not isinstance(asi, int) or isinstance(asi, bool) or asi < 0:
        raise ValueError(f"manifest.json anchor_sample_index must be an int >= 0, got {asi!r}")
    return manifest


def _read_blocks(path: Path) -> list[RawBlock]:
    """Parse blocks.jsonl in arrival order. Blank lines skipped. Malformed
    JSON or missing/invalid required fields raise ValueError naming the line."""
    if not path.is_file():
        raise ValueError(f"missing blocks.jsonl: {path}")
    blocks: list[RawBlock] = []
    with path.open("r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"blocks.jsonl line {lineno}: invalid JSON ({exc})") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"blocks.jsonl line {lineno}: expected a JSON object")
            vals: dict[str, Any] = {}
            for key in _BLOCK_REQUIRED_INT:
                if key not in obj:
                    raise ValueError(f"blocks.jsonl line {lineno}: missing required field {key}")
                v = obj[key]
                if not isinstance(v, int) or isinstance(v, bool):
                    raise ValueError(f"blocks.jsonl line {lineno}: field {key} must be an int, got {v!r}")
                vals[key] = v
            for key in _BLOCK_OPTIONAL_INT:
                v = obj.get(key)
                if v is not None and (not isinstance(v, int) or isinstance(v, bool)):
                    raise ValueError(f"blocks.jsonl line {lineno}: field {key} must be an int or null, got {v!r}")
                vals[key] = v
            for key in ("sample_index", "n_samples", "flags", "offset_samples"):
                if vals[key] < 0:
                    raise ValueError(f"blocks.jsonl line {lineno}: field {key} must be >= 0, got {vals[key]}")
            blocks.append(RawBlock(**vals))
    return blocks


def _integrity_warnings(blocks: list[RawBlock], samples: np.ndarray, adc_bits: int) -> list[str]:
    """Report-only integrity checks (a)-(f) from the batch spec. Never repairs."""
    w: list[str] = []
    prev: RawBlock | None = None
    for b in blocks:  # loop over blocks, never over samples
        if prev is not None:
            if b.seq == prev.seq:
                w.append(f"duplicate seq: {b.seq} (arrival order preserved)")
            elif b.seq < prev.seq:
                w.append(f"non-monotonic seq: {prev.seq} -> {b.seq}")
            expected = prev.sample_index + prev.n_samples
            if b.sample_index > expected:
                w.append(f"gap: seq {prev.seq}->{b.seq}, missing {b.sample_index - expected} samples")
            elif b.sample_index < expected:
                w.append(f"overlap: seq {prev.seq}->{b.seq}, {expected - b.sample_index} samples overlap")
            if (
                b.ticks_us_start is not None
                and prev.ticks_us_end is not None
                and b.ticks_us_start < prev.ticks_us_end
            ):
                w.append(
                    f"ticks_us backwards: seq {prev.seq}->{b.seq} "
                    f"({prev.ticks_us_end} -> {b.ticks_us_start} us)"
                )
        if (
            b.ticks_us_start is not None
            and b.ticks_us_end is not None
            and b.ticks_us_end < b.ticks_us_start
        ):
            w.append(f"ticks_us_end before ticks_us_start within seq {b.seq}")
        if b.flags & 4:
            w.append(f"device reset flagged before seq {b.seq} (flags={b.flags})")
        prev = b
    max_counts = (1 << adc_bits) - 1
    n_over = int(np.count_nonzero(samples > max_counts))  # vectorised, no per-sample loop
    if n_over:
        w.append(f"{n_over} ADC samples exceed {adc_bits}-bit range (> {max_counts} counts)")
    return w


def load_reference_session(session_dir: str | Path) -> RawReferenceSession:
    """Load a raw reference session directory (CONTRACT §2.1).

    Reads manifest.json (required keys enforced; ValueError names the missing
    key), blocks.jsonl (arrival order; ValueError names malformed line), and
    samples.bin (uint16 little-endian). Verifies sum(n_samples) == file length
    in samples. A partial LAST block is truncated in metadata with a warning
    (sample data untouched); any other size mismatch raises ValueError.
    Integrity problems (seq order, gaps, overlaps, ticks backwards, reset
    flags, out-of-range ADC counts) are appended to load_warnings, never
    repaired. Handles 14,400 blocks (2 h @ 2 kHz) in well under 2 s.
    """
    root = Path(session_dir)
    if not root.is_dir():
        raise ValueError(f"reference session directory not found: {root}")
    manifest = _read_manifest(root / "manifest.json")
    blocks = _read_blocks(root / "blocks.jsonl")
    samples_path = root / "samples.bin"
    if not samples_path.is_file():
        raise ValueError(f"missing samples.bin: {samples_path}")
    samples = np.fromfile(samples_path, dtype="<u2")

    warnings: list[str] = []
    if samples_path.stat().st_size % 2:
        warnings.append("samples.bin byte length is odd; trailing byte ignored by the uint16 reader")

    total = sum(b.n_samples for b in blocks)
    n_file = int(samples.size)
    if n_file != total:
        before_last = total - blocks[-1].n_samples if blocks else 0
        if blocks and n_file < total and before_last <= n_file:
            kept = n_file - before_last
            warnings.append(
                f"partial last block: seq {blocks[-1].seq} declared {blocks[-1].n_samples} samples "
                f"but only {kept} are present in samples.bin; block metadata truncated (data untouched)"
            )
            if kept > 0:
                blocks[-1].n_samples = kept
            else:
                blocks.pop()
        else:
            raise ValueError(
                f"samples.bin contains {n_file} samples but blocks.jsonl declares {total}; "
                "refusing to guess (only a partial last block is tolerated)"
            )
    if not blocks:
        warnings.append("session contains no acquisition blocks")

    warnings.extend(_integrity_warnings(blocks, samples, int(manifest["adc_bits"])))

    dk = manifest.get("data_kind")
    if dk is None:
        dk = "measured"
    return RawReferenceSession(
        session_id=manifest["session_id"],
        device_id=manifest["device_id"],
        samples=samples,
        blocks=blocks,
        manifest=manifest,
        data_kind=dk,
        load_warnings=warnings,
    )


def load_reference_trace_csv(
    path: str | Path,
    *,
    step_s: float = 1.0,
    session_id: str | None = None,
    data_kind: DataKind = "measured",
) -> FrequencyTrace:
    """Load a pre-recorded reference trace CSV (CONTRACT §2.2) onto a uniform grid.

    Required columns: timestamp_utc (ISO-8601; naive timestamps assumed UTC,
    offsets converted to UTC), frequency_hz. Optional: quality_score, snr_db.
    Rows are sorted by timestamp; exact duplicate timestamps are dropped
    keeping the first (noted in meta["warnings"]). Non-finite or non-positive
    frequencies are NOT dropped silently: their bins are marked invalid and
    counted in meta. Unparseable timestamps are counted/warned and excluded
    (they cannot be placed on the grid).

    Grid: starts at the first timestamp floored to the whole second; bin i
    covers [i*step_s, (i+1)*step_s). t_s[i] = (i + 0.5)*step_s are bin CENTRES
    relative to t0_utc (CONTRACT §1 window-centre convention). Bin value =
    mean of valid rows in the bin; a bin containing any invalid-frequency row
    is forced invalid (conservative). Empty bins stay invalid — no
    interpolation, no bridging. sigma_hz = within-bin sample std (ddof=1) of
    valid rows where >= 2 valid rows and the bin is valid, else NaN.
    quality: optional quality_score in [0,1] used as-is; values in (1,100]
    treated as percent (/100); anything else clipped to [0,1] with a warning;
    per-bin mean; 1.0 when the column is absent; 0.0 on invalid bins.
    snr_db: per-bin mean of finite values when the column is present.

    Returns FrequencyTrace(kind="reference", harmonic=1, t0_utc=grid start).
    Empty / fully unusable CSV -> empty trace with t0_utc=None and warnings.
    session_id defaults to the file stem. meta always contains source_kind=
    "prerecorded_trace", session_id, n_rows (rows read), warnings, plus counts.
    """
    step = float(step_s)
    if not np.isfinite(step) or step <= 0:
        raise ValueError(f"step_s must be a finite number > 0, got {step_s!r}")
    if data_kind not in _DATA_KINDS:
        raise ValueError(f"data_kind invalid: {data_kind!r}")
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"reference trace CSV not found: {p}")
    df = pd.read_csv(p)
    for col in ("timestamp_utc", "frequency_hz"):
        if col not in df.columns:
            raise ValueError(f"reference trace CSV missing required column: {col}")

    warnings: list[str] = []
    n_rows = int(len(df))
    sid = session_id if session_id is not None else p.stem
    has_q = "quality_score" in df.columns
    has_snr = "snr_db" in df.columns

    work = pd.DataFrame({
        "ts": pd.to_datetime(df["timestamp_utc"], utc=True, errors="coerce"),
        "freq": pd.to_numeric(df["frequency_hz"], errors="coerce").to_numpy(dtype=np.float64),
    })
    if has_q:
        work["q"] = pd.to_numeric(df["quality_score"], errors="coerce").to_numpy(dtype=np.float64)
    if has_snr:
        work["snr"] = pd.to_numeric(df["snr_db"], errors="coerce").to_numpy(dtype=np.float64)

    n_bad_ts = int(work["ts"].isna().sum())
    if n_bad_ts:
        warnings.append(
            f"{n_bad_ts} rows have unparseable timestamps; excluded from binning (counted, not silently dropped)"
        )
    work = work.loc[work["ts"].notna()]
    work = work.sort_values("ts", kind="stable")
    dup = work["ts"].duplicated(keep="first")
    n_dup = int(dup.sum())
    if n_dup:
        warnings.append(f"dropped {n_dup} duplicate timestamps (kept first occurrence)")
    work = work.loc[~dup]

    meta: dict[str, Any] = {
        "source_kind": "prerecorded_trace",
        "session_id": sid,
        "n_rows": n_rows,
        "n_invalid_timestamp_rows": n_bad_ts,
        "n_duplicate_timestamp_rows": n_dup,
        "warnings": warnings,
    }

    if len(work) == 0:
        warnings.append("no usable rows; returning empty reference trace")
        meta.update({"n_rows_binned": 0, "n_invalid_frequency_rows": 0,
                     "n_bins": 0, "n_empty_bins": 0, "n_invalid_bins": 0})
        return FrequencyTrace(
            kind="reference", t_s=np.empty(0), freq_hz=np.empty(0),
            sigma_hz=np.empty(0), quality=np.empty(0), valid=np.empty(0, dtype=bool),
            step_s=step, t0_utc=None, harmonic=1, data_kind=data_kind, meta=meta,
        )

    t0 = work["ts"].iloc[0].floor("s")
    rel = (work["ts"] - t0).dt.total_seconds().to_numpy(dtype=np.float64)
    n_bins = int(np.floor(rel[-1] / step)) + 1  # rel sorted ascending; last = max
    idx = np.floor(rel / step).astype(np.int64)

    f = work["freq"].to_numpy(dtype=np.float64)
    good = np.isfinite(f) & (f > 0)
    n_bad_f = int(np.count_nonzero(~good))
    if n_bad_f:
        warnings.append(
            f"{n_bad_f} rows have non-finite or non-positive frequency_hz; their bins are marked invalid"
        )

    sums = np.bincount(idx[good], weights=f[good], minlength=n_bins)
    counts = np.bincount(idx[good], minlength=n_bins)
    bad_counts = np.bincount(idx[~good], minlength=n_bins)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(counts > 0, sums / np.maximum(counts, 1), np.nan)

    # Two-pass within-bin variance (numerically stable around ~50 Hz).
    sigma = np.full(n_bins, np.nan, dtype=np.float64)
    m2 = counts >= 2
    if np.any(m2):
        dev = f[good] - mean[idx[good]]
        ss = np.bincount(idx[good], weights=dev * dev, minlength=n_bins)
        sigma[m2] = np.sqrt(np.maximum(ss[m2] / (counts[m2] - 1), 0.0))

    valid = (counts > 0) & (bad_counts == 0)
    freq_out = np.where(valid, mean, np.nan)
    sigma_out = np.where(valid, sigma, np.nan)

    if has_q:
        q = work["q"].to_numpy(dtype=np.float64)
        qf = q[np.isfinite(q)]
        scale = 1.0
        if qf.size:
            qmax, qmin = float(qf.max()), float(qf.min())
            if qmax > 1.0:
                if qmax <= 100.0 and qmin >= 0.0:
                    scale = 100.0
                    warnings.append("quality_score appears to be 0..100; normalised to 0..1 by /100")
                else:
                    warnings.append("quality_score outside 0..1 (and not 0..100); clipped to 0..1")
        qn = np.clip(q / scale, 0.0, 1.0)  # NaN stays NaN
        qgood = good & np.isfinite(qn)
        qsum = np.bincount(idx[qgood], weights=qn[qgood], minlength=n_bins)
        qcnt = np.bincount(idx[qgood], minlength=n_bins)
        with np.errstate(invalid="ignore", divide="ignore"):
            qmean = np.where(qcnt > 0, qsum / np.maximum(qcnt, 1), 1.0)
        quality = np.where(valid, qmean, 0.0)
    else:
        quality = np.where(valid, 1.0, 0.0)

    snr_out: np.ndarray | None = None
    if has_snr:
        s = work["snr"].to_numpy(dtype=np.float64)
        sg = good & np.isfinite(s)
        ssum = np.bincount(idx[sg], weights=s[sg], minlength=n_bins)
        scnt = np.bincount(idx[sg], minlength=n_bins)
        with np.errstate(invalid="ignore", divide="ignore"):
            smean = np.where(scnt > 0, ssum / np.maximum(scnt, 1), np.nan)
        snr_out = np.where(valid, smean, np.nan)

    meta.update({
        "n_rows_binned": int(len(work)),
        "n_invalid_frequency_rows": n_bad_f,
        "n_bins": n_bins,
        "n_empty_bins": int(np.count_nonzero(counts == 0)),
        "n_invalid_bins": int(np.count_nonzero(~valid)),
    })
    t_s = (np.arange(n_bins, dtype=np.float64) + 0.5) * step
    return FrequencyTrace(
        kind="reference", t_s=t_s, freq_hz=freq_out, sigma_hz=sigma_out,
        quality=quality, valid=valid, step_s=step, t0_utc=t0.to_pydatetime(),
        harmonic=1, snr_db=snr_out, data_kind=data_kind, meta=meta,
    )
