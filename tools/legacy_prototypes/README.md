# Legacy prototypes — REFERENCE / BENCHMARK ONLY

Everything under this directory is a **superseded prototype** kept for history and
for side-by-side comparison. It is **not** part of SAMAY and **must not be
imported** by `backend/app`, `scripts/`, `tests/` or the firmware.

* Nothing here is on `sys.path`; `pip install -e .` packages only `backend/app`.
* Nothing here is tested; there is no guarantee that it runs.
* Every behaviour that matters has a tested implementation in `backend/app`.

## `engineer01/` — Engineer 01's earlier end-to-end prototype

| File | Was | Known problems (do not copy) |
|---|---|---|
| `extract_enf.py` | `extract_enf.py` | Own **50 Hz-only** extractor; no harmonic normalisation to a fundamental-equivalent frequency; no uncertainty. |
| `detect_tampering.py` | `detect_tampering.py` | Emits the verdict `CONSISTENT…` **without any reference comparison and without checking the claimed interval** — a correlation alone is not evidence. |
| `prototype_examiner.py` | `examiner.py` | Hard-codes **"uncertainty calibrated ±250 ms"** although no validation study exists (the platform reports `uncalibrated`). |
| `2harmonics.py` | `2harmonics.py` | Ad-hoc 100/200 Hz ratio inspection; unvalidated 0.4 Hz jump threshold (the platform's edit detector is documented as unvalidated too, but with a measured false-alarm discussion in `FIXES.md`). |
| `prototype_intake_evidence.py` | `intake_evidence.py` | Sidecar/`metadata.json` intake with no immutable original, no working copy, no manifest and no `data_kind` labelling. |
| `prototype_database.py` | `database.py` | Free-form SQLite schema, no append-only audit trail, no migrations, no repositories. |
| `plot_spectrogram_main.py` | `main.py` | Demonstration script (spectrogram plot) that also called the extractor; renamed to say what it does. |
| `rec_into_tem.py` | `rec_into_tem.py` | Microphone recording helper; superseded by the evidence intake path. |
| `ENGINEER_01_IOT_AGENTIC_AI.md` | `01_ENGINEER_01_IOT_AGENTIC_AI.md` | The original responsibilities brief (historical context only). |
| `HISTORY.txt` | `Samay/.git` log | The nested repository's `git log --oneline` before its `.git` directory was removed. |

The real recordings and the sample evidence/report folders that lived in the
nested clone were moved to `tests/fixtures/real/` and
`tests/fixtures/legacy_e01/` (see the READMEs there).
