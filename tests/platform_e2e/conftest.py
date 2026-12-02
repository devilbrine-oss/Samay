"""Platform end-to-end fixtures (batch E7).

One world per session: a temporary data root, a temporary SQLite database, a
synthetic 25-minute grid trace, a **simulated device** streaming it through the
real protocol, and four audio scenarios synthesised from slices of the same trace.

Everything here needs the audio stack (pandas/soundfile); when it is unavailable
the module skips instead of failing.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("pandas", reason="the platform e2e needs the full audio stack")
pytest.importorskip("soundfile", reason="the platform e2e needs the audio stack")

import numpy as np  # noqa: E402

T0 = datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="session")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("platform") / "data"
    root.mkdir(parents=True)
    os.environ["SAMAY_DATA_ROOT"] = str(root)
    os.environ.pop("SAMAY_DB_URL", None)

    from app.core import paths

    paths.ensure_dirs()

    from app.synthetic.grid import make_grid_trace

    grid = make_grid_trace(25 * 60, step_s=1.0, params=None, seed=11, t0_utc=T0)

    from app.api import deps

    deps.reset_all()
    deps.get_db().create_all()

    controller = deps.get_acquisition()
    session = controller.start_simulator(duration_s=25 * 60, speedup=2000, seed=11)
    assert session.data_kind == "synthetic"
    closed = controller.stop()
    assert closed is not None

    from app.synthetic.audio import synthesize_enf_audio  # noqa: F401  (availability probe)

    return {
        "root": root,
        "grid": grid,
        "session": closed,
        "controller": controller,
        "claims": {
            "A": (T0 + timedelta(minutes=7), T0 + timedelta(minutes=12)),
            "C": (T0 + timedelta(minutes=13), T0 + timedelta(minutes=18)),
        },
    }


@pytest.fixture(scope="session")
def client(world):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    from app.api import deps

    deps.reset_all()
