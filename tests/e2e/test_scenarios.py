"""B9 — scenario outcomes. Preferred-but-unmet outcomes xfail WITH the observed status."""
from __future__ import annotations

import json
from datetime import datetime

import pytest

from tests.e2e.conftest import (
    CONSISTENT,
    EDITS,
    INCONSISTENT,
    INCONCLUSIVE,
    claim_from_truth,
    check_status,
)

pytestmark = [pytest.mark.e2e, pytest.mark.slow]

JOIN_TOLERANCE_S = 3.0
RAW_INTERVAL_FACTOR = 6.0  # raw path: 6 x uncertainty + 5 s (CSV path uses 3 x + 5 s)


def _interval_start(value) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _assert_interval_near_truth(final, truth, *, factor: float = 3.0) -> None:
    assert final.candidate_interval_utc is not None, "no candidate interval returned"
    expected = claim_from_truth(truth)
    assert expected is not None, "scenario truth has no true interval"
    uncertainty_s = float(final.timestamp_uncertainty_ms or 0.0) / 1000.0
    tolerance = factor * uncertainty_s + 5.0
    delta = abs((_interval_start(final.candidate_interval_utc[0]) - _interval_start(expected[0])).total_seconds())
    assert delta <= tolerance, f"interval off by {delta:.1f}s > {tolerance:.1f}s"
    print(f"[e2e] interval delta {delta:.2f}s (tolerance {tolerance:.2f}s)")


def _events_near_join(final, truth) -> list[float]:
    joins = [float(e["t_start_s"]) for e in truth.get("edits", [])]
    hits = []
    for event in final.edit_events:
        for join in joins:
            if abs(float(event.time_start_s) - join) <= JOIN_TOLERANCE_S:
                hits.append(float(event.time_start_s))
    return hits


def test_a_original_true_claim(run, scenarios) -> None:
    final, artifacts = run("A_original", claim="truth")
    check_status("A_original", final)
    assert final.quality_class == "usable", f"quality_class={final.quality_class}"
    assert final.empirical_p_value is not None and final.empirical_p_value <= 0.01
    _assert_interval_near_truth(final, scenarios["A_original"]["truth"])


def test_a_original_no_claim(run, scenarios) -> None:
    final, _ = run("A_original", claim="none")
    check_status("A_original", final, claim="none")
    assert "CLAIM_NOT_PROVIDED" in final.reason_codes
    assert "MATCH_SIGNIFICANT" in final.reason_codes
    _assert_interval_near_truth(final, scenarios["A_original"]["truth"])


def test_b_edited_cut(run, scenarios) -> None:
    scenario_id = next((s for s in scenarios if s.startswith("B_")), "B_edited_cut")
    final, _ = run(scenario_id, claim="truth")
    truth = scenarios[scenario_id]["truth"]
    if final.edit_events:
        hits = _events_near_join(final, truth)
        print(f"[e2e] {scenario_id}: {len(final.edit_events)} events, {len(hits)} within "
              f"{JOIN_TOLERANCE_S}s of the true join -> {hits}")
        assert hits, (f"edit events exist but none is within {JOIN_TOLERANCE_S}s of the join: "
                      f"{[e.time_start_s for e in final.edit_events]} vs "
                      f"{[e['t_start_s'] for e in truth.get('edits', [])]}")
    else:
        print(f"[e2e] {scenario_id}: MISS — no edit event reported (status {final.status})")
    check_status(scenario_id, final, context=f" events={len(final.edit_events)}")


def test_b2_edited_splice(run, scenarios) -> None:
    scenario_id = next((s for s in scenarios if s.startswith("B2")), "B2_edited_splice")
    final, _ = run(scenario_id, claim="truth")
    if final.edit_events:
        assert _events_near_join(final, scenarios[scenario_id]["truth"]), \
            f"no event near the splice join: {[e.time_start_s for e in final.edit_events]}"
    check_status(scenario_id, final, context=f" events={len(final.edit_events)}")


def test_b3_speed(run, scenarios) -> None:
    scenario_id = next((s for s in scenarios if s.startswith("B3")), "B3_speed")
    final, _ = run(scenario_id, claim="truth")
    assert final.status != INCONSISTENT, "a 1.015 speed change must never yield INCONSISTENT"
    print(f"[e2e] {scenario_id} observed: {final.status} (reason_codes={list(final.reason_codes)})")
    check_status(scenario_id, final)


def test_c_wrong_claim(run, scenarios) -> None:
    scenario_id = next((s for s in scenarios if s.startswith("C_")), "C_wrong_claim")
    final, _ = run(scenario_id, claim="truth_json")
    check_status(scenario_id, final)
    assert "CLAIM_CONFLICT" in final.reason_codes
    true_interval = claim_from_truth(scenarios[scenario_id]["truth"])
    if true_interval and final.candidate_interval_utc:
        _assert_interval_near_truth(final, scenarios[scenario_id]["truth"])


def test_d_no_enf(run, scenarios) -> None:
    scenario_id = next((s for s in scenarios if s.startswith("D_")), "D_no_enf")
    final, artifacts = run(scenario_id, claim="truth")
    check_status(scenario_id, final)
    assert "NO_USABLE_ENF" in final.reason_codes
    assert final.enf_detected is False
    match = artifacts.get("match")
    assert match is None or getattr(match, "searched", False) is False, \
        "a reference search was performed on a recording with no usable ENF"


def test_e_weak_enf(run, scenarios) -> None:
    scenario_id = next((s for s in scenarios if s.startswith("E_")), "E_weak_enf")
    final, _ = run(scenario_id, claim="truth")
    check_status(scenario_id, final)
    assert final.quality_class != "usable", f"weak ENF reported usable ({final.quality_class})"


def test_f_interferer(run, scenarios) -> None:
    scenario_id = next((s for s in scenarios if s.startswith("F_")), "F_interferer")
    final, _ = run(scenario_id, claim="truth")
    check_status(scenario_id, final)
    assert final.empirical_p_value is not None and final.empirical_p_value <= 0.01
    _assert_interval_near_truth(final, scenarios[scenario_id]["truth"])


def test_g_short_90s(run, scenarios) -> None:
    scenario_id = next((s for s in scenarios if s.startswith("G_")), "G_short_90s")
    final, _ = run(scenario_id, claim="truth")
    print(f"[e2e] {scenario_id} observed: {final.status}")
    if final.status == CONSISTENT:
        assert final.empirical_p_value is not None and final.empirical_p_value <= 0.01
    check_status(scenario_id, final)


def test_a_original_raw_reference(run, scenarios) -> None:
    """Same scenario through process_reference_raw; tolerance loosened to 6x + 5 s."""
    csv_final, _ = run("A_original", reference="csv", claim="truth")
    raw_final, _ = run("A_original", reference="raw", claim="truth")
    print(f"[e2e] raw reference: {raw_final.status} (csv: {csv_final.status}); "
          f"interval tolerance = {RAW_INTERVAL_FACTOR} x uncertainty + 5 s")
    assert raw_final.status == csv_final.status, \
        f"raw/csv status differ: {raw_final.status} vs {csv_final.status}"
    if raw_final.candidate_interval_utc:
        _assert_interval_near_truth(raw_final, scenarios["A_original"]["truth"],
                                    factor=RAW_INTERVAL_FACTOR)
