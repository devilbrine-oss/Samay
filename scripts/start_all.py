#!/usr/bin/env python
"""One command for the exhibition laptop: backend + dashboard, loopback only.

    python scripts/start_all.py [--no-frontend] [--skip-seed]

Checks Python/Node versions, creates the data directories, seeds the demo world
when there is no synthetic data yet, starts uvicorn and Next.js as child
processes, waits for both to answer, prints the banner and the data-kind legend,
and stops the children cleanly on Ctrl-C. Logs go to ``<data root>/logs``. No
shell-specific syntax: works from PowerShell and bash.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
FRONTEND = REPO_ROOT / "frontend"

BANNER = r"""
  ____    _    __  __    _   __   __
 / ___|  / \  |  \/  |  / \  \ \ / /
 \___ \ / _ \ | |\/| | / _ \  \ V /
  ___) / ___ \| |  | |/ ___ \  | |
 |____/_/   \_\_|  |_/_/   \_\ |_|
"""
LEGEND = """Data kinds you will see:
  LIVE       a device is streaming right now (measured)
  MEASURED   recorded reference audio (measured)
  SYNTHETIC  generated: pipeline demonstration, NOT a measurement
  PLACEHOLDER UI sample data (mock mode)
NO NETWORK ACCESS REQUIRED."""


def _wait(url: str, label: str, timeout_s: float = 90.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status < 500:
                    print(f"[samay] {label} ready: {url}")
                    return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.5)
    print(f"[samay] {label} did not answer within {timeout_s:g}s: {url}")
    return False


def _node_ok() -> bool:
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node or not npm:
        return False
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    major = int(version.lstrip("v").split(".")[0]) if version.startswith("v") else 0
    return major >= 18


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Start SAMAY (backend + dashboard, loopback).")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-frontend", action="store_true")
    parser.add_argument("--skip-seed", action="store_true")
    args = parser.parse_args(argv)

    if sys.version_info < (3, 10):
        print("Python 3.10+ is required")
        return 1
    sys.path.insert(0, str(BACKEND))
    from app.core.paths import ensure_dirs, get_data_root, synthetic_dir

    ensure_dirs()
    data_root = get_data_root()
    logs = data_root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    print(BANNER)
    print(f"data root : {data_root}")
    print(f"database  : {os.environ.get('SAMAY_DB_URL') or data_root / 'samay.db'}")
    print(f"logs      : {logs}")

    if not args.skip_seed and not list(synthetic_dir().glob("*/truth.json")):
        print("[samay] seeding the demo world (synthetic) ...")
        subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "seed_demo.py"), "--quick"],
                       cwd=str(REPO_ROOT), check=False)

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(BACKEND), env.get("PYTHONPATH", "")])
    children: list[subprocess.Popen] = []
    backend_log = (logs / "backend.log").open("w", encoding="utf-8")
    children.append(subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", args.host,
         "--port", str(args.port)], cwd=str(BACKEND), env=env,
        stdout=backend_log, stderr=subprocess.STDOUT))

    if not args.no_frontend:
        if not _node_ok():
            print("[samay] Node 18+ / npm not found: backend only")
        else:
            frontend_log = (logs / "frontend.log").open("w", encoding="utf-8")
            npm_cmd = shutil.which("npm") or "npm"
            command = [npm_cmd, "run", "start"] if (FRONTEND / ".next" / "BUILD_ID").is_file() else [npm_cmd, "run", "dev"]
            children.append(subprocess.Popen(command, cwd=str(FRONTEND),
                                             stdout=frontend_log, stderr=subprocess.STDOUT))

    ok = _wait(f"http://{args.host}:{args.port}/api/health", "backend")
    if not args.no_frontend and len(children) > 1:
        _wait("http://localhost:3000", "dashboard")
    print(f"\n  API       http://{args.host}:{args.port}/docs")
    print(f"  dashboard http://localhost:3000\n")
    print(LEGEND)

    def _stop(*_args):
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover
                child.kill()
        sys.exit(0 if ok else 1)

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    try:
        while all(child.poll() is None for child in children):
            time.sleep(1)
    except KeyboardInterrupt:  # pragma: no cover
        _stop()
    return 0 if ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
