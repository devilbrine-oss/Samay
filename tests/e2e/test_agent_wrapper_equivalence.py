"""B9 — the public service sequence Engineer 01's agent tools rely on."""
from __future__ import annotations

import copy
import json

import pytest

from tests.e2e.conftest import claim_from_truth

pytestmark = [pytest.mark.e2e, pytest.mark.slow]

EXCLUDED = {"created_utc", "analysis_id", "evidence_id"}


def _snapshot(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    return copy.deepcopy(value)


def _assert_json_model(value, name: str) -> None:
    assert hasattr(value, "model_dump_json"), f"{name} is not a Pydantic model"
    json.loads(value.model_dump_json())


def _payload(final) -> dict:
    d = {k: v for k, v in final.model_dump(mode="json").items() if k not in EXCLUDED}
    if "limitations" in d and isinstance(d["limitations"], list):
        d["limitations"] = [
            item for item in d["limitations"]
            if not item.startswith("phase-residual detector not run")
        ]
    return d


def test_service_sequence_matches_run_examination(run, scenarios) -> None:
    from app.services import science_services as services
    from app.physics.config import EditConfig, ExtractionConfig, MatchConfig, ReferenceConfig, VerdictConfig

    entry = scenarios["A_original"]
    audio, reference = entry["audio"], entry["reference_csv"]
    claim = claim_from_truth(entry["truth"])
    expected, _ = run("A_original", claim="truth")

    # Default configs: run_examination builds its configs from the request, so a
    # hand-made MatchConfig(n_null=199, random_seed=42) made the two paths differ in
    # config_hash and p-value (1/200 vs 1/1000) for reasons unrelated to the API.
    extraction_cfg, match_cfg = ExtractionConfig(), MatchConfig()
    reference_cfg, edit_cfg, verdict_cfg = ReferenceConfig(), EditConfig(), VerdictConfig()

    before = {"audio": _snapshot(audio), "reference": _snapshot(reference),
              "extraction_cfg": _snapshot(extraction_cfg), "match_cfg": _snapshot(match_cfg),
              "reference_cfg": _snapshot(reference_cfg), "edit_cfg": _snapshot(edit_cfg),
              "verdict_cfg": _snapshot(verdict_cfg)}

    quality = services.assess_signal_quality(audio, extraction_cfg, evidence_id="E2E-EVIDENCE")
    _assert_json_model(quality, "assess_signal_quality")
    extraction = services.extract_enf(audio, extraction_cfg, evidence_id="E2E-EVIDENCE",
                                      analysis_id="E2E-ANALYSIS")
    _assert_json_model(extraction, "extract_enf")
    reference_result = services.process_reference(reference, reference_cfg)
    _assert_json_model(reference_result, "process_reference")
    match = services.evaluate_match(extraction, reference_result, match_cfg,
                                    claimed_interval_utc=claim, analysis_id="E2E-ANALYSIS")
    _assert_json_model(match, "evaluate_match")
    edits = services.detect_edit_events(extraction, edit_cfg, analysis_id="E2E-ANALYSIS")
    _assert_json_model(edits, "detect_edit_events")

    decide = getattr(services, "decide", None)
    if decide is None:
        from app.services.verdict import decide_verdict as decide
    from app.services.science_services import config_hash

    # run_examination folds every config hash into FinalResult.config_hash
    config_hashes = [config_hash(cfg) for cfg in (extraction_cfg, reference_cfg,
                                                  match_cfg, edit_cfg, verdict_cfg)]
    final = decide(quality=quality, match=match, edits=edits, reference=reference_result,
                   extraction=extraction, cfg=verdict_cfg,
                   analysis_id="E2E-ANALYSIS", evidence_id="E2E-EVIDENCE",
                   claimed_interval_utc=claim, config_hashes=config_hashes)
    _assert_json_model(final, "decide")

    assert _payload(final) == _payload(expected), (
        "agent-style service sequence diverged from run_examination:\n"
        f"services={_payload(final)}\nrun_examination={_payload(expected)}"
    )

    after = {"audio": _snapshot(audio), "reference": _snapshot(reference),
             "extraction_cfg": _snapshot(extraction_cfg), "match_cfg": _snapshot(match_cfg),
             "reference_cfg": _snapshot(reference_cfg), "edit_cfg": _snapshot(edit_cfg),
             "verdict_cfg": _snapshot(verdict_cfg)}
    assert before == after, "a service function mutated its inputs"
    assert extraction.quality.quality_class == quality.quality_class
