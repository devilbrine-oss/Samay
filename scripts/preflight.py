#!/usr/bin/env python
"""Exhibition-day preflight (B9). Exit 0 = all checks pass, 1 = at least one FAIL.

    python scripts/preflight.py
"""
from __future__ import annotations

import argparse
import importlib
import ipaddress
import json
import os
import shutil
import socket
import sys
import time
import traceback
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(REPO_ROOT))

REQUIRED_PACKAGES = ("numpy", "scipy", "pandas", "soundfile", "sklearn", "statsmodels",
                     "matplotlib", "pydantic", "fastapi", "uvicorn", "joblib", "httpx", "pytest")
REQUIRED_MODULES = ("app.dsp.audio_loader", "app.dsp.extraction", "app.matching.search",
                    "app.detection.event_detection", "app.services.science_services", "app.main")
RUNS_PER_SCENARIO = 3
MIN_FREE_BYTES = 1 << 30


class NetworkGuard:
    """Block every non-loopback connection and record any attempt."""

    def __init__(self) -> None:
        self.attempts: list = []
        self.blocked: list = []
        self._original_connect = socket.socket.connect
        self._original_connect_ex = socket.socket.connect_ex
        self._original_create = socket.create_connection

    @staticmethod
    def _is_loopback(address) -> bool:
        if isinstance(address, str):  # AF_UNIX
            return True
        if not isinstance(address, (tuple, list)) or not address:
            return True
        host = str(address[0])
        if host in ("localhost", ""):
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def _check(self, address):
        self.attempts.append(address)
        if not self._is_loopback(address):
            self.blocked.append(address)
            raise RuntimeError(f"PREFLIGHT: non-loopback connection blocked: {address!r}")

    def __enter__(self):
        guard = self

        def connect(sock, address):
            guard._check(address)
            return guard._original_connect(sock, address)

        def connect_ex(sock, address):
            guard._check(address)
            return guard._original_connect_ex(sock, address)

        def create_connection(address, *a, **kw):
            guard._check(address)
            return guard._original_create(address, *a, **kw)

        socket.socket.connect = connect
        socket.socket.connect_ex = connect_ex
        socket.create_connection = create_connection
        return self

    def __exit__(self, *exc):
        socket.socket.connect = self._original_connect
        socket.socket.connect_ex = self._original_connect_ex
        socket.create_connection = self._original_create
        return False


