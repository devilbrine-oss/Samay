"""Restart recovery (batch E7): orphaned sessions and interrupted runs."""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.platform]


def test_orphaned_session_is_marked_aborted_and_still_loads(world):
    from app.acquisition.session_manager import SessionManager
    from app.api import deps

    controller = deps.get_acquisition()
    controller.stop()
    info = controller.start_simulator(duration_s=600, speedup=1, seed=8)
    # "crash": drop the controller without stop()
    from app.acquisition.controller import reset_controller

    reset_controller()
    recovered = SessionManager(deps.get_db()).recover_orphans()
    assert info.session_id in recovered
    directory = world["root"] / "reference" / info.session_id
    assert (directory / "manifest.json").is_file()


def test_interrupted_run_becomes_a_technical_failure(world):
    from datetime import datetime, timezone

    from app.api import deps
    from app.database import repositories as repo
    from app.schemas.platform import AnalysisRun
    from app.services.examiner import ScienceExaminer

    now = datetime.now(timezone.utc)
    with deps.get_db().session() as session:
        repo.create_analysis(session, AnalysisRun(
            analysis_id="AN-20261110-101010", state="QUALITY_CHECK",
            created_utc=now, updated_utc=now, algorithm_version="test-1.0"))
    examiner = ScienceExaminer(deps.get_store(), deps.get_db(), deps.get_evidence_service())
    assert examiner.recover_interrupted() == ["AN-20261110-101010"]
    examiner.shutdown()
    final = deps.get_store().load("AN-20261110-101010", "final", __import__(
        "app.schemas.science", fromlist=["FinalResult"]).FinalResult)
    assert final.status == "TECHNICAL_FAILURE"
    assert "interrupted" in " ".join(final.limitations)


def test_database_survives_a_reopen(world):
    from app.database.engine import Database, get_db_url

    path = get_db_url().replace("sqlite:///", "")
    first = Database(get_db_url())
    first.create_all()
    version = first.schema_version()
    first.dispose()
    second = Database(get_db_url())
    second.create_all()
    assert second.schema_version() == version
    second.dispose()
