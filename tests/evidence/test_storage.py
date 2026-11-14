"""Tests for app.evidence.storage (path safety, atomic writes, hashing)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from app.evidence.storage import (
    evidence_dir, from_relative, make_read_only, sha256_file, stream_to_file, to_relative,
    write_atomic,
)
from app.evidence.validation import EvidenceError


def test_evidence_dir_validates_the_id(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    assert evidence_dir("EV-20261111-120000-ab12") == tmp_path / "evidence" / "EV-20261111-120000-ab12"
    for bad in ("../x", "", "a/b", "EV-2026*"):
        with pytest.raises(ValueError):
            evidence_dir(bad)


def test_relative_paths_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    target = tmp_path / "evidence" / "EV-20261111-120000-ab12" / "original" / "clip.wav"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"x")
    rel = to_relative(target)
    assert rel == "evidence/EV-20261111-120000-ab12/original/clip.wav"
    assert "\\" not in rel
    assert from_relative(rel) == target.resolve()


@pytest.mark.parametrize("raw", [
    "/etc/passwd", "..\\x", "../outside.wav", "evidence/../../outside.wav", "~/x", "C:/Windows/x.wav",
])
def test_from_relative_rejects_escapes(tmp_path, monkeypatch, raw):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    with pytest.raises(ValueError):
        from_relative(raw)


def test_from_relative_rejects_a_symlink_escape(tmp_path, monkeypatch):
    root = tmp_path / "data"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.wav").write_bytes(b"x")
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(root))
    link = root / "link"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):  # pragma: no cover - Windows without privilege
        pytest.skip("symlinks are not available in this environment")
    with pytest.raises(ValueError):
        from_relative("link/secret.wav")


def test_to_relative_refuses_paths_outside_the_root(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    with pytest.raises(ValueError):
        to_relative(tmp_path / "elsewhere.txt")


def test_stream_to_file_hashes_and_counts(tmp_path):
    payload = [b"abc", b"defg"]
    sha, size = stream_to_file(payload, tmp_path / "out.bin", max_bytes=100)
    assert size == 7
    assert sha == hashlib.sha256(b"abcdefg").hexdigest()
    assert (tmp_path / "out.bin").read_bytes() == b"abcdefg"


def test_stream_to_file_enforces_the_cap_and_removes_the_partial_file(tmp_path):
    with pytest.raises(EvidenceError) as exc:
        stream_to_file([b"x" * 50, b"y" * 60], tmp_path / "big.bin", max_bytes=100)
    assert exc.value.code == "FILE_TOO_LARGE"
    assert not (tmp_path / "big.bin").exists()


def test_stream_to_file_rejects_an_empty_stream(tmp_path):
    with pytest.raises(EvidenceError) as exc:
        stream_to_file([], tmp_path / "empty.bin", max_bytes=10)
    assert exc.value.code == "DECODE_FAILURE"
    assert not (tmp_path / "empty.bin").exists()


def test_write_atomic_replaces_without_leaving_temp_files(tmp_path):
    target = tmp_path / "nested" / "file.json"
    write_atomic(target, b'{"a": 1}')
    assert target.read_text(encoding="utf-8") == '{"a": 1}'
    write_atomic(target, b'{"a": 2}')
    assert target.read_text(encoding="utf-8") == '{"a": 2}'
    assert [p.name for p in target.parent.iterdir()] == ["file.json"]


def test_sha256_file_matches_hashlib(tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(b"samay")
    assert sha256_file(path) == hashlib.sha256(b"samay").hexdigest()


def test_make_read_only_is_best_effort(tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(b"x")
    make_read_only(path)  # must never raise, even where chmod is a no-op
    assert path.exists()
