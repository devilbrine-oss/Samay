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
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(REPO_ROOT))

BANNER = "SYNTHETIC DEMO DATA — not a SAMAY measurement"


def _ensure_dataset() -> None:
    from app.core.paths import ensure_dirs, synthetic_dir

    ensure_dirs()
    if list(synthetic_dir().glob("*/truth.json")):
        return
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(BACKEND), env.get("PYTHONPATH", "")])
    subprocess.run([sys.executable, "-m", "app.synthetic.build_dataset",
                    "--out", str(synthetic_dir()), "--quick", "--seed", "42", "--fs", "8000"],
                   cwd=str(REPO_ROOT), env=env, check=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the SAMAY synthetic demo scenarios.")
    parser.add_argument("--build-demo", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.build_demo:
        _ensure_dataset()
    from app.core.paths import ensure_dirs, get_data_root, results_dir, synthetic_dir
    from app.schemas.api import ExamineRequest
    from tests.e2e.conftest import (  # canonical adapters + truth parsing
        RUN_FN_PROBES, STORE_PROBES, _resolve_audio, _resolve_reference_csv,
        claim_from_truth, resolve, unwrap_result,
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
    for truth_path in sorted(synthetic_dir().glob("*/truth.json")):
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        scenario_dir = truth_path.parent
        scenario_id = str(truth.get("scenario_id") or scenario_dir.name)
        audio = _resolve_audio(scenario_dir, truth)
        reference = _resolve_reference_csv(scenario_dir, get_data_root(), truth)
        request = ExamineRequest(
            audio_path=str(audio),
            reference_source=str(reference) if reference is not None else "",
            claimed_interval_utc=claim_from_truth(truth),
            evidence_id=f"DEMO-{scenario_id}",
        )
        started = time.monotonic()
        final, _ = unwrap_result(run_fn(request, store_cls(), f"DEMO-{scenario_id}"))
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

    out = args.out or (results_dir() / "demo_summary.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"banner": BANNER, "data_kind": "synthetic", "scenarios": rows},
                              indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(f"[samay] wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
