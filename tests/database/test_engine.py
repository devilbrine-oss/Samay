"""Tests for app.database.engine (URL resolution, create_all, pragmas, persistence)."""
from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text

from app.database.engine import Database, get_database, get_db_url, reset_database_singleton


def test_url_comes_from_the_environment_at_call_time(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DB_URL", "sqlite+pysqlite:///:memory:")
    assert get_db_url() == "sqlite+pysqlite:///:memory:"
    monkeypatch.delenv("SAMAY_DB_URL")
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    assert get_db_url().endswith("samay.db")
    assert str(tmp_path).replace("\\", "/") in get_db_url()


def test_create_all_is_idempotent_and_records_the_schema_version(tmp_path):
    db = Database("sqlite+pysqlite:///" + (tmp_path / "samay.db").as_posix())
    db.create_all()
    db.create_all()
    assert db.schema_version() == "1"
    with db.session() as session:
        tables = {row[0] for row in session.execute(
            text("SELECT name FROM sqlite_master WHERE type='table'")
        )}
    for expected in ("devices", "reference_sessions", "reference_blocks", "evidence_files",
                     "analysis_runs", "state_transitions", "candidate_matches", "edit_events",
                     "artifacts", "audit_events", "schema_meta"):
        assert expected in tables
    db.dispose()


def test_foreign_keys_pragma_is_on(tmp_path):
    db = Database("sqlite+pysqlite:///" + (tmp_path / "samay.db").as_posix())
    db.create_all()
    with db.session() as session:
        assert session.execute(text("PRAGMA foreign_keys")).scalar() == 1
    db.dispose()


def test_data_survives_a_reopen(tmp_path):
    from app.database import repositories as repo
    from app.schemas.platform import AnalysisRun
    from datetime import datetime, timezone

    url = "sqlite+pysqlite:///" + (tmp_path / "samay.db").as_posix()
    now = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
    db = Database(url)
    db.create_all()
    with db.session() as session:
        repo.create_analysis(session, AnalysisRun(analysis_id="AN-20261111-120000-ab12",
                                                  created_utc=now, updated_utc=now,
                                                  algorithm_version="0.1.0"))
    db.dispose()

    reopened = Database(url)
    with reopened.session() as session:
        assert repo.get_analysis(session, "AN-20261111-120000-ab12").state == "RECEIVED"
    reopened.dispose()


def test_singleton_is_keyed_by_url(tmp_path, monkeypatch):
    reset_database_singleton()
    monkeypatch.setenv("SAMAY_DB_URL", "sqlite+pysqlite:///" + (tmp_path / "a.db").as_posix())
    first = get_database()
    second = get_database()
    assert first is second
    monkeypatch.setenv("SAMAY_DB_URL", "sqlite+pysqlite:///" + (tmp_path / "b.db").as_posix())
    assert get_database() is not first
    reset_database_singleton()
