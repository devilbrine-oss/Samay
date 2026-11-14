# SAMAY — Operations

Everything here is offline. There is no cloud dependency and no network access is
required; the only sockets are loopback (API, dashboard, optional device).

## Start / stop

```bash
python scripts/start_all.py            # backend :8000 + dashboard :3000, seeds if needed
python scripts/start_all.py --no-frontend
python scripts/run_backend.py --seed-demo --reload
```

`Ctrl-C` stops both children cleanly. Logs stream to `<data root>/logs/backend.log`
and `frontend.log`. The data root is printed at startup (default `data/`; override
with `SAMAY_DATA_ROOT`), and the database URL with `SAMAY_DB_URL`.

## Daily checklist (before the hall opens)

1. `python scripts/preflight.py` — exit code 0 means every check passed.
2. `python scripts/seed_demo.py --quick` (idempotent) so the Evidence page and the
   reference picker are populated.
3. Start the stack, open the dashboard, confirm `/api/health` shows
   `database: ok` and a non-zero `evidence_count`.
4. `POST /api/reference/simulator/start` (or Live Monitor → Simulator → Start) and
   check the device card shows **SIMULATED DEVICE — not a measurement**.
5. Run scenario A once; confirm the verdict is CONSISTENT and the report opens.
6. `python scripts/backup_data.py` — one backup before the hall opens.

## Backup & restore

```bash
python scripts/backup_data.py                        # backups/samay-backup-<UTC>.zip
python scripts/backup_data.py --verify <zip>         # re-hash every member
python scripts/backup_data.py --restore <zip> --to <empty dir>
```

The SQLite database is snapshotted with `sqlite3.Connection.backup` (never a raw
copy of a live file). Restore refuses a non-empty target. Never delete evidence to
"clean up": restore to a new directory instead.

## What each failure looks like, and what to do

| Symptom | Likely cause | What to do |
|---|---|---|
| Live Monitor device card stays grey, `blocks_received` 0 | wrong port / cable / device not flashed | check the port list, replug the USB cable (HELLO is re-sent), then Start again |
| `DEVICE_TIMEOUT` (504) | no `HELLO` within 5 s | verify baud 921600, reflash, try USB serial before TCP |
| `NO_ACTIVE_SESSION` (409) on Stop | nothing was running | harmless; Start first |
| `SESSION_ACTIVE` (409) on Start | a session is already streaming | Stop first (only one source at a time) |
| Gaps in the reference (`ReferenceHealth.gaps`) | dropped blocks / Wi-Fi interference | finish the run; gaps are never bridged — a claim inside a gap is honestly inconclusive |
| `database: unavailable` on `/api/health` | DB locked, disk full, permissions | close other processes, free space > 1 GB, restart; the engine still runs from `results/` |
| Disk full | long sessions + audio | run `backup_data.py`, archive old evidence, keep > 1 GB free |
| Port 8000 in use | another uvicorn | `--port 8001` and open the dashboard's API setting |
| `REPORT_NOT_READY` (404) | report not generated yet | `POST /api/reports/{id}/regenerate` (or let the examiner's hook run) |
| `preflight` fails | environment changed | read the failing line; never stage with a failing preflight |
| Analysis stuck in a non-terminal state | process was killed | restart: `ScienceExaminer.recover_interrupted()` marks it TECHNICAL_FAILURE ("interrupted by restart") |

## If live ENF is absent

Say so, and use the reference path you actually have:

1. Simulator (synthetic, labelled) — demonstrates the full pipeline end to end.
2. Prerecorded measured reference (`data/reference/<session>/`) — the honest
   "measured" case.
3. Audio-only runs: no reference ⇒ `INCONCLUSIVE` / `REFERENCE_MISSING`. That is a
   valid result; do not present it as a finding about the recording.

## What not to claim on stage

* Never say a file is fake, authentic, genuine, forged or tampered. The closed
  vocabulary is CONSISTENT / INCONSISTENT / EDIT INDICATORS / INCONCLUSIVE /
  TECHNICAL FAILURE, and every report ends with "evidence for expert review, not
  proof".
* Never call synthetic data measured. The watermark and the amber simulator banner
  exist for that reason.
* Never quote a timestamp without its uncertainty ("± … ms, uncalibrated").
* Never present the edit flags as confirmed edits: the detector is unvalidated and
  the false-alarm rate is unmeasured.

## Switching reference sources

| Source | How | data_kind |
|---|---|---|
| Simulator | Live Monitor → Simulator, or `POST /api/reference/simulator/start` | synthetic |
| USB serial | Live Monitor → USB serial (port list) → Start | measured |
| TCP | `POST /api/reference/tcp/start` (loopback/RFC1918 only) | measured |
| Prerecorded | `POST /api/reference/upload` then `…/process` | measured |

Only one source may be active; `POST /api/reference/stop` stops whatever is
running (idempotent).

## Logs and audit

* Application logs: `<data root>/logs/`.
* `audit_events` is append-only (ORM events + SQLite triggers). Every intake,
  verification, transition and report generation appends a row; do not try to
  edit or delete it — the database refuses.
