"""B8 tests: manifest validation and leakage-proof grouped splitting."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from app.ml.dataset import (
    LeakageError,
    SampleRecord,
    assert_no_leakage,
    group_split,
    load_manifest,
    split_group_labels,
)


def _record(i: int, sessions: int = 8, devices: int = 3) -> SampleRecord:
    session = i % sessions
    return SampleRecord(
        sample_id=f"s{i:04d}", session_id=f"session-{session:03d}",
        device_id=f"dev-{session % devices}", collection_day=f"2026-11-{(session % 28) + 1:02d}",
        environment="indoor", data_kind="synthetic", audio_path=f"synthetic://s{i}",
        label_quality=["usable", "weak", "unusable"][i % 3], edit_truth=[], codec="PCM_WAV",
        known_transformations=["synthetic"])


def test_manifest_json_and_jsonl_roundtrip(tmp_path: Path) -> None:
    records = [_record(i) for i in range(12)]
    payload = [r.to_dict() for r in records]
    (tmp_path / "m.json").write_text(json.dumps(payload), encoding="utf-8")
    (tmp_path / "m.jsonl").write_text("\n".join(json.dumps(p) for p in payload), encoding="utf-8")
    (tmp_path / "wrapped.json").write_text(json.dumps({"samples": payload}), encoding="utf-8")
    for name in ("m.json", "m.jsonl", "wrapped.json"):
        loaded = load_manifest(tmp_path / name)
        assert [r.sample_id for r in loaded] == [r.sample_id for r in records]
        assert all(r.data_kind == "synthetic" for r in loaded)


def test_duplicate_sample_id_rejected(tmp_path: Path) -> None:
    row = _record(0).to_dict()
    (tmp_path / "dup.json").write_text(json.dumps([row, row]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate sample_id"):
        load_manifest(tmp_path / "dup.json")


def test_missing_required_field_rejected(tmp_path: Path) -> None:
    row = _record(0).to_dict()
    del row["session_id"]
    (tmp_path / "bad.json").write_text(json.dumps([row]), encoding="utf-8")
    with pytest.raises(ValueError, match="missing required fields"):
        load_manifest(tmp_path / "bad.json")


@pytest.mark.parametrize("field,value", [
    ("collection_day", "2026-13-40"), ("collection_day", "10-11-2026"),
    ("data_kind", "guessed"), ("label_quality", "genuine"), ("session_id", ""),
])
def test_record_validation(field: str, value: str) -> None:
    payload = _record(0).to_dict()
    payload[field] = value
    with pytest.raises(ValueError):
        SampleRecord(**payload)


def test_edit_truth_validation() -> None:
    payload = _record(0).to_dict()
    payload["edit_truth"] = [{"type": "cut", "t_start_s": 5.0, "t_end_s": 4.0}]
    with pytest.raises(ValueError, match="interval invalid"):
        SampleRecord(**payload)
    payload["edit_truth"] = [{"type": "cut", "t_start_s": 5.0}]
    with pytest.raises(ValueError, match="missing"):
        SampleRecord(**payload)


@pytest.mark.parametrize("seed", list(range(10)))
def test_group_split_property_no_session_overlap(seed: int) -> None:
    """Property test over random manifests: whole sessions never straddle sets."""
    rng = np.random.default_rng(seed)
    n_sessions = int(rng.integers(4, 20))
    records = []
    index = 0
    for session in range(n_sessions):
        for _ in range(int(rng.integers(1, 7))):  # several windows per recording
            record = _record(index, sessions=n_sessions)
            record.session_id = f"session-{session:03d}"
            record.sample_id = f"s{index:04d}"
            records.append(record)
            index += 1
    split = group_split(records, seed=seed)
    sets = {name: {r.session_id for r in split[name]} for name in ("train", "val", "test")}
    assert sets["train"] and sets["val"] and sets["test"]
    assert not (sets["train"] & sets["val"])
    assert not (sets["train"] & sets["test"])
    assert not (sets["val"] & sets["test"])
    assert sum(len(v) for v in split.values()) == len(records)
    assert_no_leakage(split)
    again = group_split(records, seed=seed)
    assert {k: [r.sample_id for r in v] for k, v in split.items()} == {
        k: [r.sample_id for r in v] for k, v in again.items()}  # deterministic


def test_holdout_devices_forces_whole_devices_to_test() -> None:
    records = [_record(i, sessions=12, devices=4) for i in range(60)]
    split = group_split(records, seed=3, holdout_devices=["dev-3"])
    assert {r.device_id for r in split["test"]} == {"dev-3"}
    assert "dev-3" not in {r.device_id for r in split["train"]}
    assert "dev-3" not in {r.device_id for r in split["val"]}
    # train/val may still share the remaining devices (only whole GROUPS move here),
    # so the invariant is session-disjointness + the held-out device never leaves test.
    assert_no_leakage(split, forbid=("session_id",))


def test_deliberate_leak_is_detected() -> None:
    records = [_record(i) for i in range(24)]
    split = group_split(records, seed=5)
    leaked = split["test"][0]
    split["train"].append(leaked)  # same sample AND same session in two sets
    with pytest.raises(LeakageError):
        assert_no_leakage(split)


def test_device_and_day_leak_detected_when_forbidden() -> None:
    records = [_record(i, sessions=12, devices=2) for i in range(48)]
    split = group_split(records, seed=5)  # grouped by session: devices may repeat
    assert_no_leakage(split)  # session-disjoint is satisfied
    with pytest.raises(LeakageError, match="device_id"):
        assert_no_leakage(split, forbid=("device_id",))


def test_split_validation() -> None:
    with pytest.raises(ValueError, match="at least 3"):
        split_group_labels(["a", "a", "b"])
    with pytest.raises(ValueError, match="test_fraction"):
        split_group_labels(["a", "b", "c"], test_fraction=0.0)
    with pytest.raises(ValueError, match="holdout"):
        split_group_labels(["a", "b", "c"], holdout_groups=["a", "b", "c"])
    with pytest.raises(ValueError, match="group_key"):
        group_split([_record(i) for i in range(24)], group_key="audio_path")
