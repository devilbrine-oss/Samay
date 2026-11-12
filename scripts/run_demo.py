#!/usr/bin/env python
"""Run every synthetic scenario and print the demo table (B9).

    python scripts/run_demo.py --build-demo
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(REPO_ROOT))

BANNER = "SYNTHETIC DEMO DATA — not a SAMAY measurement"


def _ensure_dataset() -> None:
    from app.core.paths import SYNTHETIC_DIR, ensure_dirs

    ensure_dirs()
    if list(Path(SYNTHETIC_DIR).glob("*/truth.json")):
        return
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(BACKEND), env.get("PYTHONPATH", "")])
    subprocess.run([sys.executable, "-m", "app.synthetic.build_dataset",
                    "--quick", "--seed", "42", "--fs", "8000"],
                   cwd=str(REPO_ROOT), env=env, check=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the SAMAY synthetic demo scenarios.")
    parser.add_argument("--build-demo", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    os.environ.setdefault("SAMAY_DATA_ROOT", str(REPO_ROOT))

    if args.build_demo:
        _ensure_dataset()
    from app.core.paths import RESULTS_DIR, SYNTHETIC_DIR, ensure_dirs
    from tests.e2e.conftest import (  # canonical adapters + truth parsing
        ARTIFACT_ACCESSORS, RUN_FN_PROBES, STORE_PROBES, _resolve_audio,
        _resolve_reference_csv, claim_from_truth, fill_kwargs, normalise_artifacts,
        resolve, unwrap_result,
    )

    ensure_dirs()
    run_fn = resolve(RUN_FN_PROBES, "run_examination")
    store_cls = resolve(STORE_PROBES, "InMemoryResultStore")

    rows = []
    print("=" * 110)
    print(BANNER)
    print("=" * 110)
    header = (f"{'scenario':<18}{'status':<38}{'timestamp':<14}{'rho':>7}{'p':>8}"
              f"{'unc ms':>9}{'quality':>10}{'events':>8}{'runtime':>9}")
    print(header)
    print("-" * 110)
    for truth_path in sorted(Path(SYNTHETIC_DIR).glob("*/truth.json")):
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        scenario_dir = truth_path.parent
        scenario_id = str(truth.get("scenario_id") or scenario_dir.name)
        audio = _resolve_audio(scenario_dir, truth)
        reference = _resolve_reference_csv(scenario_dir, Path(SYNTHETIC_DIR).parent.parent, truth)
        store = store_cls()
        kwargs = fill_kwargs(run_fn, {
            "audio": audio, "reference": reference, "claim": claim_from_truth(truth),
            "store": store, "analysis_id": f"DEMO-{scenario_id}", "evidence_id": f"DEMO-{scenario_id}",
        })
        import time

        started = time.monotonic()
        final, artifacts = unwrap_result(run_fn(**kwargs))
        elapsed = time.monotonic() - started
        row = {
            "scenario_id": scenario_id, "data_kind": "synthetic", "status": final.status,
            "timestamp_assessment": final.timestamp_assessment, "correlation": final.correlation,
            "empirical_p_value": final.empirical_p_value,
            "timestamp_uncertainty_ms": final.timestamp_uncertainty_ms,
            "quality_class": final.quality_class, "n_edit_events": len(final.edit_events),
            "reason_codes": list(final.reason_codes), "runtime_s": round(elapsed, 2),
            "final": final.model_dump(mode="json"),
        }
        rows.append(row)
        print(f"{scenario_id:<18}{final.status:<38}{str(final.timestamp_assessment or '-'):<14}"
              f"{(final.correlation if final.correlation is not None else float('nan')):>7.3f}"
              f"{(final.empirical_p_value if final.empirical_p_value is not None else float('nan')):>8.4f}"
              f"{(final.timestamp_uncertainty_ms or 0):>9.0f}{str(final.quality_class or '-'):>10}"
              f"{len(final.edit_events):>8}{elapsed:>8.1f}s")
    print("-" * 110)
    print(BANNER)

    out = args.out or (Path(RESULTS_DIR) / "demo_summary.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"banner": BANNER, "data_kind": "synthetic", "scenarios": rows},
                              indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(f"[samay] wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
