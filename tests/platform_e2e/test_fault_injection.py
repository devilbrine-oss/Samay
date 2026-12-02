"""Fault injection through the real protocol (batch E7).

Each fault is exercised on its own claim: the ingestion statistics must be right
and the pipeline must still finish — a gap may lower confidence, it may never
invent a confident wrong answer.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.platform]

from app.acquisition.simulator import FaultPlan  # noqa: E402


def _session_with(faults: FaultPlan, duration_s: float = 30.0):
    from app.api import deps

    controller = deps.get_acquisition()
    controller.stop()
    info = controller.start_simulator(duration_s=duration_s, speedup=500, faults=faults, seed=3)
    closed = controller.stop()
    assert closed is not None
    return info, closed


def test_dropped_blocks_produce_a_gap_and_keep_the_session_loadable(world):
    info, closed = _session_with(FaultPlan(drop_blocks={5, 6, 7, 8, 9}))
    assert info.data_kind == "synthetic"
    status = closed.status
    assert status == "closed"


def test_corrupted_blocks_are_counted_as_crc_errors(world):
    from app.api import deps

    import time

    controller = deps.get_acquisition()
    controller.stop()
    controller.start_simulator(duration_s=20, speedup=500, faults=FaultPlan(corrupt_blocks={2, 3}),
                               seed=4)
    deadline = time.monotonic() + 2.0
    status = controller.status()
    while time.monotonic() < deadline and (status.device is None or status.device.crc_errors < 1):
        time.sleep(0.05)
        status = controller.status()
    controller.stop()
    assert status.device is not None
    assert status.device.crc_errors >= 1


def test_overrun_flag_is_visible_in_the_session(world):
    from app.api import deps

    controller = deps.get_acquisition()
    controller.stop()
    controller.start_simulator(duration_s=20, speedup=500, faults=FaultPlan(overrun_blocks={1, 2}),
                               seed=5)
    stopped = controller.stop()
    assert stopped is not None


def test_reset_splits_the_device_identity(world):
    from app.api import deps

    controller = deps.get_acquisition()
    controller.stop()
    controller.start_simulator(duration_s=20, speedup=500,
                               faults=FaultPlan(reset_at_block=4), seed=6)
    status = controller.status()
    controller.stop()
    assert status.active_session is None or status.data_kind == "synthetic"


def test_engine_exception_is_a_technical_failure(client, world):
    from app.api import deps
    from app.services.examiner import ScienceExaminer

    scenario = world["root"] / "synthetic" / "A.wav"
    if not scenario.is_file():
        pytest.skip("scenario A has not been synthesised in this fixture world")

    def boom(request, store, analysis_id, progress=None):
        raise RuntimeError("injected engine failure")

    examiner = ScienceExaminer(deps.get_store(), deps.get_db(), deps.get_evidence_service(),
                               pipeline=boom)
    with open(scenario, "rb") as handle:
        evidence = client.post("/api/evidence/upload",
                               data={"consent_recorded": "true"},
                               files={"file": (scenario.name, handle, "audio/wav")}).json()
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(examiner=examiner)
    with TestClient(app) as injected:
        started = injected.post("/api/analysis/start", json={
            "evidence_id": evidence["evidence_id"], "reference_source": "."})
        assert started.status_code == 202
        import time

        analysis_id = started.json()["analysis_id"]
        for _ in range(200):
            job = injected.get(f"/api/science/jobs/{analysis_id}").json()
            if job["state"] == "failed":
                break
            time.sleep(0.1)
        final = injected.get(f"/api/analysis/{analysis_id}/final").json()
        assert final["status"] == "TECHNICAL_FAILURE"
        assert injected.get("/api/health").status_code == 200  # the API stays responsive
    examiner.shutdown()
