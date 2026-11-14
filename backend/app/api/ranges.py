"""Single-range ``FileResponse`` helper shared by the audio endpoints (batch E5-Q).

Extracted from ``science_routes`` (behaviour unchanged) so the platform routes can
serve audio without importing the audio engine (which pulls in pandas).
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse, StreamingResponse

_CHUNK = 1024 * 1024


def ranged(path: Path, request: Request, media_type: str):
    """``FileResponse`` with manual single-range support (206) so players can seek."""
    size = path.stat().st_size
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(path, media_type=media_type, headers={"Accept-Ranges": "bytes"})
    try:
        unit, spec = range_header.split("=", 1)
        start_s, end_s = spec.split("-", 1)
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else size - 1
        if unit.strip() != "bytes" or start < 0 or end >= size or start > end:
            raise ValueError
    except ValueError:
        return StreamingResponse(iter(()), status_code=416,
                                 headers={"Content-Range": f"bytes */{size}"})
    length = end - start + 1

    def stream():
        with path.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining:
                chunk = fh.read(min(_CHUNK, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(stream(), status_code=206, media_type=media_type, headers={
        "Content-Range": f"bytes {start}-{end}/{size}",
        "Accept-Ranges": "bytes", "Content-Length": str(length),
    })
