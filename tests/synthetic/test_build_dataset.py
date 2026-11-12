"""Tests for app.synthetic.build_dataset (--quick, small fs)."""
from __future__ import annotations

import hashlib
import json

import pytest

from app.synthetic.build_dataset import build


def _hash_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("synthetic_build1")
    # Use small fs (2000) so the build completes quickly; --quick mode
    manifest = build(out, seed=42, fs=2000, quick=True)
    return out, manifest


def test_manifest_present(built):
    out, manifest = built
    assert (out / "manifest.json").exists()
    m = json.loads((out / "manifest.json").read_text())
    assert m["data_kind"] == "synthetic"
    assert m["seed"] == 42
    assert "A_original" in m["scenarios"]


def test_all_scenarios_have_audio_and_truth(built):
    out, manifest = built
    for sc in manifest["scenarios"]:
        sc_dir = out / sc
        assert sc_dir.is_dir(), sc
        assert (sc_dir / "audio.wav").exists(), sc
        assert (sc_dir / "truth.json").exists(), sc


def test_truth_keys(built):
    out, manifest = built
    required = {
        "scenario_id", "data_kind", "seed", "audio_file", "reference_session_id",
        "true_start_utc", "true_duration_s", "claimed_interval_utc",
        "harmonics", "enf_to_noise_db", "edits", "expected_status_hint",
    }
    for sc in manifest["scenarios"]:
        truth = json.loads((out / sc / "truth.json").read_text())
        missing = required - set(truth.keys())
        assert not missing, (sc, missing)
        assert truth["data_kind"] == "synthetic"
        assert truth["scenario_id"] == sc
        assert isinstance(truth["edits"], list)


def test_edited_scenarios_record_edits(built):
    out, manifest = built
    for sc in ("B_edited_cut", "B2_edited_splice", "B3_speed"):
        truth = json.loads((out / sc / "truth.json").read_text())
        assert len(truth["edits"]) >= 1, sc
        e = truth["edits"][0]
        assert e["type"] in ("cut", "insert", "splice", "speed_change")
        for k in ("type", "t_start_s", "t_end_s", "params"):
            assert k in e


def test_c_wrong_claim_interval_differs(built):
    out, _ = built
    a = json.loads((out / "A_original" / "truth.json").read_text())
    c = json.loads((out / "C_wrong_claim" / "truth.json").read_text())
    assert a["claimed_interval_utc"] is None
    assert c["claimed_interval_utc"] is not None
    assert c["claimed_interval_utc"] != a["true_start_utc"]
    assert c["true_start_utc"] == a["true_start_utc"]


def test_d_no_enf_has_no_harmonics(built):
    out, _ = built
    d = json.loads((out / "D_no_enf" / "truth.json").read_text())
    assert d["harmonics"] == []


def test_determinism(tmp_path):
    # Two builds with the same seed -> identical audio.wav bytes
    out1 = tmp_path / "b1"
    out2 = tmp_path / "b2"
    build(out1, seed=99, fs=2000, quick=True)
    build(out2, seed=99, fs=2000, quick=True)
    h1 = _hash_file(out1 / "A_original" / "audio.wav")
    h2 = _hash_file(out2 / "A_original" / "audio.wav")
    assert h1 == h2
    # Different seeds -> different
    out3 = tmp_path / "b3"
    build(out3, seed=100, fs=2000, quick=True)
    h3 = _hash_file(out3 / "A_original" / "audio.wav")
    assert h1 != h3
