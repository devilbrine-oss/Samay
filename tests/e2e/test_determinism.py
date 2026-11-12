"""B9 — determinism and runtime budget at --quick scale."""
from __future__ import annotations

import time

import numpy as np
import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.slow]

RUNTIME_BUDGET_S = 60.0
EXCLUDED_FIELDS = {"created_utc", "analysis_id"}  # timestamps and ids are not results


def _payload(final) -> dict:
    return {k: v for k, v in final.model_dump(mode="json").items() if k not in EXCLUDED_FIELDS}


def test_same_inputs_same_result(run, scenarios) -> None:
    first, first_artifacts = run("A_original", claim="truth", use_cache=False)
    second, second_artifacts = run("A_original", claim="truth", use_cache=False)
    assert _payload(first) == _payload(second), "FinalResult differs between identical runs"
    a, b = first_artifacts.get("match"), second_artifacts.get("match")
    if a is None or b is None:
        pytest.xfail("artifacts expose no MatchResult; null_scores cannot be compared "
                     "(extend ARTIFACT_ACCESSORS in conftest)")
    np.testing.assert_array_equal(np.asarray(a.null_scores, dtype=np.float64),
                                  np.asarray(b.null_scores, dtype=np.float64))


def test_different_seed_changes_nulls_not_rank1(run, scenarios) -> None:
    from app.physics.config import MatchConfig

    baseline, base_artifacts = run("A_original", claim="truth", use_cache=False)
    try:
        # Only the SEED may change here: n_null fixes the shape of null_scores, so
        # overriding it (199 vs the contract default 999) compared arrays of
        # different lengths instead of testing the seed's effect.
        config = MatchConfig(random_seed=987654)
        other, other_artifacts = run("A_original", claim="truth", use_cache=False, match_config=config)
    except RuntimeError as exc:
        pytest.xfail(f"run_examination exposes no MatchConfig parameter: {exc}")
        return
    a, b = base_artifacts.get("match"), other_artifacts.get("match")
    if a is None or b is None:
        pytest.xfail("artifacts expose no MatchResult; null_scores cannot be compared")
    left = np.asarray(a.null_scores, dtype=np.float64)
    right = np.asarray(b.null_scores, dtype=np.float64)
    assert left.shape == right.shape
    assert not np.array_equal(left, right), "changing random_seed did not change the null scores"
    assert a.candidates and b.candidates
    assert a.candidates[0].lag_s == pytest.approx(b.candidates[0].lag_s), \
        "the rank-1 lag must not depend on the null seed"
    assert baseline.status == other.status


def test_examination_runtime_budget(examine, scenarios) -> None:
    entry = scenarios["A_original"]
    from tests.e2e.conftest import claim_from_truth

    _, _, elapsed = examine(entry["audio"], reference=entry["reference_csv"],
                            claim=claim_from_truth(entry["truth"]), analysis_id="BUDGET")
    print(f"[e2e] runtime: one --quick examination took {elapsed:.1f}s (budget {RUNTIME_BUDGET_S}s)")
    assert elapsed < RUNTIME_BUDGET_S, f"examination took {elapsed:.1f}s, budget {RUNTIME_BUDGET_S}s"
