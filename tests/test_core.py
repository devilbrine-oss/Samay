"""B0 tests for app.core.paths and app.core.logging_setup (no algorithms)."""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import pytest

from app.core import paths
from app.core.logging_setup import HANDLER_NAME, setup_logging


def test_repo_root_layout() -> None:
    assert (paths.REPO_ROOT / "pytest.ini").is_file()
    assert (paths.REPO_ROOT / "backend" / "app" / "dsp" / "types.py").is_file()
    assert (paths.REPO_ROOT / "backend" / "app" / "schemas" / "science.py").is_file()
    assert (paths.REPO_ROOT / "tests").is_dir()


def test_data_root_default_and_env_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(paths.ENV_DATA_ROOT, raising=False)
    assert paths.data_root() == paths.REPO_ROOT
    monkeypatch.setenv(paths.ENV_DATA_ROOT, "   ")
    assert paths.data_root() == paths.REPO_ROOT
    monkeypatch.setenv(paths.ENV_DATA_ROOT, str(tmp_path))
    assert paths.data_root() == tmp_path.resolve()


def test_ensure_dirs_idempotent_in_tmp_root(tmp_data_root: Path) -> None:
    assert paths.data_root() == tmp_data_root
    for directory in (
        paths.DATASETS_DIR,
        paths.REFERENCE_DIR,
        paths.SYNTHETIC_DIR,
        paths.RESULTS_DIR,
        paths.ORIGINAL_DIR,
        paths.MANIPULATED_DIR,
        paths.MODELS_DIR,
    ):
        assert directory.is_dir()
        assert tmp_data_root in directory.parents
    paths.ensure_dirs()  # second call must not raise or delete anything
    assert paths.RESULTS_DIR.is_dir()


def test_setup_logging_utc_single_line() -> None:
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    try:
        setup_logging("debug")
        setup_logging("DEBUG")  # idempotent: exactly one SAMAY handler
        owned = [h for h in root.handlers if h.get_name() == HANDLER_NAME]
        assert len(owned) == 1
        assert root.level == logging.DEBUG
        formatter = owned[0].formatter
        assert formatter is not None
        assert formatter.converter is time.gmtime

        record = logging.LogRecord(
            name="app.smoke",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello %s",
            args=("world",),
            exc_info=None,
        )
        record.created = 1789034400.0  # fixed epoch -> deterministic assertion
        line = formatter.format(record)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
        assert line == f"{stamp}Z INFO app.smoke hello world"
        assert "\n" not in line
        assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z ", line)
    finally:
        for handler in list(root.handlers):
            if handler.get_name() == HANDLER_NAME:
                root.removeHandler(handler)
                handler.close()
        root.handlers = saved_handlers
        root.setLevel(saved_level)


def test_setup_logging_rejects_unknown_level() -> None:
    with pytest.raises(ValueError, match="Unknown logging level"):
        setup_logging("NOT_A_LEVEL")
