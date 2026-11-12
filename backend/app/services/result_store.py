"""Thread-safe artifact store (batch B5). Atomic JSON writes; path-safe ids/names."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel

_ALLOWED_NAMES = frozenset({"quality", "extraction", "reference", "match", "edits", "final", "job", "request"})
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
M = TypeVar("M", bound=BaseModel)


class ResultNotFound(KeyError):
    """Requested artifact does not exist (KeyError subclass per contract)."""


def _validate(analysis_id: str, name: str) -> None:
    if not isinstance(analysis_id, str) or not _ID_RE.fullmatch(analysis_id):
        raise ValueError(f"invalid analysis_id {analysis_id!r} (must match ^[A-Za-z0-9_-]{{1,64}}$)")
    if name not in _ALLOWED_NAMES:
        raise ValueError(f"invalid artifact name {name!r} (allowed: {sorted(_ALLOWED_NAMES)})")


class ResultStore(Protocol):
    def save(self, analysis_id: str, name: str, model: BaseModel) -> None: ...
    def load(self, analysis_id: str, name: str, model_cls: type[M]) -> M: ...
    def exists(self, analysis_id: str, name: str) -> bool: ...
    def list_analyses(self) -> list[str]: ...


class FileResultStore:
    """<root>/<analysis_id>/<name>.json, written via temp file + os.replace."""

    def __init__(self, root: Path):
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _path(self, analysis_id: str, name: str) -> Path:
        _validate(analysis_id, name)
        return self._root / analysis_id / f"{name}.json"

    def save(self, analysis_id: str, name: str, model: BaseModel) -> None:
        path = self._path(analysis_id, name)
        payload = model.model_dump_json()
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp: str | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    "w", dir=path.parent, suffix=".tmp", delete=False, encoding="utf-8"
                ) as fh:
                    tmp = fh.name
                    fh.write(payload)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, path)
                tmp = None
            finally:
                if tmp is not None and os.path.exists(tmp):
                    os.unlink(tmp)

    def load(self, analysis_id: str, name: str, model_cls: type[M]) -> M:
        path = self._path(analysis_id, name)
        with self._lock:
            if not path.is_file():
                raise ResultNotFound(f"{analysis_id}/{name}")
            return model_cls.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def exists(self, analysis_id: str, name: str) -> bool:
        return self._path(analysis_id, name).is_file()

    def list_analyses(self) -> list[str]:
        with self._lock:
            return sorted(p.name for p in self._root.iterdir() if p.is_dir() and _ID_RE.fullmatch(p.name))


class InMemoryResultStore:
    """Test store; serialises to JSON for the same isolation semantics as disk."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str], str] = {}
        self._lock = threading.RLock()

    def save(self, analysis_id: str, name: str, model: BaseModel) -> None:
        _validate(analysis_id, name)
        with self._lock:
            self._data[(analysis_id, name)] = model.model_dump_json()

    def load(self, analysis_id: str, name: str, model_cls: type[M]) -> M:
        _validate(analysis_id, name)
        with self._lock:
            try:
                raw = self._data[(analysis_id, name)]
            except KeyError as exc:
                raise ResultNotFound(f"{analysis_id}/{name}") from exc
            return model_cls.model_validate(json.loads(raw))

    def exists(self, analysis_id: str, name: str) -> bool:
        _validate(analysis_id, name)
        with self._lock:
            return (analysis_id, name) in self._data

    def list_analyses(self) -> list[str]:
        with self._lock:
            return sorted({k[0] for k in self._data})
