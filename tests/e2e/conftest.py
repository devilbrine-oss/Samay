"""End-to-end fixtures for SAMAY (B9).

Everything in this folder is marked ``e2e`` + ``slow``. All data is SYNTHETIC.

--------------------------------------------------------------------------
API ADAPTERS — the only place that guesses another batch's naming.
B9 was written without the B1/B6 sources. Three surfaces are resolved here:
  1. ``app.synthetic.build_dataset``  -> run as a CLI subprocess (no signature
     guessing); the output root is set with SAMAY_DATA_ROOT (B0 contract).
  2. ``run_examination`` / ``InMemoryResultStore`` -> probed module/attr table,
     then arguments are filled by *introspecting the signature*.
  3. artifacts -> probed store accessors, normalised to canonical keys.
If your names differ, extend the tables below. Nothing else needs to change,
and an unresolvable name raises with the full probe list instead of passing.
--------------------------------------------------------------------------
"""
from __future__ import annotations

import copy
import importlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

BUILD_MODULE = "app.synthetic.build_dataset"
BUILD_ARGS = ("--quick", "--seed", "42", "--fs", "8000")

RUN_FN_PROBES = (
    ("app.services.science_services", "run_examination"),
    ("app.services.examination", "run_examination"),
    ("app.services.orchestrator", "run_examination"),
    ("app.services.pipeline", "run_examination"),
    ("app.services.science_services", "run_examination"),
    ("app.services", "run_examination"),
)
STORE_PROBES = (
    ("app.services.result_store", "InMemoryResultStore"),
    ("app.services.store", "InMemoryResultStore"),
    ("app.services.result_store", "InMemoryResultStore"),
    ("app.services.storage", "InMemoryResultStore"),
    ("app.services.examination", "InMemoryResultStore"),
    ("app.services", "InMemoryResultStore"),
)
ARTIFACT_ACCESSORS = ("get_artifacts", "artifacts_for", "load_artifacts", "artifacts", "get")
ARTIFACT_ALIASES = {
    "quality": ("quality", "quality_result", "signal_quality"),
    "extraction": ("extraction", "extraction_result", "enf"),
    "reference": ("reference", "reference_result"),
    "match": ("match", "match_result", "matching"),
    "edits": ("edits", "edit", "edit_result", "events"),
    "final": ("final", "final_result", "result"),
}

# KEEP IN SYNC: scripts/preflight.py imports this table directly.
CONSISTENT = "CONSISTENT_WITH_CLAIMED_INTERVAL"
INCONSISTENT = "INCONSISTENT_WITH_CLAIMED_INTERVAL"
EDITS = "EDIT_INDICATORS"
INCONCLUSIVE = "INCONCLUSIVE"
FAILURE = "TECHNICAL_FAILURE"


@dataclass(frozen=True)
class Expectation:
    preferred: tuple[str, ...]
    acceptable: tuple[str, ...]
    forbidden: tuple[str, ...] = ()
    note: str = ""


EXPECTED: dict[str, Expectation] = {
    "A_original": Expectation((CONSISTENT,), (CONSISTENT,), (INCONSISTENT,),
                              "true claim must be confirmed"),
    "A_no_claim": Expectation((INCONCLUSIVE,), (INCONCLUSIVE,), (CONSISTENT, INCONSISTENT),
                              "no claim => CLAIM_NOT_PROVIDED + MATCH_SIGNIFICANT"),
    "B_edited_cut": Expectation((EDITS,), (EDITS, CONSISTENT), (INCONSISTENT,),
                                "a cut may be missed (period-multiple); reported, not hidden"),
    "B2_edited_splice": Expectation((EDITS,), (EDITS, CONSISTENT, INCONCLUSIVE), (INCONSISTENT,),
                                    "splice should be flagged"),
    "B3_speed": Expectation((CONSISTENT, EDITS, INCONCLUSIVE),
                            (CONSISTENT, EDITS, INCONCLUSIVE), (INCONSISTENT,),
                            "1.015 speed change: any non-INCONSISTENT outcome is acceptable"),
    "C_wrong_claim": Expectation((INCONSISTENT,), (INCONSISTENT,), (CONSISTENT,),
                                 "wrong claim must conflict"),
    "D_no_enf": Expectation((INCONCLUSIVE,), (INCONCLUSIVE,), (CONSISTENT, INCONSISTENT),
                            "no ENF => NO_USABLE_ENF, no search"),
    "E_weak_enf": Expectation((INCONCLUSIVE,), (INCONCLUSIVE,), (CONSISTENT,),
                              "weak ENF must not be usable"),
    "F_interferer": Expectation((CONSISTENT,), (CONSISTENT,), (INCONSISTENT,),
                                "interferer must not break a true claim"),
    "G_short_90s": Expectation((CONSISTENT,), (CONSISTENT, INCONCLUSIVE), (INCONSISTENT,),
                               "90 s is near the overlap limit"),
}


