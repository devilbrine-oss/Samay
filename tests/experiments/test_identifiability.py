"""B5-Q tests: identifiability runner (harness bookkeeping, not real performance)."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from app.experiments import identifiability
from app.experiments._common import IDENTIFIABILITY_TITLE

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _run(tmp_path: Path, engine, **kwargs) -> dict:
    return identifiability.run_identifiability(out_dir=tmp_path, quick=True,
                                               hooks=engine.hooks(), **kwargs)


def test_quick_run_artifacts_labels_and_cis(tmp_path: Path, fake_engine) -> None:
    payload = _run(tmp_path, fake_engine)
    for name in ("identifiability_results.csv", "identifiability_summary.json",
                 "identifiability_curve.png"):
        assert (tmp_path / name).is_file(), name
    assert (tmp_path / "identifiability_curve.png").read_bytes()[:8] == PNG_MAGIC
    assert len(list((tmp_path / "cache").glob("*.json"))) == 2  # one per duration

    assert payload["data_kind"] == "synthetic"
    assert payload["experiment"] == "identifiability"
    assert payload["config_hash"] and payload["seed"] == 42
    assert IDENTIFIABILITY_TITLE == (
        "Identifiability on SYNTHETIC data — not a measured SAMAY result")
    assert [r["duration_s"] for r in payload["by_duration"]] == [60.0, 120.0]

    for row in payload["by_duration"] + payload["trials"]:
        assert row["data_kind"] == "synthetic"
        assert row["config_hash"] == payload["config_hash"]
        assert "seed" in row and "algorithm_version" in row
    for row in payload["by_duration"]:
        assert row["lag_tolerance_s"] == 1.0
        assert row["n_positive"] == 2 and row["n_negative"] == 2
        for block in ("rank1", "far", "frr"):
            b = row[block]
            assert set(b) == {"k", "n", "rate", "wilson_lo", "wilson_hi"}
            assert b["n"] == 2 and 0 <= b["k"] <= b["n"]
            assert 0.0 <= b["wilson_lo"] <= b["rate"] <= b["wilson_hi"] <= 1.0
        # B4-Q summarise_trials output is preserved verbatim alongside our blocks
        assert isinstance(row["matching_evaluation"], list) and row["matching_evaluation"]
    first = payload["by_duration"][0]
    assert first["rank1"]["k"] == 1 and first["far"]["k"] == 1  # fake engine design
    assert first["rank1"]["wilson_lo"] < 0.5 < first["rank1"]["wilson_hi"]

    with (tmp_path / "identifiability_results.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 2
    for row in rows:
        assert row["data_kind"] == "synthetic"
        assert row["config_hash"] and row["seed"]
        assert float(row["rank1_wilson_lo"]) <= float(row["rank1_rate"]) <= float(row["rank1_wilson_hi"])
        assert row["far_n"] == "2" and row["frr_n"] == "2"
    text = (tmp_path / "identifiability_summary.json").read_text(encoding="utf-8")
    assert "NaN" not in text and "Infinity" not in text  # contract: null only
    json.loads(text)


def test_deterministic_for_same_seed(tmp_path: Path, make_fake_engine) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    _run(a, make_fake_engine())
    _run(b, make_fake_engine())
    assert (a / "identifiability_summary.json").read_bytes() == (b / "identifiability_summary.json").read_bytes()
    assert (a / "identifiability_results.csv").read_bytes() == (b / "identifiability_results.csv").read_bytes()


def test_resume_reuses_cache(tmp_path: Path, make_fake_engine) -> None:
    first = _run(tmp_path, make_fake_engine())
    engine = make_fake_engine()
    second = _run(tmp_path, engine)
    assert engine.calls == {"scenario": 0, "extract": 0, "search": 0, "detect": 0}
    assert second["by_duration"] == first["by_duration"]


def test_cache_invalidated_when_seed_changes(tmp_path: Path, make_fake_engine) -> None:
    _run(tmp_path, make_fake_engine())
    engine = make_fake_engine()
    _run(tmp_path, engine, seed=43)
    assert engine.calls["search"] > 0  # signature mismatch => recomputed


def test_no_resume_forces_recompute(tmp_path: Path, make_fake_engine) -> None:
    _run(tmp_path, make_fake_engine())
    engine = make_fake_engine()
    _run(tmp_path, engine, resume=False)
    assert engine.calls["search"] > 0


def test_no_trace_is_inconclusive_not_a_match(tmp_path: Path, make_fake_engine) -> None:
    payload = _run(tmp_path, make_fake_engine(no_trace=True))
    for row in payload["by_duration"]:
        assert row["rank1"]["k"] == 0 and row["far"]["k"] == 0
        assert row["not_searched"] == 4
        assert row["inconclusive"] == 4
    assert all(not t["accepted"] for t in payload["trials"])


@pytest.mark.parametrize("kwargs", [
    {"durations_s": (0.0,)}, {"durations_s": ()}, {"n_positive": -1},
    {"n_positive": 0, "n_negative": 0}, {"reference_duration_s": 10.0},
    {"enf_to_noise_db": ()}, {"lag_tolerance_s": -1.0}, {"n_null": -1},
])
def test_validation(tmp_path: Path, fake_engine, kwargs: dict) -> None:
    params = dict(durations_s=(60.0,), n_positive=1, n_negative=1, reference_duration_s=300.0,
                  enf_to_noise_db=(-10.0,), seed=42, n_null=9, lag_tolerance_s=1.0)
    params.update(kwargs)  # quick=False so the arguments are actually validated
    with pytest.raises(ValueError):
        identifiability.run_identifiability(out_dir=tmp_path, hooks=fake_engine.hooks(), **params)


def test_cli_quick(tmp_path: Path, fake_engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(identifiability, "default_hooks", lambda: fake_engine.hooks())
    assert identifiability.main(["--out-dir", str(tmp_path), "--quick", "--log-level", "WARNING"]) == 0
    assert (tmp_path / "identifiability_summary.json").is_file()
    assert (tmp_path / "identifiability_curve.png").is_file()


def test_real_engine_quick_smoke(tmp_path: Path) -> None:
    """End-to-end with the merged engine; skipped until B3/B4 are present."""
    pytest.importorskip("app.dsp.extraction")
    pytest.importorskip("app.matching.search")
    payload = identifiability.run_identifiability(out_dir=tmp_path, quick=True)
    assert payload["data_kind"] == "synthetic"
    assert (tmp_path / "identifiability_curve.png").is_file()
