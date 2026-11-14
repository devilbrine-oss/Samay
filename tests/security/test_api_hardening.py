"""API hardening (batch E7): tokens, CORS, error bodies, header injection."""
from __future__ import annotations

import json
import re

import pytest

from tests.security.conftest import wav_bytes

_ROOT_HINT = re.compile(r"[A-Za-z]:\\\\|[Tt]raceback|[Pp]ython\\d+")


def _post_mutations(client, payload: dict, headers=None):
    return [
        client.post("/api/analysis/start", json=payload, headers=headers or {}),
        client.post("/api/reference/simulator/start", json={"duration_s": 10}, headers=headers or {}),
        client.post("/api/reference/stop", headers=headers or {}),
    ]


def test_token_required_on_every_mutating_route(world, monkeypatch):
    client, _ = world
    monkeypatch.setenv("SAMAY_API_TOKEN", "correct-horse")
    evidence_id = client.post("/api/evidence/upload", data={"consent_recorded": "true"},
                              files={"file": ("deed.wav", wav_bytes(), "audio/wav")},
                              headers={"X-Samay-Token": "correct-horse"}).json()["evidence_id"]
    payload = {"evidence_id": evidence_id, "reference_source": "."}
    for response in _post_mutations(client, payload):
        assert response.status_code == 401, response.text
        assert response.json()["error"]["code"] == "UNAUTHORIZED"
    ok = client.post("/api/analysis/start", json=payload, headers={"X-Samay-Token": "correct-horse"})
    assert ok.status_code == 202


def test_token_is_never_echoed(world, monkeypatch):
    client, _ = world
    monkeypatch.setenv("SAMAY_API_TOKEN", "super-secret-token")
    response = client.post("/api/reference/stop", headers={"X-Samay-Token": "wrong"})
    assert "super-secret-token" not in response.text
    assert "wrong" not in response.text


def test_error_bodies_never_leak_paths_or_tracebacks(world):
    client, root = world
    responses = [
        client.get("/api/evidence/EV-20261110-999999"),
        client.get("/api/analysis/AN-20261110-999999"),
        client.get("/api/reports/AN-20261110-999999"),
        client.post("/api/analysis/start", json={"evidence_id": "x"}),
        client.get("/api/nope"),
    ]
    for response in responses:
        text = response.text
        assert "Traceback" not in text
        assert str(root) not in text
        assert _ROOT_HINT.search(text) is None, text


def test_cors_is_limited_to_the_dashboard(world):
    client, _ = world
    allowed = client.options("/api/evidence", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    assert allowed.status_code in (200, 204)
    other = client.options("/api/evidence", headers={
        "Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert other.headers.get("access-control-allow-origin") in (None, "")


def test_deep_and_huge_json_bodies_are_refused(world):
    client, _ = world
    deep = {"evidence_id": "EV-20261110-100000", "reference_source": "."}
    node: dict = deep
    for _ in range(200):
        node["nested"] = {}
        node = node["nested"]
    assert client.post("/api/analysis/start", json=deep).status_code in (413, 422)
    huge = json.dumps({"evidence_id": "EV-20261110-100000", "reference_source": "." * 3_000_000})
    assert client.post("/api/analysis/start", content=huge,
                       headers={"content-type": "application/json"}).status_code in (413, 422)


def test_sql_looking_ids_are_not_found_not_executed(world):
    client, _ = world
    for bad in ("AN-1' OR '1'='1", "AN-1;DROP TABLE evidence_files--", "EV-1' UNION SELECT 1--"):
        response = client.get(f"/api/evidence/{bad}")
        assert 400 <= response.status_code < 500


def test_content_disposition_has_no_client_text(world):
    client, _ = world
    from app.schemas.science import FinalResult

    from app.api import deps

    analysis_id = "AN-20261110-100000"
    deps.get_store().save(analysis_id, "final", FinalResult(
        analysis_id=analysis_id, evidence_id="EV-20261110-100000", status="INCONCLUSIVE",
        algorithm_version="test-1.0", limitations=["uncalibrated"]))
    client.post(f"/api/reports/{analysis_id}/regenerate")
    header = client.get(f"/api/reports/{analysis_id}/download").headers["content-disposition"]
    assert "\r" not in header and "\n" not in header
    assert header.startswith("attachment; filename=")
    assert re.fullmatch(r'attachment; filename="[A-Za-z0-9._-]+"', header)


@pytest.mark.parametrize("origin", ["http://127.0.0.1:3000"])
def test_preflight_allowed_for_loopback_dashboard(world, origin):
    client, _ = world
    response = client.options("/api/evidence", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST"})
    assert response.status_code in (200, 204)
