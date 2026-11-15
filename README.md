# SAMAY (समय) — Experimental ENF Audio-Forensics Platform

SAMAY compares the 50 Hz mains-frequency wander (Electrical Network Frequency, **ENF**) embedded in an audio recording against a timestamped power-grid reference trace and checks for internal phase/frequency discontinuities.

> **Experimental — Not Forensic-Certified.**
> Outputs are structured evidence and candidate intervals for expert review — never an "authentic / fake" or "real / deepfake" badge. Runs 100% offline on a laptop CPU (loopback sockets only; no cloud or GPU required).

---

## Core Principles & Safety Invariants

- **Closed Verdict Vocabulary:** Every analysis concludes with one of five statuses:
  - `CONSISTENT` — Audio ENF trace aligns with the reference within the claimed UTC interval.
  - `INCONSISTENT` — Significant match found outside the claimed interval, or reference contradicts the claim.
  - `EDIT_INDICATORS` — Internal phase/frequency discontinuity flags (CUSUM / segment shifts) detected for review.
  - `INCONCLUSIVE` — Honest "I don't know" when ENF SNR is too weak, clip is too short, claim is omitted, or reference coverage has gaps.
  - `TECHNICAL_FAILURE` — Unrecoverable processing or interrupted-job error.
- **Explicit Data-Kind Provenance:** Every trace, session, UI badge, and report is explicitly tagged `measured` or `synthetic`. Simulated and synthetic demo datasets carry a mandatory watermark and amber banner.
- **Non-Destructive Evidence Intake:** Uploaded audio (`.wav` / `.flac`) requires explicit speaker consent, is hashed (`SHA-256`) at intake, and is stored immutably alongside an append-only SQLite audit log (`audit_events`).
- **Hardware Electrical Safety:** The ESP32 reference logger only ever connects to an approved, certified, isolated extra-low-voltage (ELV) interface — never directly to mains wiring.

---

## Repository Structure

```text
samay-main/
├── backend/                # FastAPI application + scientific ENF engine (Python 3.11+)
│   └── app/
│       ├── acquisition/    # ESP32 binary frame protocol (CRC-16), serial/TCP receivers & simulator
│       ├── agent/          # Agent/LLM seam (ExaminerRunner protocol & guardrails)
│       ├── api/            # FastAPI routers (science, platform, evidence, reference, reports, ML)
│       ├── core/           # Call-time data paths, IDs, and 13-state analysis state machine
│       ├── database/       # SQLite WAL engine, repositories, and append-only audit triggers
│       ├── detection/      # Edit indicator detection (CUSUM, phase jumps, frequency/time-scale shifts)
│       ├── dsp/            # Bandpass filtering, harmonic extraction, Viterbi tracking, weighted fusion
│       ├── evidence/       # Consent-checked intake, SHA-256 verification, immutable storage
│       ├── experiments/    # Identifiability & edit-detection studies
│       ├── matching/       # Cross-correlation search, residual phase-randomized null, uncertainty
│       ├── ml/             # Advisory-only quality & offline edit-type models
│       ├── physics/        # Ornstein-Uhlenbeck (OU) grid model & configuration defaults
│       ├── reports/        # Deterministic bilingual report builder (English `en` & Nepali `ne`)
│       ├── schemas/        # Pydantic v2 contracts for science & platform APIs
│       ├── services/       # ScienceExaminer runner, job manager, state machine, verdict logic
│       └── synthetic/      # Reproducible synthetic ENF + audio scenario generator
├── frontend/               # Next.js 14 + TypeScript + Tailwind + Plotly + WaveSurfer dashboard
├── firmware/esp32/         # MicroPython reference logger firmware scope (Engineer 01)
├── scripts/                # Exhibition launcher, preflight, demo seeder, model trainer, backup tool
├── tests/                  # Comprehensive pytest suite (DSP, matching, detection, API, E2E, security)
├── docs/                   # Operations, API reference, demo checklist, decisions, and handoff docs
├── data/                   # Runtime data root (ignored in git except .gitkeep placeholders)
└── FIXES.md                # Engineering repair & calibration log
```

---

## Quick Start

### 1. Backend Environment (Python 3.11+)

**Windows (PowerShell):**
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend/requirements.txt
```

**Linux / macOS:**
```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r backend/requirements.txt
```

### 2. Frontend Environment (Node.js 20+)

```bash
cd frontend
npm install
cd ..
```

### 3. Run the Full Stack (One Command)

Seeds the synthetic demo corpus if missing, starts the FastAPI backend on `:8000`, and launches the Next.js dashboard on `:3000`:

```bash
python scripts/start_all.py
```

Useful flags:
- `python scripts/start_all.py --no-frontend` — Run backend only.
- `python scripts/run_backend.py --seed-demo --reload` — Run backend with hot reload.

---

## Exhibition Operations & Scripts

| Command | Description |
|---|---|
| `python scripts/preflight.py` | Runs exhibition readiness checks (imports, synthetic dataset, 3x determinism, API lifecycle, SQLite WAL, disk space, and zero non-loopback network guard). Exit code `0` = ready. |
| `python scripts/seed_demo.py --quick` | Idempotently populates demo scenarios (`A_original`, `B_edited_cut`, `C_wrong_claim`, `D_no_enf`, `E_weak_enf`) and reference traces. |
| `python scripts/backup_data.py` | Snapshots SQLite safely via `sqlite3.Connection.backup` and archives `data/` into `backups/samay-backup-<UTC>.zip`. |
| `python scripts/backup_data.py --verify <zip>` | Re-hashes every member of a backup archive. |
| `python scripts/train_demo_models.py` | Trains the advisory-only synthetic quality & edit models. |

### Environment Variables

- `SAMAY_DATA_ROOT` — Override the runtime data directory (defaults to `<repo>/data`).
- `SAMAY_DB_URL` — Override the SQLite database URL (defaults to `sqlite:///<data_root>/samay.db`).
- `SAMAY_API_TOKEN` — Optional token; when set, mutating requests require header `X-Samay-Token`.
- `SAMAY_DISABLE_DB` — Set to `1` to run in artifact-only mode without SQLite.
- `NEXT_PUBLIC_API_BASE` — Frontend API base URL (defaults to `http://127.0.0.1:8000`).

---

## Testing

Run the Python test suite from the repository root (`pytest.ini` configures `pythonpath = backend .`):

```bash
pytest -q
```

Run the frontend unit and component tests (Vitest + Testing Library):

```bash
cd frontend
npm test
```

---

## Documentation

- [docs/RUN_ME.md](docs/RUN_ME.md) — First-run setup and core platform workflow.
- [docs/OPERATIONS.md](docs/OPERATIONS.md) — Start/stop commands, troubleshooting table, reference switching, and backup/restore.
- [docs/DEMO_CHECKLIST.md](docs/DEMO_CHECKLIST.md) — Exhibition-day checklist, 3-minute & 5-minute demo scripts, and non-negotiable communication rules.
- [docs/API.md](docs/API.md) — Full HTTP endpoint specification and error envelope reference.
- [docs/DECISIONS.md](docs/DECISIONS.md) — Architectural and statistical design decisions.
- [docs/ML_FINDINGS.md](docs/ML_FINDINGS.md) — Advisory ML model scope and evaluation notes.
- [docs/HANDOFF_ENGINEER01.md](docs/HANDOFF_ENGINEER01.md) — Firmware (`firmware/esp32/`) and Agent (`backend/app/agent/`) integration contract.
- [FIXES.md](FIXES.md) — Detailed engineering repair log and null-model / CUSUM calibration benchmarks.