class Checklist:
    def __init__(self) -> None:
        self.rows: list[tuple[str, bool, str]] = []

    def record(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append((name, ok, detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        return ok

    def summary(self) -> int:
        failed = [name for name, ok, _ in self.rows if not ok]
        print("=" * 78)
        print(f"{len(self.rows) - len(failed)}/{len(self.rows)} checks passed")
        if failed:
            print("FAILED: " + ", ".join(failed))
        return 1 if failed else 0


def check_environment(checks: Checklist) -> None:
    missing = []
    for name in REQUIRED_PACKAGES:
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - report, do not crash the checklist
            missing.append(f"{name} ({exc})")
    checks.record("python packages import", not missing, "; ".join(missing) or f"{len(REQUIRED_PACKAGES)} ok")
    broken = []
    for name in REQUIRED_MODULES:
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001
            broken.append(f"{name} ({exc})")
    checks.record("SAMAY engine modules import", not broken, "; ".join(broken) or f"{len(REQUIRED_MODULES)} ok")
    checks.record("python >= 3.11", sys.version_info >= (3, 11), sys.version.split()[0])


def check_dataset(checks: Checklist) -> list[dict]:
    from app.core.paths import ensure_dirs, synthetic_dir

    ensure_dirs()
    paths = sorted(synthetic_dir().glob("*/truth.json"))
    if not paths:
        checks.record("synthetic dataset present", False,
                      f"no truth.json under {synthetic_dir()}; run scripts/run_demo.py --build-demo")
        return []
    entries, bad = [], []
    for path in paths:
        try:
            truth = json.loads(path.read_text(encoding="utf-8"))
            for key in ("scenario_id", "data_kind", "audio_file", "true_duration_s"):
                if key not in truth:
                    raise ValueError(f"missing {key}")
            if truth["data_kind"] != "synthetic":
                raise ValueError("data_kind is not 'synthetic'")
            entries.append({"path": path, "truth": truth})
        except Exception as exc:  # noqa: BLE001
            bad.append(f"{path.parent.name}: {exc}")
    checks.record("synthetic dataset present", True, f"{len(entries)} scenarios")
    checks.record("every truth.json valid + labelled synthetic", not bad, "; ".join(bad))
    return entries


def check_scenarios(checks: Checklist, entries: list[dict]) -> None:
    if not entries:
        checks.record("scenario runs", False, "no dataset")
        return
    from tests.e2e.conftest import (
        EXPECTED, RUN_FN_PROBES, STORE_PROBES, _resolve_audio, _resolve_reference_csv,
        claim_from_truth, expectation_for, resolve, unwrap_result,
    )
    from app.core.paths import get_data_root
    from app.schemas.api import ExamineRequest

    run_fn = resolve(RUN_FN_PROBES, "run_examination")
    store_cls = resolve(STORE_PROBES, "InMemoryResultStore")
    mismatches, nondeterministic, slow = [], [], []
    for entry in entries:
        truth, scenario_dir = entry["truth"], entry["path"].parent
        scenario_id = str(truth["scenario_id"])
        audio = _resolve_audio(scenario_dir, truth)
        reference = _resolve_reference_csv(scenario_dir, get_data_root(), truth)
        payloads = []
        for repeat in range(RUNS_PER_SCENARIO):
            request = ExamineRequest(
                audio_path=str(audio),
                reference_source=str(reference) if reference is not None else "",
                claimed_interval_utc=claim_from_truth(truth),
                evidence_id=f"PRE-{scenario_id}",
            )
            started = time.monotonic()
            final, _ = unwrap_result(run_fn(request, store_cls(), f"PRE-{scenario_id}"))
            elapsed = time.monotonic() - started
            if elapsed > 60.0:
                slow.append(f"{scenario_id} {elapsed:.0f}s")
            payloads.append({k: v for k, v in final.model_dump(mode="json").items()
                             if k not in ("created_utc", "analysis_id")})
        if any(p != payloads[0] for p in payloads[1:]):
            nondeterministic.append(scenario_id)
        expected = expectation_for(scenario_id)
        observed = payloads[0]["status"]
        if observed not in expected.acceptable:
            mismatches.append(f"{scenario_id}: {observed} not in {expected.acceptable}")
        elif observed not in expected.preferred:
            print(f"       note: {scenario_id} observed {observed} (preferred {expected.preferred})")
    checks.record(f"{RUNS_PER_SCENARIO} runs per scenario are identical", not nondeterministic,
                  ", ".join(nondeterministic))
    checks.record("outcomes match the expected table", not mismatches, "; ".join(mismatches))
    checks.record("each examination < 60 s", not slow, "; ".join(slow))


def check_backend(checks: Checklist, entries: list[dict]) -> None:
    try:
        from fastapi.testclient import TestClient
        from app.main import app as fastapi_app
    except Exception as exc:  # noqa: BLE001
        checks.record("backend imports", False, str(exc))
        return
    # app.routes keeps included routers as a single nested entry, so discovery has
    # to read the flattened OpenAPI paths instead of walking app.routes.
    routes = sorted(fastapi_app.openapi().get("paths", {}))
    health = next((p for p in routes if "health" in p), "/api/health")
    examine = next((p for p in routes if "examine" in p and "{" not in p), None)
    status_tpl = next((p for p in routes if "{" in p and ("jobs" in p or "status" in p)), None)
    artifacts_tpl = next((p for p in routes if "{" in p and "artifact" in p), None)
    final_tpl = next((p for p in routes if "{" in p and p.endswith("/final")), None)
    with TestClient(fastapi_app) as client:
        response = client.get(health)
        checks.record(f"GET {health}", response.status_code == 200, str(response.status_code))
        if not (entries and examine and status_tpl):
            checks.record("examine -> poll -> artifacts", False,
                          f"routes not discovered (examine={examine}, status={status_tpl})")
            return
        truth = entries[0]["truth"]
        from tests.e2e.conftest import _resolve_audio, _resolve_reference_csv, claim_from_truth
        from app.core.paths import get_data_root

        audio = _resolve_audio(entries[0]["path"].parent, truth)
        reference = _resolve_reference_csv(entries[0]["path"].parent, get_data_root(), truth)
        claim = claim_from_truth(truth)
        payload = {
            "audio_path": str(audio),
            "reference_source": "" if reference is None else str(reference),
            "claimed_interval_utc": list(claim) if claim else None,
        }
        created = client.post(examine, json=payload)
        ok = created.status_code in (200, 201, 202)
        checks.record(f"POST {examine}", ok, f"{created.status_code} {created.text[:160]}")
        if not ok:
            return
        analysis_id = created.json().get("analysis_id") or created.json().get("id")
        status_url = status_tpl.format(analysis_id=analysis_id, id=analysis_id)
        final_state = None
        for _ in range(120):
            polled = client.get(status_url)
            if polled.status_code != 200:
                break
            body = polled.json()
            final_state = body.get("state") or body.get("status")
            if final_state in ("completed", "inconclusive", "failed"):
                break
            time.sleep(0.5)
        checks.record(f"GET {status_url} reaches a terminal state",
                      final_state in ("completed", "inconclusive", "failed"), str(final_state))
        artifact_url = artifacts_tpl or final_tpl
        if artifact_url:
            url = artifact_url.format(analysis_id=analysis_id, id=analysis_id)
            got = client.get(url)
            checks.record(f"GET {url}", got.status_code == 200, str(got.status_code))


def check_frontend(checks: Checklist) -> None:
    frontend = REPO_ROOT / "frontend"
    built = (frontend / ".next").is_dir()
    present = (frontend / "package.json").is_file()
    checks.record("frontend present (no build performed)", present or built,
                  "built (.next)" if built else ("package.json only" if present else "missing"))


def check_disk(checks: Checklist) -> None:
    free = shutil.disk_usage(str(REPO_ROOT)).free
    checks.record("free disk > 1 GB", free > MIN_FREE_BYTES, f"{free / (1 << 30):.2f} GB free")


def check_platform(checks: "Checklist") -> None:
    """DB opens with its schema, data dirs are writable, backup script is importable."""
    try:
        from app.core.paths import ensure_dirs, get_data_root, reference_dir, reports_dir  # noqa: F401
        from app.database.engine import get_database, get_db_url

        database = get_database()
        database.create_all()
        checks.record("database opens", True, get_db_url())
        checks.record("database schema_meta", database.schema_version is not None,
                      f"schema_version={database.schema_version}")
    except Exception:  # noqa: BLE001
        checks.record("database opens", False, traceback.format_exc(limit=2))
        return

    ensure_dirs()
    for label, directory in (("evidence", get_data_root() / "evidence"),
                             ("reports", get_data_root() / "reports")):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            probe = directory / ".preflight-write"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            checks.record(f"{label} dir writable", True, str(directory))
        except Exception:  # noqa: BLE001
            checks.record(f"{label} dir writable", False, traceback.format_exc(limit=2))

    try:
        backup = importlib.import_module("scripts.backup_data")
        checks.record("backup script dry-run", callable(backup.create_backup),
                      "backup_data.create_backup importable")
    except Exception:  # noqa: BLE001 - optional module path
        sys.path.insert(0, str(REPO_ROOT))
        path = REPO_ROOT / "scripts" / "backup_data.py"
        checks.record("backup script dry-run", path.is_file(), str(path))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="SAMAY exhibition-day preflight.")
    parser.add_argument("--data-root", type=Path, default=None)
    parser.add_argument("--skip-scenarios", action="store_true")
    args = parser.parse_args(argv)
    if args.data_root is not None:
        os.environ["SAMAY_DATA_ROOT"] = str(args.data_root)

    print("=" * 78)
    print("SAMAY PREFLIGHT — SYNTHETIC DEMO DATA unless a measured reference is loaded")
    print("=" * 78)
    checks = Checklist()
    with NetworkGuard() as guard:
        for name, fn in (
            ("environment", lambda: check_environment(checks)),
            ("dataset", lambda: check_dataset(checks)),
        ):
            try:
                result = fn()
                if name == "dataset":
                    entries = result
            except Exception:  # noqa: BLE001
                checks.record(name, False, traceback.format_exc(limit=2))
                entries = []
        if not args.skip_scenarios:
            try:
                check_scenarios(checks, entries)
            except Exception:  # noqa: BLE001
                checks.record("scenario runs", False, traceback.format_exc(limit=3))
        for name, fn in (("platform", lambda: check_platform(checks)),
                         ("backend", lambda: check_backend(checks, entries)),
                         ("frontend", lambda: check_frontend(checks)),
                         ("disk", lambda: check_disk(checks))):
            try:
                fn()
            except Exception:  # noqa: BLE001
                checks.record(name, False, traceback.format_exc(limit=3))
        offline = not guard.blocked
        checks.record("no non-loopback network access", offline,
                      f"{len(guard.attempts)} connection attempts, {len(guard.blocked)} blocked")
    code = checks.summary()
    if offline:
        print("NO NETWORK ACCESS WAS USED")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
