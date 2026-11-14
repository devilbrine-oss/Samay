#!/usr/bin/env python
"""Generate ``docs/API.md`` from the running app's OpenAPI schema.

    python scripts/gen_api_doc.py [--out docs/API.md]

Importing the app needs the audio stack; if it is unavailable the script says so
and exits non-zero instead of writing a partial document.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

METHODS = ("get", "post", "put", "delete", "patch")


def _schema_name(schema: dict) -> str:
    if "$ref" in schema:
        return str(schema["$ref"]).rsplit("/", 1)[-1]
    if schema.get("type") == "array":
        return f"list[{_schema_name(schema.get('items', {}))}]"
    return str(schema.get("type", "object"))


def render_openapi(spec: dict) -> str:
    lines = ["# SAMAY API", "",
             f"Generated from the OpenAPI {spec.get('openapi')} schema of `{spec['info']['title']} "
             f"{spec['info']['version']}`.", "",
             "Auth column: `token` means the route is mutating and requires `X-Samay-Token` "
             "when `SAMAY_API_TOKEN` is set.", "",
             "| Method | Path | Auth | Request | Response | Errors |",
             "|---|---|---|---|---|---|"]
    for path, operations in sorted(spec.get("paths", {}).items()):
        for method in METHODS:
            operation = operations.get(method)
            if not operation:
                continue
            body = operation.get("requestBody", {})
            content = body.get("content", {})
            request = "—"
            for media, payload in content.items():
                marker = "multipart" if "multipart" in media else "JSON"
                request = f"{marker} `{_schema_name(payload.get('schema', {}))}`"
                break
            responses = operation.get("responses", {})
            success = next((code for code in responses if str(code).startswith("2")), "200")
            response = _schema_name(responses.get(success, {}).get("content", {})
                                    .get("application/json", {}).get("schema", {"type": "—"}))
            errors = ", ".join(sorted(str(code) for code in responses
                                      if not str(code).startswith("2")))
            auth = "token" if method in ("post", "put", "delete", "patch") else "—"
            lines.append(f"| {method.upper()} | `{path}` | {auth} | {request} | {response} "
                         f"| {errors or '—'} |")
    lines += ["", "## Error envelope", "",
              "Every error is `{\"error\": {\"code\", \"message\", \"details\"}}` — never a stack "
              "trace, an absolute path or client input echoed back.", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Write docs/API.md from the app's OpenAPI schema.")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "docs" / "API.md")
    args = parser.parse_args(argv)
    try:
        from app.main import create_app

        spec = create_app().openapi()
    except Exception as exc:  # noqa: BLE001 - no audio stack, no document
        print(f"cannot build the OpenAPI schema: {type(exc).__name__}: {exc}")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_openapi(spec), encoding="utf-8")
    print(f"wrote {args.out} ({len(spec.get('paths', {}))} paths)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
