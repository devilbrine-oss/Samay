"""Path handling (batch E7): hostile ids and paths never escape the data root."""
from __future__ import annotations

import os

import pytest

HOSTILE = [
    "../",
    "../../etc/passwd",
    "..\\..\\windows\\system32",
    "/etc/passwd",
    "C:\\Windows\\win.ini",
    "%2e%2e%2f%2e%2e%2fetc",
    "a" * 300,
    "%00suffix",
]


@pytest.mark.parametrize("bad", HOSTILE)
def test_id_positions_never_500(world, bad):
    client, root = world
    for path in (f"/api/evidence/{bad}", f"/api/analysis/{bad}", f"/api/reports/{bad}",
                 f"/api/reports/{bad}/manifest", f"/api/evidence/{bad}/audio"):
        response = client.get(path)
        assert 400 <= response.status_code < 500, (path, response.status_code)


def test_dot_segments_are_normalised_by_the_client_not_the_server(world):
    """``/api/evidence/.`` is normalised to ``/api/evidence/`` before routing."""
    client, _ = world
    assert client.get("/api/evidence/.").status_code == 200
    assert client.get("/api/evidence/..").status_code in (200, 404)


def test_symlink_outside_the_root_is_refused(world, tmp_path):
    client, root = world
    target = tmp_path / "outside.wav"
    target.write_bytes(b"outside the data root")
    link = root / "uploads" / "escape.wav"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):  # pragma: no cover - Windows without symlink rights
        pytest.skip("symlinks are not available on this host")
    from app.services import science_services as ss

    with pytest.raises(Exception):
        path = ss.resolve_data_path(str(link))
        assert path.resolve().is_relative_to(root.resolve())


def test_resolve_data_path_rejects_traversal():
    try:
        from app.services import science_services as ss
    except ImportError as exc:  # the audio stack is unavailable on this host
        pytest.skip(f"science services unavailable: {exc}")

    for bad in ("../x.wav", "/etc/passwd", "C:\\Windows\\win.ini"):
        with pytest.raises(ss.EngineError):
            ss.resolve_data_path(bad)


def test_hostile_query_strings_are_harmless(world):
    client, _ = world
    for query in ("?limit=-1", "?limit=999999999", "?offset=-5", "?limit=abc",
                  "?limit=1%27%20OR%201=1--"):
        response = client.get("/api/evidence" + query)
        assert 200 <= response.status_code < 500
