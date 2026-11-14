"""B5 route tests with TestClient + stub engines. No sleeps > 1 s."""
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import time
import types as _types
import typing as _t
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile as sf
from annotated_types import Ge, Gt
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.dsp.extraction import ExtractionArtifacts
from app.dsp.types import FrequencyTrace
from app.main import create_app
from app.schemas.science import (
    EditResult, ExtractionResult, FinalResult, MatchResult, QualityResult, ReferenceResult,
    TraceModel,
)
from app.schemas.api import ExamineRequest
from app.services import science_services as ss
from app.services.result_store import InMemoryResultStore


# --- contract-model factory (duplicated; see test_jobs.py) --------------------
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


_T0 = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)


def _ftrace(n=10, harmonic=2, kind="audio_fused"):
    return FrequencyTrace(
        kind=kind, t_s=np.arange(n) + 0.5, freq_hz=np.full(n, 50.0),
        sigma_hz=np.full(n, 0.002), quality=np.ones(n), valid=np.ones(n, dtype=bool),
        step_s=1.0, t0_utc=_T0, harmonic=harmonic, data_kind="synthetic", meta={},
    )


def _artifacts(quality_class="usable"):
    harmonic = _ftrace(harmonic=2, kind="audio_harmonic")
    return ExtractionArtifacts(
        harmonic_traces={2: harmonic}, fused=_ftrace(), fusion_weights={2: 1.0},
        disagreement_mask=np.zeros(len(harmonic), dtype=bool),
        quality={
            "quality_class": quality_class, "enf_detected": quality_class == "usable",
            "usable_harmonics": [2] if quality_class == "usable" else [],
            "harmonic_quality": [], "clipping_ratio": 0.0, "valid_window_fraction": 1.0,
            "reason_codes": [], "reasons": [],
        },
        work_fs_hz={2: 240.0},
    )


def _wav_bytes(seconds: float = 0.2, fs: int = 8000) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, np.zeros(int(seconds * fs), dtype=np.float64), fs, format="WAV")
    return buf.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    ss._REF_CACHE.clear()
    sf.write(tmp_path / "audio.wav", np.zeros(3 * 8000, dtype=np.float64), 8000)
    (tmp_path / "ref.csv").write_text(
        "timestamp_utc,frequency_hz\n2026-11-10T10:00:00Z,50.0\n", encoding="utf-8")
    monkeypatch.setattr(ss, "extract_enf_array", Mock(side_effect=lambda a, c: _artifacts()))
    monkeypatch.setattr(ss, "select_match_trace", lambda ex: (_ftrace(), "stub"))
    monkeypatch.setattr(ss, "process_reference", Mock(return_value=_mk(ReferenceResult)))
    monkeypatch.setattr(ss, "evaluate_match", Mock(return_value=_mk(MatchResult)))
    monkeypatch.setattr(ss, "_detect_edits_from_trace", Mock(return_value=_mk(EditResult)))
    monkeypatch.setattr(ss, "decide_verdict", lambda **k: _mk(FinalResult, status="CONSISTENT_WITH_CLAIMED_INTERVAL"))
    store = InMemoryResultStore()
    app = create_app(store=store)
    with TestClient(app) as c:
        yield c, store, tmp_path


def _examine(client, root, **over):
    body = {"audio_path": str(root / "audio.wav"), "reference_source": str(root / "ref.csv"), **over}
    return client.post("/api/science/examine", json=body)


def _poll(client, aid):
    for _ in range(100):  # <= 1 s
        job = client.get(f"/api/science/jobs/{aid}").json()
        if job["state"] in {"completed", "inconclusive", "failed"}:
            return job
        time.sleep(0.01)
    raise AssertionError("job did not finish in 1 s")


def test_examine_poll_and_all_artifacts(client):
    c, store, root = client
    r = _examine(c, root)
    assert r.status_code == 202
    aid = r.json()["analysis_id"]
    job = _poll(c, aid)
    assert job["state"] == "completed" and job["final_status"] == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    for name in ("quality", "extraction", "reference", "match", "edits", "final"):
        assert c.get(f"/api/analysis/{aid}/{name}").status_code == 200, name
    assert c.get(f"/api/analysis/{aid}/final").json()["status"] == "CONSISTENT_WITH_CLAIMED_INTERVAL"


def test_404_analysis_not_found_and_result_not_ready(client):
    c, store, root = client
    assert c.get("/api/science/jobs/AN-ffffffff").status_code == 404
    assert c.get("/api/science/jobs/AN-ffffffff").json()["error"]["code"] == "ANALYSIS_NOT_FOUND"
    assert c.get("/api/analysis/AN-ffffffff/quality").json()["error"]["code"] == "ANALYSIS_NOT_FOUND"
    store.save("AN-000000aa", "request",
               ExamineRequest(audio_path=str(root / "audio.wav"), reference_source=str(root / "ref.csv")))
    r = c.get("/api/analysis/AN-000000aa/match")
    assert r.status_code == 404 and r.json()["error"]["code"] == "RESULT_NOT_READY"


