#!/usr/bin/env python
"""Back up (and verify/restore) the SAMAY data root.

    python scripts/backup_data.py                      # -> backups/samay-backup-<stamp>.zip
    python scripts/backup_data.py --verify <zip>       # re-hash every member
    python scripts/backup_data.py --restore <zip> --to <empty dir>

The SQLite database is copied with ``sqlite3.Connection.backup`` (a consistent
online snapshot), never by copying a live file. Restoring refuses to overwrite
anything: the target directory must be empty.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

INCLUDE_DIRS = ("evidence", "reports", "results", "reference")
DB_NAME = "samay.db"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _snapshot_db(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as src, \
            sqlite3.connect(destination) as dst:
        src.backup(dst)


def create_backup(data_root: Path, out_dir: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / f"samay-backup-{stamp}.zip"
    if archive.exists():  # pragma: no cover - one per second is impossible in practice
        raise SystemExit(f"refusing to overwrite {archive}")
    entries: list[dict] = []
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp) / "data"
        for name in INCLUDE_DIRS:
            source = data_root / name
            if source.is_dir():
                shutil.copytree(source, staging / name, symlinks=False)
        db_path = data_root / DB_NAME
        if db_path.is_file():
            _snapshot_db(db_path, staging / DB_NAME)
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for path in sorted(staging.rglob("*")):
                if not path.is_file():
                    continue
                relative = path.relative_to(staging).as_posix()
                bundle.write(path, relative)
                entries.append({"path": relative, "sha256": _sha256(path),
                                "size_bytes": path.stat().st_size})
            manifest = {
                "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "data_root": str(data_root),
                "files": entries,
                "file_count": len(entries),
            }
            bundle.writestr("BACKUP_MANIFEST.json",
                            json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(f"backup    : {archive} ({len(entries)} files)")
    return archive


def verify_backup(archive: Path) -> int:
    problems = 0
    with zipfile.ZipFile(archive) as bundle:
        manifest = json.loads(bundle.read("BACKUP_MANIFEST.json"))
        for entry in manifest["files"]:
            digest = hashlib.sha256(bundle.read(entry["path"])).hexdigest()
            if digest != entry["sha256"]:
                print(f"MISMATCH  {entry['path']}")
                problems += 1
    print(f"verify    : {archive} — {'OK' if problems == 0 else f'{problems} problem(s)'}")
    return 0 if problems == 0 else 1


def restore_backup(archive: Path, target: Path) -> int:
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        raise SystemExit(f"refusing to restore into a non-empty directory: {target}")
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(target)
    print(f"restore   : {archive} -> {target}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Back up, verify or restore SAMAY data.")
    parser.add_argument("--data-root", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--verify", type=Path, default=None)
    parser.add_argument("--restore", type=Path, default=None)
    parser.add_argument("--to", type=Path, default=None)
    args = parser.parse_args(argv)

    from app.core.paths import get_data_root

    if args.verify is not None:
        return verify_backup(args.verify)
    if args.restore is not None:
        if args.to is None:
            raise SystemExit("--restore needs --to <empty directory>")
        return restore_backup(args.restore, args.to)
    data_root = args.data_root or get_data_root()
    out_dir = args.out or (REPO_ROOT / "backups")
    create_backup(data_root, out_dir)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
