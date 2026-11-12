"""Manifest-driven, leakage-proof dataset handling for SAMAY ML (B8).

Units: all times are seconds on the OUTPUT audio timeline. ``collection_day`` is
an ISO date string (YYYY-MM-DD).

Leakage policy (non-negotiable):
  * Whole groups (a recording session by default) go to exactly ONE split.
    Windows of one recording are never spread across train/val/test.
  * ``holdout_devices`` forces every group touching those devices into test.
  * Labels come from objective signal criteria or manual review. A label is
    NEVER inferred from a match result: "genuine" is not an ML target.

No I/O happens except in :func:`load_manifest`; nothing here touches raw audio.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

import numpy as np

logger = logging.getLogger(__name__)

DATA_KINDS: tuple[str, ...] = ("synthetic", "measured")
QUALITY_LABELS: tuple[str, ...] = ("usable", "weak", "unusable")
SPLITS: tuple[str, ...] = ("train", "val", "test")
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REQUIRED_FIELDS: tuple[str, ...] = (
    "sample_id", "session_id", "device_id", "collection_day",
    "environment", "data_kind", "audio_path", "codec",
)


class LeakageError(ValueError):
    """Raised when a split shares a forbidden grouping key across sets."""


@dataclass
class SampleRecord:
    """One recording (not one window) in the ML manifest."""
    sample_id: str
    session_id: str
    device_id: str
    collection_day: str
    environment: str
    data_kind: str
    audio_path: str
    label_quality: Optional[str] = None
    edit_truth: Optional[list[dict]] = None
    codec: str = "PCM_WAV"
    known_transformations: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        for name in REQUIRED_FIELDS:
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"SampleRecord.{name} must be a non-empty string, got {value!r}")
        if not _DAY_RE.match(self.collection_day):
            raise ValueError(f"collection_day must be YYYY-MM-DD, got {self.collection_day!r}")
        try:
            datetime.strptime(self.collection_day, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"collection_day is not a real date: {self.collection_day!r}") from exc
        if self.data_kind not in DATA_KINDS:
            raise ValueError(f"data_kind must be one of {DATA_KINDS}, got {self.data_kind!r}")
        if self.label_quality is not None and self.label_quality not in QUALITY_LABELS:
            raise ValueError(
                f"label_quality must be one of {QUALITY_LABELS} or None, got {self.label_quality!r}"
            )
        if not isinstance(self.known_transformations, list) or any(
            not isinstance(t, str) for t in self.known_transformations
        ):
            raise ValueError("known_transformations must be a list of strings")
        if self.edit_truth is not None:
            if not isinstance(self.edit_truth, list):
                raise ValueError("edit_truth must be a list of dicts or None")
            for event in self.edit_truth:
                if not isinstance(event, dict):
                    raise ValueError("each edit_truth entry must be a dict")
                for key in ("type", "t_start_s", "t_end_s"):
                    if key not in event:
                        raise ValueError(f"edit_truth entry missing {key!r}: {event!r}")
                start, end = float(event["t_start_s"]), float(event["t_end_s"])
                if not (np.isfinite(start) and np.isfinite(end)) or end < start:
                    raise ValueError(f"edit_truth interval invalid: {event!r}")

    def to_dict(self) -> dict:
        return {
            "sample_id": self.sample_id, "session_id": self.session_id,
            "device_id": self.device_id, "collection_day": self.collection_day,
            "environment": self.environment, "data_kind": self.data_kind,
            "audio_path": self.audio_path, "label_quality": self.label_quality,
            "edit_truth": self.edit_truth, "codec": self.codec,
            "known_transformations": list(self.known_transformations),
        }


def load_manifest(path: str | Path) -> list[SampleRecord]:
    """Read a JSON array / {"samples": [...]} / JSONL manifest into SampleRecords.

    Extra keys are ignored (manifests carry generator metadata). Required fields
    are validated by SampleRecord. Duplicate ``sample_id`` is rejected.

    Raises:
        FileNotFoundError, ValueError (malformed file, missing field, duplicate id).
    """
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"manifest not found: {source}")
    text = source.read_text(encoding="utf-8")
    rows: list[Any]
    if source.suffix.lower() in (".jsonl", ".ndjson"):
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        try:
            payload = json.loads(text)
        except ValueError:
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        else:
            if isinstance(payload, dict):
                payload = payload.get("samples")
            if not isinstance(payload, list):
                raise ValueError(f"manifest must be a JSON array or {{'samples': [...]}}, got {source}")
            rows = payload

    records: list[SampleRecord] = []
    seen: set[str] = set()
    known = set(SampleRecord.__dataclass_fields__)
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"manifest row {index} is not an object")
        missing = [name for name in REQUIRED_FIELDS if name not in row]
        if missing:
            raise ValueError(f"manifest row {index} missing required fields: {missing}")
        record = SampleRecord(**{k: v for k, v in row.items() if k in known})
        if record.sample_id in seen:
            raise ValueError(f"duplicate sample_id in manifest: {record.sample_id!r}")
        seen.add(record.sample_id)
        records.append(record)
    logger.info("loaded %d records from %s", len(records), source)
    return records


def split_group_labels(
    group_labels: Sequence[str],
    *,
    test_fraction: float = 0.25,
    val_fraction: float = 0.15,
    seed: int = 42,
    holdout_groups: Optional[Iterable[str]] = None,
) -> dict[str, np.ndarray]:
    """Deterministically assign whole groups to train/val/test; return row indices.

    Proportions are applied to the number of GROUPS (not samples), which is the
    only way to keep group sizes from biasing the split. At least one group is
    kept in every split. ``holdout_groups`` are forced into test first.

    Raises:
        ValueError: bad fractions, fewer than 3 distinct groups, or a holdout set
            that leaves no room for train/val.
    """
    labels = np.asarray(list(group_labels), dtype=object)
    if labels.size == 0:
        raise ValueError("group_labels is empty")
    for name, value in (("test_fraction", test_fraction), ("val_fraction", val_fraction)):
        if not np.isfinite(value) or not 0.0 < float(value) < 1.0:
            raise ValueError(f"{name} must be in (0, 1), got {value!r}")
    if test_fraction + val_fraction >= 1.0:
        raise ValueError("test_fraction + val_fraction must be < 1")

    unique = sorted({str(g) for g in labels.tolist()})
    if len(unique) < 3:
        raise ValueError(f"need at least 3 distinct groups for a 3-way split, got {len(unique)}")
    holdout = {str(g) for g in (holdout_groups or ())}
    unknown = sorted(holdout - set(unique))
    if unknown:
        raise ValueError(f"holdout groups not present in the data: {unknown}")

    pool = [g for g in unique if g not in holdout]
    if len(pool) < 2:
        raise ValueError("holdout leaves fewer than 2 groups for train/val")
    order = list(np.asarray(pool, dtype=object)[np.random.default_rng(seed).permutation(len(pool))])

    n_test_extra = max(0, int(round(test_fraction * len(unique))) - len(holdout))
    n_val = max(1, int(round(val_fraction * len(unique))))
    n_test_extra = min(n_test_extra, max(0, len(pool) - n_val - 1))
    n_val = min(n_val, len(pool) - n_test_extra - 1)

    assignment = {
        "test": sorted(holdout) + order[:n_test_extra],
        "val": order[n_test_extra:n_test_extra + n_val],
        "train": order[n_test_extra + n_val:],
    }
    for a in SPLITS:
        for b in SPLITS:
            if a < b and set(assignment[a]) & set(assignment[b]):
                raise LeakageError(f"internal split error: {a}/{b} share groups")
    if not all(assignment[s] for s in SPLITS):
        raise ValueError(f"could not form three non-empty splits from {len(unique)} groups")
    return {s: np.flatnonzero(np.isin(labels, np.asarray(assignment[s], dtype=object)))
            for s in SPLITS}


def group_split(
    records: Sequence[SampleRecord],
    *,
    group_key: str = "session_id",
    test_fraction: float = 0.25,
    val_fraction: float = 0.15,
    seed: int = 42,
    holdout_devices: Optional[Iterable[str]] = None,
) -> dict[str, list[SampleRecord]]:
    """Split whole recordings by a grouping key, never windows.

    Args:
        records: manifest records.
        group_key: "session_id" (default), "device_id" or "collection_day".
        test_fraction/val_fraction: proportions of GROUPS.
        seed: deterministic shuffle seed.
        holdout_devices: devices forced entirely into test (any group touching
            one of these devices goes to test as a whole).

    Returns:
        {"train": [...], "val": [...], "test": [...]} with zero group overlap.

    Raises:
        ValueError: unknown group_key, too few groups, or invalid fractions.
    """
    if group_key not in ("session_id", "device_id", "collection_day"):
        raise ValueError(f"unsupported group_key: {group_key!r}")
    if not records:
        raise ValueError("records is empty")
    labels = [str(getattr(r, group_key)) for r in records]
    holdout_groups: set[str] = set()
    if holdout_devices:
        devices = {str(d) for d in holdout_devices}
        holdout_groups = {labels[i] for i, r in enumerate(records) if str(r.device_id) in devices}
    indices = split_group_labels(labels, test_fraction=test_fraction, val_fraction=val_fraction,
                                 seed=seed, holdout_groups=holdout_groups)
    split = {s: [records[int(i)] for i in indices[s]] for s in SPLITS}
    assert_no_leakage(split, forbid=(group_key,))
    logger.info("group_split by %s: %s", group_key,
                {s: (len(split[s]), len({getattr(r, group_key) for r in split[s]})) for s in SPLITS})
    return split


def assert_no_leakage(split: dict, *, forbid: Sequence[str] = ("session_id",)) -> None:
    """Verify that no forbidden key (and no sample_id) is shared across splits.

    Args:
        split: {"train": [...], "val": [...], "test": [...]} of SampleRecord.
        forbid: keys that must be disjoint. Default ("session_id",) — the standard
            grouped protocol. Pass ("session_id", "device_id", "collection_day")
            for the strict device/day-disjoint protocol.

    Raises:
        LeakageError: a duplicate sample_id, or any forbidden key overlap.
    """
    for name in SPLITS:
        if name not in split:
            raise ValueError(f"split is missing {name!r}")
    seen: dict[str, str] = {}
    for name in SPLITS:
        for record in split[name]:
            if record.sample_id in seen:
                raise LeakageError(
                    f"sample_id {record.sample_id!r} appears in both {seen[record.sample_id]} and {name}"
                )
            seen[record.sample_id] = name
    for key in forbid:
        values = {name: {str(getattr(r, key)) for r in split[name]} for name in SPLITS}
        for a in SPLITS:
            for b in SPLITS:
                if a >= b:
                    continue
                shared = sorted(values[a] & values[b])
                if shared:
                    raise LeakageError(f"{key} leaks between {a} and {b}: {shared[:5]}")
