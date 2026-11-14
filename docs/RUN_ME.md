# RUN ME — SAMAY

Everything shipped in `datasets/synthetic` is **SYNTHETIC**. It is a pipeline
demonstration, not a SAMAY measurement. SAMAY is experimental and **not
forensic-certified**. It runs fully offline.

## 1. Create the environment

**Windows PowerShell**
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt

## Platform flow (batches E0–E7)

One command for the exhibition laptop (seeds the synthetic demo world if it is
missing, starts the backend and the dashboard, prints the data-kind legend):

```bash
python scripts/start_all.py
```

New endpoints used by the dashboard (full table in `docs/API.md`):

1. `POST /api/evidence/upload` — multipart WAV/FLAC + **required consent**, optional
   claimed recording start (UTC), clock uncertainty, device, environment, notes.
   Returns an `EvidenceManifest` whose `sha256` is shown with the caption *"a hash
   proves the bytes match a recorded digest, not when or how the recording was
   made"*.
2. `POST /api/analysis/start` — `{evidence_id, reference_source, claimed_interval_utc}`.
   Poll `GET /api/science/jobs/{id}`; the run's legal state path is visible at
   `GET /api/analysis/{id}`.
3. `GET /api/reports/{id}?lang=en|ne` — deterministic bilingual report; download
   with `…/download?lang=en&format=md` (or `json`), manifest at `…/manifest`.
4. `POST /api/reference/simulator/start` — the simulated ESP32 (always
   `data_kind="synthetic"`); serial/TCP sources exist for the real device.

Evidence page: `GET /api/evidence`, plus `POST /api/evidence/{id}/verify` to re-hash
the stored original. Live Monitor: `GET /api/reference/status` and `…/latest`.

Set `SAMAY_API_TOKEN` to require `X-Samay-Token` on every mutating request. Set
`SAMAY_DISABLE_DB=1` to run without the database (artifacts only — no evidence
upload, no audit).