# --------------------------------------------------------------------------- resolution
def resolve(probes: tuple[tuple[str, str], ...], what: str) -> Any:
    """Import the first available module.attribute; raise with the probe list."""
    tried = []
    for module_name, attr in probes:
        try:
            module = importlib.import_module(module_name)
        except ImportError as exc:
            tried.append(f"{module_name} (import failed: {exc})")
            continue
        obj = getattr(module, attr, None)
        if obj is not None:
            return obj
        tried.append(f"{module_name}.{attr} (attribute missing)")
    raise RuntimeError(
        f"B9 adapter could not resolve {what}. Tried:\n  " + "\n  ".join(tried)
        + "\nExtend the probe table in tests/e2e/conftest.py."
    )


_INTENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("audio", ("audio_path", "audio", "audio_file", "wav_path", "path", "evidence_path", "file_path")),
    ("reference", ("reference", "reference_source", "reference_path", "reference_csv",
                   "reference_session", "reference_dir", "reference_session_dir", "source")),
    ("claim", ("claimed_interval_utc", "claimed_interval", "claim", "claimed")),
    ("store", ("store", "result_store", "results_store", "repository", "results")),
    ("analysis_id", ("analysis_id",)),
    ("evidence_id", ("evidence_id",)),
    ("extraction_config", ("extraction_config", "extraction_cfg", "cfg_extraction")),
    ("match_config", ("match_config", "match_cfg", "cfg_match")),
    ("edit_config", ("edit_config", "edit_cfg", "cfg_edit")),
    ("reference_config", ("reference_config", "reference_cfg", "cfg_reference")),
    ("verdict_config", ("verdict_config", "verdict_cfg", "cfg_verdict")),
    ("out_dir", ("out_dir", "output_dir", "artifacts_dir", "artifact_dir")),
    ("seed", ("seed", "random_seed")),
)


def _normalise(name: str) -> str:
    return name.lower().replace("_", "")


def fill_kwargs(fn: Callable, values: dict[str, Any]) -> dict[str, Any]:
    """Build kwargs for ``fn`` by matching parameter names to intent aliases.

    Only intents present in ``values`` are considered. A required parameter that
    matches nothing raises RuntimeError naming it (never a silent default).
    """
    signature = inspect.signature(fn)
    lookup = {_normalise(alias): intent for intent, aliases in _INTENTS for alias in aliases}
    kwargs: dict[str, Any] = {}
    used: set[str] = set()
    unfillable: list[str] = []
    first_positional: Optional[str] = None
    for name, param in signature.parameters.items():
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        if first_positional is None and param.kind in (param.POSITIONAL_ONLY, param.POSITIONAL_OR_KEYWORD):
            first_positional = name
        intent = lookup.get(_normalise(name))
        if intent is None or intent not in values:
            if param.default is param.empty:
                unfillable.append(name)
            continue
        kwargs[name] = values[intent]
        used.add(intent)
    if "audio" in values and "audio" not in used and first_positional and first_positional in unfillable:
        kwargs[first_positional] = values["audio"]
        unfillable.remove(first_positional)
    if unfillable:
        raise RuntimeError(
            f"B9 adapter cannot call {fn.__module__}.{fn.__name__}: required parameter(s) "
            f"{unfillable} are unknown. Signature: {signature}. "
            "Add an alias to _INTENTS in tests/e2e/conftest.py."
        )
    return kwargs


def normalise_artifacts(raw: Any) -> dict:
    """Map an artifacts payload to canonical keys, keeping the original under 'raw'."""
    out: dict[str, Any] = {"raw": raw}
    if raw is None:
        return out
    items = raw if isinstance(raw, dict) else vars(raw) if hasattr(raw, "__dict__") else {}
    for canonical, aliases in ARTIFACT_ALIASES.items():
        for alias in aliases:
            if alias in items and items[alias] is not None:
                out[canonical] = items[alias]
                break
    return out


