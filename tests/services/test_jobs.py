"""B5 tests for JobManager. Workers never kill the pool; no sleeps > 1 s."""
from __future__ import annotations

import re
import time
import types as _types
import typing as _t
from datetime import datetime, timezone

import pytest
from annotated_types import Ge, Gt
from pydantic import BaseModel

from app.schemas.science import FinalResult, JobStatus
from app.schemas.api import ExamineRequest
from app.services import science_services as ss
from app.services.jobs import JobManager
from app.services.result_store import InMemoryResultStore


# --- contract-model factory (fills required fields we don't care about) ------
def _mk(model_cls, **over):
    data = dict(over)
    for name, f in model_cls.model_fields.items():
        if name in data or not f.is_required():
            continue
        data[name] = _fill(name, f)
    return model_cls.model_validate(data)


def _fill(name, f):
    ann, args, origin = f.annotation, _t.get_args(f.annotation), _t.get_origin(f.annotation)
    if origin in (_t.Union, _types.UnionType):
        if type(None) in args:
            return None
        ann = args[0]; args = _t.get_args(ann); origin = _t.get_origin(ann)
    if origin is _t.Literal:
        return args[0]
    if isinstance(ann, type) and issubclass(ann, BaseModel):
        return _mk(ann)
    if origin in (list, set, frozenset):
        return []
    if origin is tuple:
        return ()
    if origin is dict:
        return {}
    if ann is datetime:
        return datetime.now(timezone.utc)
    if ann is bool:
        return False
    if ann in (int, float):
        v = 0 if ann is int else 0.0
        for m in f.metadata:
            if isinstance(m, Gt):
                v = m.gt + (1 if ann is int else 0.5)
            elif isinstance(m, Ge):
                v = m.ge
        return v
    if ann is str:
        return "AN-00000001" if name == "analysis_id" else "x"
    return None


_TERMINAL = {"completed", "inconclusive", "failed"}


def _wait(mgr: JobManager, aid: str) -> JobStatus:
    for _ in range(200):  # <= 2 s total, 10 ms granularity
        job = mgr.get(aid)
        if job.state in _TERMINAL:
            return job
        time.sleep(0.01)
    raise AssertionError(f"job {aid} did not finish: {mgr.get(aid)}")


@pytest.fixture
def mgr():
    store = InMemoryResultStore()
    m = JobManager(store, max_workers=2)
    yield m, store
    m.shutdown()


def _req() -> ExamineRequest:
    return ExamineRequest(audio_path="a.wav", reference_source="ref.csv")


def test_submit_completed(mgr, monkeypatch):
    m, store = mgr
    monkeypatch.setattr(ss, "run_examination",
                        lambda req, st, aid, progress=None: _mk(FinalResult, status="CONSISTENT_WITH_CLAIMED_INTERVAL"))
    job = m.submit_examination(_req())
    assert re.fullmatch(r"AN-[0-9a-f]{8}", job.analysis_id)
    assert job.state == "pending"
    assert store.exists(job.analysis_id, "request")
    done = _wait(m, job.analysis_id)
    assert done.state == "completed" and done.final_status == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    assert done.progress == 1.0 and done.stage == "verdict"
    assert store.exists(job.analysis_id, "final")


@pytest.mark.parametrize("status,state", [("INCONCLUSIVE", "inconclusive"),
                                          ("TECHNICAL_FAILURE", "failed"),
                                          ("EDIT_INDICATORS", "completed")])
def test_status_mapping(mgr, monkeypatch, status, state):
    m, _ = mgr
    monkeypatch.setattr(ss, "run_examination",
                        lambda req, st, aid, progress=None: _mk(FinalResult, status=status))
    done = _wait(m, m.submit_examination(_req()).analysis_id)
    assert done.state == state and done.final_status == status


def test_worker_exception_produces_failed_job_and_pool_survives(mgr, monkeypatch):
    m, store = mgr

    def crash(req, st, aid, progress=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(ss, "run_examination", crash)
    bad = _wait(m, m.submit_examination(_req()).analysis_id)
    assert bad.state == "failed" and bad.final_status == "TECHNICAL_FAILURE"
    assert store.exists(bad.analysis_id, "final")
    # pool still alive
    monkeypatch.setattr(ss, "run_examination",
                        lambda req, st, aid, progress=None: _mk(FinalResult, status="CONSISTENT_WITH_CLAIMED_INTERVAL"))
    good = _wait(m, m.submit_examination(_req()).analysis_id)
    assert good.state == "completed"


def test_progress_callback_updates_job(mgr, monkeypatch):
    m, _ = mgr

    def fake(req, st, aid, progress=None):
        progress("extraction", 0.35, None)
        progress("reference_search", 0.8, None)
        return _mk(FinalResult, status="CONSISTENT_WITH_CLAIMED_INTERVAL")

    monkeypatch.setattr(ss, "run_examination", fake)
    done = _wait(m, m.submit_examination(_req()).analysis_id)
    assert done.state == "completed" and done.progress == 1.0


def test_get_unknown_raises_keyerror(mgr):
    m, _ = mgr
    with pytest.raises(KeyError):
        m.get("AN-ffffffff")
