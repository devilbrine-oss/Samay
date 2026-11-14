"""Train the demo quality model into the model registry (batch E6-Q).

    python scripts/train_demo_models.py [--quick] [--seed 42]

Everything it trains on is synthetic: this demonstrates the pipeline, not
real-world performance. The script writes ``quality_demo.joblib`` and
``quality_demo.card.json`` to ``<data root>/models`` via the hash-checked registry.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

BANNER = "SYNTHETIC DATA ONLY — pipeline demonstration"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train the SAMAY demo models (synthetic only).")
    parser.add_argument("--quick", action="store_true", help="12 sessions, 90 s clips (< 3 min)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="where the demo artifacts go (default: <data root>/synthetic/ml_demo)")
    args = parser.parse_args(argv)

    from app.core.logging_setup import setup_logging
    from app.core.paths import get_data_root, models_dir
    from app.experiments.ml_synthetic_demo import run_ml_demo
    from app.ml import registry

    setup_logging("INFO")
    out_dir = args.out_dir or (get_data_root() / "synthetic" / "ml_demo")
    print(BANNER)
    print(f"artifacts : {out_dir}")
    print(f"models    : {models_dir()}")

    report = run_ml_demo(out_dir=out_dir, quick=args.quick, seed=args.seed)
    quality = report.get("models", {}).get("quality", {})
    if not quality.get("trained"):
        print(f"quality model NOT trained: {quality.get('reason')}")
        return 1

    model = registry.load_model("ml_demo_quality")  # hash-checked
    path = registry.save_model(model, "quality_demo")
    card = path.with_suffix(".card.json")
    print(f"saved     : {path.name} + {card.name}")
    print(f"\n{BANNER}")
    return 0 if path.is_file() and card.is_file() else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