def _store_artifacts(store: Any, analysis_id: str, final: Any = None) -> dict:
    """Load every artifact run_examination saved, keyed by its canonical name."""
    from app.schemas.science import (
        EditResult,
        ExtractionResult,
        FinalResult,
        MatchResult,
        QualityResult,
        ReferenceResult,
    )

    models = {
        "quality": QualityResult,
        "extraction": ExtractionResult,
        "reference": ReferenceResult,
        "match": MatchResult,
        "edits": EditResult,
        "final": FinalResult,
    }
    out: dict[str, Any] = {}
    for name, model_cls in models.items():
        exists = getattr(store, "exists", None)
        try:
            if callable(exists) and not exists(analysis_id, name):
                continue
            out[name] = store.load(analysis_id, name, model_cls)
        except Exception:  # noqa: BLE001 - a missing artifact is simply absent
            continue
    if final is not None:
        out["final"] = final
    return out


def unwrap_result(result: Any) -> tuple[Any, Any]:
    """Return (FinalResult, artifacts_or_None) from whatever run_examination returns."""
    if isinstance(result, tuple) and len(result) == 2:
        return result[0], result[1]
    for attr in ("final_result", "final", "result"):
        if hasattr(result, attr) and hasattr(getattr(result, attr), "status"):
            return getattr(result, attr), getattr(result, "artifacts", None)
    return result, None


# --------------------------------------------------------------------------- dataset
def _truth_files(root: Path) -> list[Path]:
    return sorted((root / "synthetic").glob("*/truth.json"))


