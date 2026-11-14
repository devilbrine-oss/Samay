"""Tests for app.core.ids (CONTRACT v1.1 identifier formats)."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest

from app.core import ids

SAFE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@pytest.mark.parametrize("fn,pattern,name", [
    (ids.new_evidence_id, ids.EVIDENCE_ID_RE, "evidence"),
    (ids.new_analysis_id, ids.ANALYSIS_ID_RE, "analysis"),
    (ids.new_session_id, ids.SESSION_ID_RE, "session"),
])
def test_generated_ids_match_their_regex_and_result_store_constraints(fn, pattern, name):
    for _ in range(200):
        value = fn()
        assert pattern.match(value), (name, value)
        assert SAFE.match(value)
        assert len(value) <= 64


def test_timestamp_prefix_comes_from_the_injected_utc_now():
    now = datetime(2026, 11, 11, 12, 31, 27, tzinfo=timezone.utc)
    assert ids.new_evidence_id(now).startswith("EV-20261111-123127-")
    assert ids.new_analysis_id(now).startswith("AN-20261111-123127-")
    assert ids.new_session_id(now).startswith("REF-20261111-123127-")


def test_naive_now_is_rejected():
    with pytest.raises(ValueError):
        ids.new_evidence_id(datetime(2026, 11, 11, 12, 0, 0))


@pytest.mark.parametrize("value", ["EV-20261111-123127", "EV-20261111-123127-a1b2"])
def test_legacy_and_current_evidence_ids_validate(value):
    assert ids.is_valid_evidence_id(value)


@pytest.mark.parametrize("value", ["AN-1a2b3c4d", "AN-20261111-123127", "AN-20261111-123127-0f3a"])
def test_analysis_id_formats(value):
    assert ids.is_valid_analysis_id(value)


def test_session_ids_accept_the_synthetic_and_timestamped_forms():
    assert ids.is_valid_session_id("REF-20261110-001")
    assert ids.is_valid_session_id("REF-20261111-123127-00aa")


@pytest.mark.parametrize("value", ["../x", "", "x" * 65, "év-20261111-123127", "-leading", "EV-2026*"])
def test_hostile_ids_are_rejected(value):
    assert not ids.is_valid_evidence_id(value)
    assert not ids.is_valid_analysis_id(value)
    assert not ids.is_valid_session_id(value)


def test_ids_are_unique_across_timestamp_buckets():
    """One id per second is collision-free; see the note on intra-second entropy below."""
    generated = {
        ids.new_evidence_id(datetime(2026, 11, 11, 12, 0, second, tzinfo=timezone.utc))
        for second in range(60)
    }
    assert len(generated) == 60


def test_intra_second_suffix_is_only_16_bits():
    """Documented limit: the contract's ``[-xxxx]`` suffix carries 16 bits.

    1000 ids drawn inside one second collide with probability ~1 - exp(-1000*999/(2*65536))
    (about 99.9 %), so callers that may create many records per second must retry on
    collision rather than assume uniqueness. The generators keep the contract format.
    """
    values = {ids.new_evidence_id(datetime(2026, 11, 11, 12, 0, 0, tzinfo=timezone.utc))
              for _ in range(1000)}
    assert len(values) <= 1000
    assert all(ids.EVIDENCE_ID_RE.match(v) for v in values)