def test_path_traversal_rejected(client):
    c, _, root = client
    r = _examine(c, root, audio_path="../evil.wav")
    assert r.status_code == 400 and r.json()["error"]["code"] == "PATH_NOT_ALLOWED"
    r = _examine(c, root, audio_path="/etc/passwd")
    assert r.status_code == 400 and r.json()["error"]["code"] == "PATH_NOT_ALLOWED"


def test_bad_config_key_422_invalid_config(client):
    c, _, root = client
    r = _examine(c, root, extraction={"definitely_not_a_real_key": 1})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_CONFIG"


def test_cors_and_openapi_and_health(client):
    c, _, _ = client
    r = c.get("/api/health", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert c.get("/openapi.json").status_code == 200
    assert c.get("/api/science/demo-scenarios").json() == []


def test_upload_audio_and_range_requests(client):
    c, store, root = client
    payload = _wav_bytes()
    r = c.post("/api/science/upload-audio", files={"file": ("evidence.wav", payload, "audio/wav")})
    assert r.status_code == 200
    body = r.json()
    assert body["sha256"] == hashlib.sha256(payload).hexdigest()
    assert body["size_bytes"] == len(payload) and body["original_name"] == "evidence.wav"
    up = Path(body["audio_path"])
    assert up.is_file() and up.parent == root / "uploads"
    assert up.suffix == ".wav" and "evidence" not in up.name  # uuid name, not client's
    # seed a request so the audio route can serve it, then exercise Range
    store.save("AN-000000bb", "request",
               ExamineRequest(audio_path=str(up), reference_source=str(root / "ref.csv")))
    full = c.get("/api/analysis/AN-000000bb/audio")
    assert full.status_code == 200 and full.headers["accept-ranges"] == "bytes"
    part = c.get("/api/analysis/AN-000000bb/audio", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206
    assert len(part.content) == 100
    assert part.headers["content-range"].startswith("bytes 0-99/")


def test_upload_rejects_bad_extension(client):
    c, _, _ = client
    r = c.post("/api/science/upload-audio", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 400 and r.json()["error"]["code"] == "UNSUPPORTED_AUDIO"


def test_reference_trace_window(client):
    c, _, root = client
    t0 = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)
    tm = _mk(TraceModel, t_s=[0.5, 1.5, 2.5], freq_hz=[50.0, 50.01, 50.02],
             valid=[True, True, True], t0_utc=t0, step_s=1.0, harmonic=1)
    ref = _mk(ReferenceResult, session_id="REF-WIN-1", trace=tm,
              data_kind="measured", source_kind="prerecorded_trace")
    ss._write_reference_cache("REF-WIN-1", ref)
    r = c.get("/api/reference/REF-WIN-1/trace")
    assert r.status_code == 200 and r.json()["n_points"] == 3
    r = c.get("/api/reference/REF-WIN-1/trace",
              params={"start": "2026-11-10T10:00:00+00:00", "end": "2026-11-10T10:00:02+00:00"})
    assert r.status_code == 200 and r.json()["n_points"] == 2  # [t, t+step) semantics, no interpolation
    assert c.get("/api/reference/REF-NOPE/trace").status_code == 404


@pytest.mark.slow
def test_synthetic_scenario_a_end_to_end(tmp_path, monkeypatch):
    """Optional integration: only runs when real engines + B1 generator are merged."""
    if ss.extract_enf_array is None or ss.decide_verdict is None:
        pytest.skip("real engines not merged")
    import importlib.util
    if importlib.util.find_spec("app.synthetic.build_dataset") is None:
        pytest.skip("B1 generator not merged")
    backend = Path(__file__).resolve().parents[2] / "backend"
    synth = tmp_path / "synthetic"
    try:
        subprocess.run([sys.executable, "-m", "app.synthetic.build_dataset", "--quick",
                        "--out", str(synth)], cwd=backend, check=True,
                       capture_output=True, timeout=180)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        pytest.skip(f"build_dataset --quick unavailable: {exc}")
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    scenarios = ss.list_demo_scenarios(tmp_path)
    if not scenarios:
        pytest.skip("no demo scenarios produced")
    sc = next((s for s in scenarios if s.scenario_id == "A_original"), scenarios[0])
    with TestClient(create_app(store=InMemoryResultStore())) as c:
        r = c.post("/api/science/examine",
                   json={"audio_path": sc.audio_path, "reference_source": sc.reference_source})
        assert r.status_code == 202
        aid = r.json()["analysis_id"]
        for _ in range(600):  # <= 60 s, 100 ms granularity
            job = c.get(f"/api/science/jobs/{aid}").json()
            if job["state"] in {"completed", "inconclusive", "failed"}:
                break
            time.sleep(0.1)
        final = c.get(f"/api/analysis/{aid}/final").json()
        assert final["status"] != "TECHNICAL_FAILURE"  # CONSISTENT is asserted in B9, not here