def build_quick_dataset(root: Path) -> list[Path]:
    """Run the B1 builder as a CLI into ``root`` via SAMAY_DATA_ROOT."""
    env = dict(os.environ)
    env["SAMAY_DATA_ROOT"] = str(root)
    env["PYTHONPATH"] = os.pathsep.join([str(BACKEND), env.get("PYTHONPATH", "")])
    command = [sys.executable, "-m", BUILD_MODULE, *BUILD_ARGS,
               "--out", str(root / "synthetic")]
    completed = subprocess.run(command, cwd=str(REPO_ROOT), env=env,
                               capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError(
            f"{' '.join(command)} failed ({completed.returncode}):\n"
            f"{completed.stdout[-2000:]}\n{completed.stderr[-2000:]}"
        )
    found = _truth_files(root)
    if not found:
        raise RuntimeError(
            "build_dataset produced no truth.json under "
            f"{root / 'synthetic'}.\n{completed.stdout[-1500:]}\n{completed.stderr[-1500:]}"
        )
    return found


def _resolve_audio(scenario_dir: Path, truth: dict) -> Path:
    name = truth.get("audio_file") or truth.get("audio_path") or "audio.wav"
    candidate = Path(name)
    for path in (scenario_dir / candidate, scenario_dir / candidate.name, candidate):
        if path.is_file():
            return path
    wavs = sorted(scenario_dir.glob("*.wav"))
    if wavs:
        return wavs[0]
    raise FileNotFoundError(f"no audio for scenario {scenario_dir.name}")


def _resolve_reference_csv(scenario_dir: Path, root: Path, truth: dict) -> Optional[Path]:
    synth = root / "synthetic"
    names = [truth.get("reference_csv"), "reference_trace.csv", "reference.csv", "grid.csv"]
    for name in names:
        if not name:
            continue
        for path in (scenario_dir / Path(name), synth / Path(name).name,
                     root / "reference" / Path(name).name):
            if path.is_file():
                return path
    shared = sorted((root / "reference").glob("*.csv")) + sorted(synth.glob("*.csv"))
    return shared[0] if shared else None


def _resolve_reference_dir(scenario_dir: Path, root: Path, truth: dict) -> Optional[Path]:
    names = [truth.get("reference_session_dir"), truth.get("reference_session_id"),
             "reference_raw", "raw", "session"]
    for name in names:
        if not name:
            continue
        for path in (scenario_dir / str(name), root / "synthetic" / "reference" / str(name),
                     root / "reference" / str(name)):
            if path.is_dir() and (any(path.glob("*.json")) or any(path.glob("*.bin"))):
                return path
    # build_dataset writes ONE raw session in place: <synthetic>/reference/
    # {manifest.json, blocks.jsonl, samples.bin} — there is no session subdirectory.
    for path in (root / "synthetic" / "reference", root / "reference"):
        if (path / "manifest.json").is_file():
            return path
    for path in sorted(scenario_dir.iterdir()):
        if path.is_dir() and (path / "manifest.json").is_file():
            return path
    return None


def claim_from_truth(truth: dict) -> Optional[tuple[str, str]]:
    claim = truth.get("claimed_interval_utc")
    if isinstance(claim, (list, tuple)) and len(claim) == 2:
        return (str(claim[0]), str(claim[1]))
    start, duration = truth.get("true_start_utc"), truth.get("true_duration_s")
    if start and duration:
        from datetime import datetime, timedelta
        begin = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        return (begin.isoformat(), (begin + timedelta(seconds=float(duration))).isoformat())
    return None


def expectation_for(scenario_id: str, *, claim: str = "truth") -> Expectation:
    key = f"{scenario_id.split('_')[0]}"
    if scenario_id.startswith("A_") and claim == "none":
        return EXPECTED["A_no_claim"]
    for known in EXPECTED:
        if scenario_id == known or scenario_id.startswith(known.split("_")[0] + "_"):
            return EXPECTED[known]
    return EXPECTED.get(key, Expectation((INCONCLUSIVE,), (CONSISTENT, EDITS, INCONCLUSIVE, INCONSISTENT),
                                         (), "unknown scenario: observed outcome reported"))


def check_status(scenario_id: str, final: Any, *, claim: str = "truth", context: str = "") -> Expectation:
    """Assert the observed status is acceptable; xfail (with the outcome) if not preferred."""
    expected = expectation_for(scenario_id, claim=claim)
    observed = str(final.status)
    detail = (f"{scenario_id}{context}: observed {observed}; preferred "
              f"{'/'.join(expected.preferred)}; reason_codes={list(final.reason_codes)}")
    assert observed not in expected.forbidden, f"FORBIDDEN outcome — {detail}"
    assert observed in expected.acceptable, f"UNEXPECTED outcome — {detail}; acceptable={expected.acceptable}"
    if observed not in expected.preferred:
        pytest.xfail(f"NOT PREFERRED — {detail}. {expected.note}")
    print(f"[e2e] {detail}")
    return expected


# --------------------------------------------------------------------------- fixtures
def pytest_collection_modifyitems(config, items):
    """Every test in this folder is e2e + slow, even if a module forgets the mark."""
    here = Path(__file__).parent
    for item in items:
        if here in Path(str(item.fspath)).parents:
            item.add_marker(pytest.mark.e2e)
            item.add_marker(pytest.mark.slow)


@pytest.fixture(scope="session")
def api() -> dict:
    return {
        "run_examination": resolve(RUN_FN_PROBES, "run_examination"),
        "store_cls": resolve(STORE_PROBES, "InMemoryResultStore"),
    }


@pytest.fixture(scope="session")
def data_root(tmp_path_factory) -> Path:
    """A throw-away data root for the whole session.

    The API and every service reject paths outside ``get_data_root()``
    (path-traversal guard), so the generated dataset must live INSIDE the data
    root: redirect SAMAY_DATA_ROOT at the session and restore it afterwards.
    """
    root = tmp_path_factory.mktemp("samay_e2e_root")
    previous = os.environ.get("SAMAY_DATA_ROOT")
    os.environ["SAMAY_DATA_ROOT"] = str(root)
    from app.core.paths import ensure_dirs

    ensure_dirs()
    try:
        yield root
    finally:
        if previous is None:
            os.environ.pop("SAMAY_DATA_ROOT", None)
        else:
            os.environ["SAMAY_DATA_ROOT"] = previous


@pytest.fixture(scope="session")
def scenarios(data_root: Path) -> dict:
    """{scenario_id: {audio, truth, reference_dir, reference_csv}} built once."""
    found = build_quick_dataset(data_root)
    out: dict[str, dict] = {}
    for truth_path in found:
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        scenario_dir = truth_path.parent
        scenario_id = str(truth.get("scenario_id") or scenario_dir.name)
        out[scenario_id] = {
            "audio": _resolve_audio(scenario_dir, truth),
            "truth": truth,
            "reference_dir": _resolve_reference_dir(scenario_dir, data_root, truth),
            "reference_csv": _resolve_reference_csv(scenario_dir, data_root, truth),
            "dir": scenario_dir,
        }
    assert out, "build_dataset produced no scenarios"
    for entry in out.values():
        assert entry["truth"].get("data_kind") == "synthetic", "scenario is not labelled synthetic"
    print(f"[e2e] scenarios: {sorted(out)}")
    return out


@pytest.fixture(scope="session")
def examine(api, data_root):
    """Low-level runner: examine(audio_path, reference=..., claim=..., **config overrides)."""
    run_fn = api["run_examination"]
    store_cls = api["store_cls"]

    def _run(audio_path: Path, *, reference: Any = None, claim: Any = None,
             analysis_id: str = "E2E-ANALYSIS", evidence_id: str = "E2E-EVIDENCE",
             match_config: Any = None, extra: Optional[dict] = None) -> tuple[Any, dict, float]:
        from app.schemas.api import ExamineRequest

        store = store_cls()
        overrides = dict(extra or {})
        if match_config is not None:
            overrides["match"] = match_config.model_dump(mode="json")
        request = ExamineRequest(
            audio_path=str(audio_path),
            reference_source="" if reference is None else str(reference),
            claimed_interval_utc=claim,
            evidence_id=evidence_id,
            **overrides,
        )
        started = time.monotonic()
        raw = run_fn(request, store, analysis_id)
        elapsed = time.monotonic() - started
        final, _ = unwrap_result(raw)
        return final, normalise_artifacts(_store_artifacts(store, analysis_id, final)), elapsed

    return _run


@pytest.fixture(scope="session")
def run(scenarios, examine):
    """run(scenario_id, reference="csv"|"raw", claim="truth"|"none"|"truth_json")."""
    cache: dict[tuple, tuple] = {}

    def _run(scenario_id: str, reference: str = "csv", claim: str = "truth", *,
             use_cache: bool = True, match_config: Any = None):
        if scenario_id not in scenarios:
            pytest.xfail(f"scenario {scenario_id!r} not produced by build_dataset --quick "
                         f"(have {sorted(scenarios)})")
        entry = scenarios[scenario_id]
        if reference == "raw":
            source = entry["reference_dir"]
            if source is None:
                pytest.xfail(f"{scenario_id}: no raw reference session in the quick dataset")
        else:
            source = entry["reference_csv"]
            if source is None:
                pytest.fail(f"{scenario_id}: no reference CSV found in the quick dataset")
        truth = entry["truth"]
        if claim == "none":
            interval = None
        elif claim == "truth_json":
            interval = truth.get("claimed_interval_utc")
            interval = tuple(interval) if isinstance(interval, list) else interval
        else:
            interval = claim_from_truth(truth)
        key = (scenario_id, reference, claim, id(match_config))
        if use_cache and key in cache:
            return cache[key]
        final, artifacts, elapsed = examine(entry["audio"], reference=source, claim=interval,
                                            match_config=match_config)
        print(f"[e2e] {scenario_id} ref={reference} claim={claim}: {final.status} in {elapsed:.1f}s")
        cache[key] = (final, artifacts)
        return final, artifacts

    return _run


@pytest.fixture(scope="session")
def write_wav(data_root):
    """Write a float64 mono WAV; returns its path (used by robustness/negative tests)."""
    import soundfile as sf

    def _write(name: str, samples: np.ndarray, fs: int) -> Path:
        path = data_root / "generated" / f"{name}.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(path), np.asarray(samples, dtype=np.float64), int(fs), subtype="PCM_16")
        return path

    return _write


@pytest.fixture(scope="session")
def independent_clip(write_wav, data_root):
    """Audio from an INDEPENDENT grid trace (B5-Q fallback generator)."""
    from app.experiments._common import fallback_reference, fallback_scenario

    def _make(index: int, *, duration_s: float = 240.0) -> Path:
        reference = fallback_reference(duration_s + 120.0, 100000 + index * 977, 1.0)
        scenario = fallback_scenario(reference, kind="negative", duration_s=duration_s,
                                     enf_to_noise_db=-10.0, seed=200000 + index,
                                     scenario_id=f"negative-{index:02d}")
        # The generator renders at FALLBACK_FS_HZ (2000 Hz); writing those samples as
        # 8 kHz multiplied every hum frequency by 4, so the clips carried no ENF at the
        # 100/150/200 Hz nominal centres and the whole negative-control sweep was
        # accepted by the quality gate's LOW_SNR path instead of testing the null.
        return write_wav(f"negative_{index:02d}", scenario.audio.samples,
                         int(scenario.audio.sample_rate_hz))

    return _make


@pytest.fixture
def deep_copy():
    return copy.deepcopy
