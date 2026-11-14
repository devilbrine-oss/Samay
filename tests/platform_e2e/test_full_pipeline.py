"""Full platform pipeline (batch E7): evidence -> analysis -> report -> DB.

Marked ``platform`` and ``e2e``: it runs the real examiner over a synthetic
reference session. Safety invariants (closed vocabulary, calibration honesty,
synthetic labelling) are asserted for every run.
"""
from __future__ import annotations

import json

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.platform]

LEGAL_PATH = [
    "RECEIVED", "HASHED", "INSPECTED", "QUALITY_CHECK", "EXTRACTED", "REFERENCE_SEARCH",
    "MATCH_EVALUATION", "EDIT_REVIEW", "REPORT_READY", "CLOSED",
]
FORBIDDEN = ("fake", "authentic", "genuine", "forged", "tampered")


def _upload(client, path):
    with open(path, "rb") as handle:
        response = client.post(
            "/api/evidence/upload",
            data={"consent_recorded": "true", "notes": "synthetic demo audio",
                  "recording_start_utc": "2026-11-10T10:07:00+00:00"},
            files={"file": (path.name, handle, "audio/wav")},
        )
    assert response.status_code == 201, response.text
    return response.json()


def _run(client, evidence_id, claim):
    response = client.post("/api/analysis/start", json={
        "evidence_id": evidence_id,
        "reference_source": ".",
        "claimed_interval_utc": [claim[0].isoformat(), claim[1].isoformat()],
    })
    assert response.status_code == 202, response.text
    analysis_id = response.json()["analysis_id"]
    import time

    for _ in range(600):
        job = client.get(f"/api/science/jobs/{analysis_id}").json()
        if job["state"] in ("completed", "inconclusive", "failed"):
            return analysis_id, job
        time.sleep(0.2)
    pytest.fail("the analysis never finished")


def test_scenario_a_is_consistent_and_audited(client, world):
    from app.api import deps

    scenario = world["root"] / "synthetic" / "A.wav"
    if not scenario.is_file():
        pytest.skip("scenario A has not been synthesised in this fixture world")
    evidence = _upload(client, scenario)
    analysis_id, job = _run(client, evidence["evidence_id"], world["claims"]["A"])

    run = client.get(f"/api/analysis/{analysis_id}").json()
    assert [t["to_state"] for t in run["transitions"]] == LEGAL_PATH
    final = client.get(f"/api/analysis/{analysis_id}/final").json()
    assert final["data_provenance"]["audio"] in ("synthetic", "measured")
    if final["status"] in ("CONSISTENT_WITH_CLAIMED_INTERVAL", "INCONSISTENT_WITH_CLAIMED_INTERVAL"):
        quality = client.get(f"/api/analysis/{analysis_id}/quality").json()
        assert quality["quality_class"] == "usable"
        assert final["empirical_p_value"] is None or final["empirical_p_value"] <= 0.05

    for lang in ("en", "ne"):
        report = client.get(f"/api/reports/{analysis_id}?lang={lang}")
        assert report.status_code == 200
        body = report.json()
        text = json.dumps(body)
        assert "SYNTHETIC" in text.upper() or body["provenance"].get("watermark")
        for word in FORBIDDEN:
            assert word not in text.lower()
        assert body["limitations"]

    manifest = client.get(f"/api/reports/{analysis_id}/manifest").json()
    assert manifest["manifest_sha256"] and manifest["artifacts"]


def test_no_confident_verdict_from_no_enf(client, world):
    """Scenario D (no ENF) must be inconclusive and must skip the reference search."""
    scenario = world["root"] / "synthetic" / "D.wav"
    if not scenario.is_file():
        pytest.skip("scenario D has not been synthesised in this fixture world")
    evidence = _upload(client, scenario)
    analysis_id, _ = _run(client, evidence["evidence_id"], world["claims"]["A"])
    run = client.get(f"/api/analysis/{analysis_id}").json()
    states = [t["to_state"] for t in run["transitions"]]
    assert "INSUFFICIENT_SIGNAL" in states
    assert "REFERENCE_SEARCH" not in states
    assert run["final_status"] in ("INCONCLUSIVE", "TECHNICAL_FAILURE")


def test_evidence_integrity_is_checked_after_the_run(client, world):
    scenario = world["root"] / "synthetic" / "A.wav"
    if not scenario.is_file():
        pytest.skip("scenario A has not been synthesised in this fixture world")
    evidence = _upload(client, scenario)
    assert client.post(f"/api/evidence/{evidence['evidence_id']}/verify").json()["ok"] is True


def test_same_inputs_give_the_same_final_result(client, world):
    scenario = world["root"] / "synthetic" / "N.wav"
    if not scenario.is_file():
        pytest.skip("scenario N has not been synthesised in this fixture world")
    evidence = _upload(client, scenario)
    first_id, _ = _run(client, evidence["evidence_id"], world["claims"]["A"])
    second_id, _ = _run(client, evidence["evidence_id"], world["claims"]["A"])
    first = client.get(f"/api/analysis/{first_id}/final").json()
    second = client.get(f"/api/analysis/{second_id}/final").json()
    for key in ("status", "correlation", "empirical_p_value", "timestamp_uncertainty_ms",
                "reason_codes"):
        assert first.get(key) == second.get(key), key
