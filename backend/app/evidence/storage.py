"""Evidence filesystem helpers (CONTRACT v1.1 §2).

Layout for one evidence record::

    <data root>/evidence/<evidence_id>/
        original/<safe_name>          immutable original (read-only, best effort)
        working/<safe_name>           working copy the engine reads
        working/<safe_name>.meta.json sidecar
        manifest.json                 EvidenceManifest

Every path crossing this module is checked to stay inside the data root: no
absolute paths, no ``..``, no backslashes, no symlink escapes. Manifests store
POSIX paths *relative* to the data root.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

from app.core.ids import is_valid_evidence_id
from app.core.paths import get_data_root
from app.evidence.validation import EvidenceError

CHUNK = 1024 * 1024


def evidence_dir(evidence_id: str) -> Path:
    """``<data root>/evidence/<evidence_id>``; ``ValueError`` for a malformed id."""
    if not is_valid_evidence_id(evidence_id):
        raise ValueError(f"invalid evidence id {evidence_id!r}")
    return get_data_root() / "evidence" / evidence_id


def to_relative(path: Path) -> str:
    """POSIX path relative to the data root; ``ValueError`` if it escapes."""
    root = get_data_root()
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError as exc:
        raise ValueError(f"path {path!r} is outside the data root") from exc


def from_relative(rel: str) -> Path:
    """Resolve a manifest path under the data root, rejecting every escape form."""
    raw = str(rel or "")
    if not raw or raw.startswith(("/", "\\", "~")) or "\\" in raw:
        raise ValueError(f"path must be a relative POSIX path: {rel!r}")
    if os.path.isabs(raw) or (len(raw) > 1 and raw[1] == ":"):
        raise ValueError(f"absolute paths are not allowed: {rel!r}")
    if ".." in raw.split("/"):
        raise ValueError(f"path traversal is not allowed: {rel!r}")
    root = get_data_root()
    resolved = (root / raw).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"path resolves outside the data root: {rel!r}")
    return resolved


def write_atomic(path: Path, data: bytes) -> None:
    """Write bytes through a temp file in the same directory, then ``os.replace``."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp: str | None = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, suffix=".tmp", delete=False) as fh:
            tmp = fh.name
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None and os.path.exists(tmp):
            os.unlink(tmp)


def sha256_file(path: Path, chunk: int = CHUNK) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def stream_to_file(chunks: Iterable[bytes], dest: Path, *, max_bytes: int) -> tuple[str, int]:
    """Stream chunks to ``dest`` while hashing; abort and delete on overflow.

    Returns:
        ``(sha256_hex, size_bytes)`` of the bytes written.

    Raises:
        EvidenceError: ``FILE_TOO_LARGE`` (partial file removed) or ``DECODE_FAILURE``
            when the stream is empty.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    try:
        with dest.open("wb") as out:
            for chunk in chunks:
                if not chunk:
                    continue
                size += len(chunk)
                if size > max_bytes:
                    raise EvidenceError("FILE_TOO_LARGE", f"upload exceeds {max_bytes} bytes")
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if size == 0:
            raise EvidenceError("DECODE_FAILURE", "upload is empty")
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return digest.hexdigest(), size


def make_read_only(path: Path) -> None:
    """Best-effort ``chmod 0o444``; Windows may ignore it, so failures are swallowed."""
    try:
        os.chmod(path, 0o444)
    except OSError:
        pass
