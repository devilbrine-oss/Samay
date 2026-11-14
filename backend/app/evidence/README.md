# app/evidence — evidence intake (owned by Engineer 02)

One audio file in, one immutable evidence record out.

```
evidence/<evidence_id>/
    original/<safe_name>            the uploaded bytes, chmod read-only (best effort)
    working/<safe_name>             byte-for-byte copy the engine reads
    working/<safe_name>.meta.json   recorded_start_utc, clock_uncertainty_ms, data_kind, …
    manifest.json                   EvidenceManifest (paths are relative POSIX)
```

| Module | Responsibility |
|---|---|
| `validation.py` | `MAX_UPLOAD_BYTES` (200 MB), allowed extensions (`.wav`, `.flac`), `sanitize_filename`, `validate_extension`, `probe_audio` (header only; rejects < 1 s and < 1000 Hz) and `EvidenceError` with its HTTP status codes. |
| `storage.py` | `evidence_dir`, `to_relative` / `from_relative` (every escape form rejected), `write_atomic`, `stream_to_file` (hashes while streaming, deletes the partial file), `sha256_file`, `make_read_only`. |
| `intake.py` | The intake procedure. Consent is mandatory; the original is hashed at intake and re-hashed before the manifest is accepted. Any failure removes the partial folder. **No database access.** |
| `service.py` | `EvidenceService`: `ingest`, `ingest_existing_file`, `get` (DB first, disk fallback re-registers), `list`, `verify`, `audio_path`, `original_path`, plus the `evidence.*` audit events. |

## Behaviour worth knowing

* **Duplicates are not errors.** The same SHA-256 twice creates a second record
  with `duplicate_of` set, so the chain of custody of every upload is visible.
* **`verify()` never raises on a mismatch.** It returns `ok: false`, sets the
  status to `rejected` and writes an audit row.
* **The DB is required for `ingest`.** If it cannot be opened the call raises:
  an upload with no auditable record is worse than a rejected upload.
* **Legacy folders are skipped, not fatal.** A directory without `manifest.json`
  (Engineer 01's prototype format) is logged and ignored by `list()`.
* A hash proves the bytes match a recorded digest. It says nothing about when or
  how the recording was made — say so wherever hashes are displayed.
