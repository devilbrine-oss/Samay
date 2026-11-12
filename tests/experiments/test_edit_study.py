"""B5-Q tests: edit-study runner (harness bookkeeping, not real performance)."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from app.experiments import edit_study
from app.experiments._common import EDIT_STUDY_TITLE

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _run(tmp_path: Path, engine, **kwargs) -> dict:
    return edit_study.run_edit_study(n_unedited=2, n_cut=2, n_splice=2, n_speed=2,
                                     out_dir=tmp_path, quick=True, hooks=engine.hooks(), **kwargs)


def test_quick_run_artifacts_labels_and_scores(tmp_path: Path, fake_engine) -> None:
    payload = _run(tmp_path, fake_engine)
    for name in ("edit_study_results.csv", "edit_study_summary.json", "edit_study.png"):
        assert (tmp_path / name).is_file(), name
    assert (tmp_path / "edit_study.png").read_bytes()[:8] == PNG_MAGIC
    assert EDIT_STUDY_TITLE == "Edit detection on SYNTHETIC data — not a measured SAMAY result"

    assert payload["data_kind"] == "synthetic"
    assert payload["tolerance_s"] == 1.0
    assert payload["config_hash"] and payload["seed"] == 42
    assert payload["detector_validated"] is False  # never claim a validated detector

    for row in payload["scenarios"] + payload["misses"] + payload["false_alarm_events"]:
        assert row["data_kind"] == "synthetic"
        assert row["tolerance_s"] == 1.0
        assert row["config_hash"] == payload["config_hash"]
    assert len(payload["scenarios"]) == 8

    for kind, scores in payload["per_type"].items():
        assert scores["tolerance_s"] == 1.0
        assert scores["precision_denominator"] == scores["tp"] + scores["fp"]
        assert scores["recall_denominator"] == scores["tp"] + scores["fn"]
        assert 0.0 <= scores["f1"] <= 1.0
    # fake engine detects every splice/speed with a 0.2 s offset (inside tolerance)
    assert payload["per_type"]["splice"]["f1"] == pytest.approx(1.0)
    assert payload["per_type"]["speed"]["f1"] == pytest.approx(1.0)
    assert payload["per_type"]["unedited"]["fp"] == 2

    far = payload["false_alarms_unedited"]
    assert far["n_false"] == 2 and far["n_scenarios"] == 2
    assert far["total_duration_s"] == pytest.approx(240.0)
    assert far["total_duration_min"] == pytest.approx(4.0)
    assert far["per_minute"] == pytest.approx(0.5)  # 2 alarms / 4 minutes

    # misses are reported honestly, with the scenario parameters that explain them
    assert payload["misses"], "the fake engine skips the first cut; it must be reported"
    for miss in payload["misses"]:
        assert miss["type"] == "cut" and miss["kind"] == "cut"
        assert "params" in miss and "note" in miss
        assert miss["t_end_s"] >= miss["t_start_s"]

    with (tmp_path / "edit_study_results.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 8
    assert all(r["data_kind"] == "synthetic" and r["tolerance_s"] == "1.0" for r in rows)
    text = (tmp_path / "edit_study_summary.json").read_text(encoding="utf-8")
    assert "NaN" not in text and "Infinity" not in text
    json.loads(text)


def test_tolerance_is_applied_before_scoring(tmp_path: Path, make_fake_engine) -> None:
    strict = edit_study.run_edit_study(n_unedited=0, n_cut=2, n_splice=0, n_speed=0,
                                       tolerance_s=0.0, out_dir=tmp_path / "strict",
                                       quick=True, hooks=make_fake_engine(skip_cuts="none").hooks())
    loose = edit_study.run_edit_study(n_unedited=0, n_cut=2, n_splice=0, n_speed=0,
                                      tolerance_s=1.0, out_dir=tmp_path / "loose",
                                      quick=True, hooks=make_fake_engine(skip_cuts="none").hooks())
    # detections are 0.2 s late: point events need tolerance > 0 to match
    assert strict["per_type"]["cut"]["tp"] == 0
    assert loose["per_type"]["cut"]["tp"] == 2
    assert strict["tolerance_s"] == 0.0 and loose["tolerance_s"] == 1.0


def test_deterministic_for_same_seed(tmp_path: Path, make_fake_engine) -> None:
    _run(tmp_path / "a", make_fake_engine())
    _run(tmp_path / "b", make_fake_engine())
    assert (tmp_path / "a" / "edit_study_summary.json").read_bytes() == (
        tmp_path / "b" / "edit_study_summary.json").read_bytes()


def test_no_trace_yields_no_events_and_all_misses(tmp_path: Path, make_fake_engine) -> None:
    payload = _run(tmp_path, make_fake_engine(no_trace=True))
    assert payload["overall"]["tp"] == 0
    assert payload["overall"]["fn"] == sum(len(s) for s in [[1], [1], [1], [1], [1], [1]])
    assert all(not r["trace_available"] for r in payload["scenarios"])
    assert payload["false_alarms_unedited"]["per_minute"] == 0.0


@pytest.mark.parametrize("kwargs", [
    {"n_unedited": -1}, {"n_cut": -1}, {"tolerance_s": -1.0},
    {"duration_s": 0.0}, {"reference_duration_s": 10.0},
])
def test_validation(tmp_path: Path, fake_engine, kwargs: dict) -> None:
    params = dict(n_unedited=1, n_cut=1, n_splice=1, n_speed=1, tolerance_s=1.0,
                  duration_s=120.0, reference_duration_s=600.0)
    params.update(kwargs)  # quick=False so the arguments are actually validated
    with pytest.raises(ValueError):
        edit_study.run_edit_study(out_dir=tmp_path, hooks=fake_engine.hooks(), **params)


def test_all_zero_counts_rejected(tmp_path: Path, fake_engine) -> None:
    with pytest.raises(ValueError, match="at least one scenario"):
        edit_study.run_edit_study(n_unedited=0, n_cut=0, n_splice=0, n_speed=0,
                                  out_dir=tmp_path, hooks=fake_engine.hooks())


def test_cli_quick(tmp_path: Path, fake_engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(edit_study, "default_hooks", lambda: fake_engine.hooks())
    assert edit_study.main(["--out-dir", str(tmp_path), "--quick", "--log-level", "WARNING"]) == 0
    assert (tmp_path / "edit_study_summary.json").is_file()
    assert (tmp_path / "edit_study.png").is_file()


def test_real_engine_quick_smoke(tmp_path: Path) -> None:
    """End-to-end with the merged engine; skipped until B3/B5 are present."""
    pytest.importorskip("app.dsp.extraction")
    pytest.importorskip("app.detection.event_detection")
    payload = edit_study.run_edit_study(n_unedited=2, n_cut=2, n_splice=2, n_speed=2,
                                        out_dir=tmp_path, quick=True)
    assert payload["data_kind"] == "synthetic"
    assert (tmp_path / "edit_study.png").is_file()
