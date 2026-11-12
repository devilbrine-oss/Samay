"""B5 tests for result_store: round-trip, atomicity, id safety, concurrency."""
from __future__ import annotations

import threading
from datetime import datetime, timezone

import pytest
from pydantic import BaseModel

from app.services import result_store as rs
from app.services.result_store import FileResultStore, InMemoryResultStore, ResultNotFound


class _Doc(BaseModel):
    x: int
    when: datetime


def test_roundtrip_and_listing(tmp_path):
    store = FileResultStore(tmp_path)
    doc = _Doc(x=7, when=datetime.now(timezone.utc))
    store.save("AN-00000001", "final", doc)
    assert store.exists("AN-00000001", "final")
    assert not store.exists("AN-00000001", "match")
    loaded = store.load("AN-00000001", "final", _Doc)
    assert loaded.x == 7 and loaded.when == doc.when
    store.save("AN-00000002", "job", doc)
    assert store.list_analyses() == ["AN-00000001", "AN-00000002"]


def test_atomic_write_failure_leaves_no_partial_file(tmp_path, monkeypatch):
    store = FileResultStore(tmp_path)
    doc = _Doc(x=1, when=datetime.now(timezone.utc))

    def boom(*a, **k):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(rs.os, "replace", boom)
    with pytest.raises(OSError):
        store.save("AN-00000001", "final", doc)
    d = tmp_path / "AN-00000001"
    assert not (d / "final.json").exists()
    assert list(d.glob("*.tmp")) == []  # temp cleaned up


def test_id_and_name_validation(tmp_path):
    store = FileResultStore(tmp_path)
    doc = _Doc(x=1, when=datetime.now(timezone.utc))
    for bad_id in ("../x", "a/b", "a" * 65, "", "bad id", ".."):
        with pytest.raises(ValueError):
            store.save(bad_id, "final", doc)
    with pytest.raises(ValueError):
        store.save("AN-00000001", "not_an_artifact", doc)
    with pytest.raises(ValueError):
        store.load("../x", "final", _Doc)


def test_result_not_found_is_keyerror(tmp_path):
    store = FileResultStore(tmp_path)
    assert issubclass(ResultNotFound, KeyError)
    with pytest.raises(ResultNotFound):
        store.load("AN-00000001", "final", _Doc)


def test_concurrent_writers(tmp_path):
    store = FileResultStore(tmp_path)
    doc = _Doc(x=1, when=datetime.now(timezone.utc))
    names = sorted(rs._ALLOWED_NAMES)  # 8 allowed names
    errors: list[Exception] = []

    def writer(i: int):
        try:
            store.save(f"AN-{i:08d}", "final", doc)   # different ids, same name
            store.save("AN-shared01", names[i], doc)  # same id, different names
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(store.list_analyses()) == 9
    for name in names:
        assert store.exists("AN-shared01", name)


def test_in_memory_store_roundtrip():
    store = InMemoryResultStore()
    doc = _Doc(x=3, when=datetime.now(timezone.utc))
    store.save("AN-00000001", "quality", doc)
    assert store.load("AN-00000001", "quality", _Doc).x == 3
    assert store.list_analyses() == ["AN-00000001"]
    with pytest.raises(ResultNotFound):
        store.load("AN-00000001", "match", _Doc)
    with pytest.raises(ValueError):
        store.save("../x", "quality", doc)
