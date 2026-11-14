#!/usr/bin/env python
"""Start the SAMAY backend on loopback (B9). Offline; never binds a public interface.

    python scripts/run_backend.py --build-demo
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))


def build_demo_dataset(out_dir: Path) -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(BACKEND), env.get("PYTHONPATH", "")])
    command = [sys.executable, "-m", "app.synthetic.build_dataset",
               "--out", str(out_dir), "--quick", "--seed", "42", "--fs", "8000"]
    print(f"[samay] building quick synthetic dataset: {' '.join(command)}")
    completed = subprocess.run(command, cwd=str(REPO_ROOT), env=env)
    if completed.returncode != 0:
        raise SystemExit(f"build_dataset failed with code {completed.returncode}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the SAMAY backend (loopback only).")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data-root", type=Path, default=None)
    parser.add_argument("--build-demo", action="store_true", help="build the quick dataset if missing")
    parser.add_argument("--seed-demo", action="store_true",
                        help="seed synthetic reference + evidence records (idempotent)")
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args(argv)

    if args.data_root is not None:
        os.environ["SAMAY_DATA_ROOT"] = str(args.data_root)
    from app.core.paths import ensure_dirs, get_data_root, synthetic_dir

    ensure_dirs()
    if args.build_demo and not list(synthetic_dir().glob("*/truth.json")):
        build_demo_dataset(synthetic_dir())
    if args.seed_demo:
        subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "seed_demo.py"), "--quick"],
                       cwd=str(REPO_ROOT), check=False)

    from app.database.engine import get_db_url

    print("=" * 72)
    print("SAMAY backend — SYNTHETIC DEMO DATA unless a measured reference is loaded")
    print(f"  data root {get_data_root()}")
    print(f"  database  {get_db_url()}")
    print(f"  API      http://{args.host}:{args.port}")
    print(f"  Docs     http://{args.host}:{args.port}/docs")
    print(f"  Health   http://{args.host}:{args.port}/api/health")
    print(f"  Data     {get_data_root()}")
    print("  Frontend http://localhost:3000  (run separately: see docs/RUN_ME.md)")
    print("=" * 72)

    import uvicorn

    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
