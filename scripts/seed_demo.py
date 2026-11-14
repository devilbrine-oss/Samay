#!/usr/bin/env python
"""Seed the demo world: synthetic dataset, reference session, evidence records.

    python scripts/seed_demo.py [--quick]

Everything it creates is labelled synthetic (``source="synthetic_demo"``,
``data_kind="synthetic"``). It is idempotent: a scenario that was already ingested
(with ``scenario:<id>`` in its notes) is skipped, so re-running never duplicates.

Writes ``<data root>/synthetic/demo_index.json``:
``scenario_id -> {evidence_id, claimed_interval_utc, expected_hint}``.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Seed the SAMAY demo data (synthetic only).")
    parser.add_argument("--quick", action="store_true", help="12 sessions / 90 s clips")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    from app.core.logging_setup import setup_logging
    from app.core.paths import ensure_dirs, get_data_root, synthetic_dir
    from app.synthetic.build_dataset import build

    setup_logging("INFO")
    ensure_dirs()
    out_dir = synthetic_dir()
    print("SYNTHETIC DATA ONLY — pipeline demonstration, not a measurement")

    manifest = build(out_dir, seed=args.seed, fs=8000, quick=args.quick)
    print(f"dataset   : {out_dir}")

    # ---- reference session: copy the builder's session and register it ---------
    from app.api import deps
    from app.core.paths import reference_dir
    from app.database import repositories as repo
    from app.schemas.platform import ReferenceSessionInfo

    db = deps.get_db()
    db.create_all()
    ref_src = out_dir / "reference"
    session_meta = json.loads((ref_src / "manifest.json").read_text(encoding="utf-8"))
    session_id = str(session_meta.get("session_id") or session_meta.get("id") or "REF-SYNTH-DEMO")
    target = reference_dir() / session_id
    if not target.is_dir():
        import shutil

        shutil.copytree(ref_src, target)
    root = get_data_root().resolve()
    info = ReferenceSessionInfo(
        session_id=session_id, device_id=session_meta.get("device_id"),
        source_kind="synthetic", data_kind="synthetic",
        fs_nominal_hz=session_meta.get("fs_hz") or session_meta.get("fs_nominal_hz"),
        path=target.resolve().relative_to(root).as_posix(),
        clock_sync_source="simulated", clock_uncertainty_ms=50.0,
        notes="synthetic demo reference session",
        created_utc=datetime.now(timezone.utc),
    )
    with db.session() as session:
        repo.upsert_reference_session(session, info)
    print(f"reference : {session_id}")

    # ---- evidence: one record per scenario (idempotent) -----------------------
    from app.evidence.service import EvidenceService

    service = EvidenceService(db)
    existing = {}
    for record in service.list(limit=500):
        for token in (record.notes or "").split():
            if token.startswith("scenario:"):
                existing[token.split(":", 1)[1]] = record.evidence_id

    index: dict[str, dict] = {}
    scenarios = manifest.get("scenarios", []) if isinstance(manifest, dict) else []
    for scenario in scenarios:
        scenario_id = str(scenario.get("scenario_id") or scenario.get("id"))
        folder = out_dir / scenario_id
        audio = folder / "audio.wav"
        if not audio.is_file():
            continue
        claimed = scenario.get("claimed_interval_utc") or scenario.get("claimed_interval")
        record = None
        if scenario_id in existing:
            record = service.get(existing[scenario_id])
        else:
            truth = {}
            truth_path = folder / "truth.json"
            if truth_path.is_file():
                truth = json.loads(truth_path.read_text(encoding="utf-8"))
            start_raw = (truth.get("true_start_utc") or truth.get("start_utc")
                         or scenario.get("true_start_utc"))
            start = None
            if isinstance(start_raw, str):
                try:
                    start = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                except ValueError:
                    start = None
            record = service.ingest_existing_file(
                audio, consent_recorded=True, consent_note="synthetic demo audio",
                notes=f"scenario:{scenario_id} synthetic demo audio",
                source="synthetic_demo", transfer_method="local_copy",
                data_kind="synthetic", recording_start_utc=start,
                clock_uncertainty_ms=50.0,
            )
        index[scenario_id] = {
            "evidence_id": record.evidence_id,
            "claimed_interval_utc": [_iso(v) for v in claimed] if isinstance(claimed, (list, tuple)) else None,
            "expected_hint": scenario.get("expected_status_hint") or scenario.get("expected_hint"),
            "data_kind": "synthetic",
        }

    (out_dir / "demo_index.json").write_text(json.dumps(index, indent=2, sort_keys=True) + "\n",
                                             encoding="utf-8")
    print(f"evidence  : {len(index)} scenario record(s) -> {out_dir / 'demo_index.json'}")
    print("SYNTHETIC DATA ONLY — never present this material as a measurement")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
