# FIXES — SAMAY repair log (Engineer 02)

One row per logical fix. Classification: **code bug** / **test bug** / **wrong spec**.
Every tolerance, threshold or PROVISIONAL default that changed is justified with a
number measured on this machine. Synthetic data is always labelled
`data_kind="synthetic"`.

Engineer 01's areas (`firmware/`, `backend/app/{agent,evidence,database,reports}/`,
`intake_evidence.py`, `database.py`, `examiner.py`, `samay.db`, `data/evidence`,
`data/reports`) were never touched.

---

## Task 1 — mechanical integration

| # | Failure | Class | Root cause | Change | Files |
|---|---------|-------|------------|--------|-------|
| 1 | `tests/dsp` collection: `stft_frames` not found | code bug | `extraction.py` imported it from `app.dsp.frequency`; it lives in `app.dsp.spectral` | import from the real module; audited every other cross-module import for the same fault | `backend/app/dsp/extraction.py` |
| 2 | `tests/ml` all blocked: `SyntaxError` line 177 | code bug | truncated/garbled statement in an f-string block | restored the intended model-card rendering | `backend/app/ml/model_card.py` |
| 3 | `test_trace_prepare`: `assert_array_equal` has no `equal_nan` | test bug | NumPy version in this venv does not accept `equal_nan` | NaN-safe comparison (`np.testing.assert_allclose(..., equal_nan=True)` on the finite mask) | `tests/matching/test_trace_prepare.py` |
| 4 | frontend vitest: 101 failures, `window.localStorage` undefined | code bug (test harness) | Node 26 + jsdom ships no storage globals | in-memory `localStorage`/`sessionStorage` in `frontend/tests/setup.ts`; no application logic changed | `frontend/tests/setup.ts`, `frontend/vitest.config.*` |
| 5 | every e2e test errors at setup | code bug | `build_dataset` requires `--out`, callers passed `--out-dir` or nothing | one convention: `python -m app.synthetic.build_dataset --out <dir> --seed 42 --fs 8000 [--quick]`; all callers updated | `scripts/run_demo.py`, `scripts/run_backend.py`, `tests/e2e/conftest.py` |

## Task 2 — one source of truth for paths

| # | Failure | Class | Root cause | Change | Files |
|---|---------|-------|------------|--------|-------|
| 6 | `datasets/…` and `data` hard-coded in 10+ places; tests patched constants | code bug | no single resolver, and a module-level constant cannot honour a monkeypatched env var | `backend/app/core/paths.py` with **call-time** `get_data_root()` (`SAMAY_DATA_ROOT`, default `<repo>/data`) and `reference_dir/synthetic_dir/results_dir/uploads_dir/models_dir/ensure_dirs`; default tree `data/{reference,synthetic,results,uploads}`; tests redirect with `monkeypatch.setenv("SAMAY_DATA_ROOT", …)` only | `backend/app/core/paths.py`, `backend/app/services/science_services.py`, tests, scripts |

## Task 3 — services / API / experiments on the contracts

| # | Failure | Class | Root cause | Change | Files |
|---|---------|-------|------------|--------|-------|
| 7 | services & api tests fail at collection (`QualityReport`, `EditsConfig`, `from app.schemas import …`) | test bug + code bug | B5 services were written against a guessed API; schemas live in `app.schemas.science` | service layer imports the real engines/schemas (`load_audio`, `extract_enf_array`, `process_reference`, `run_match_search`, `detect_edits_array`, `decide_verdict`); tests updated to the contract names, intents preserved (84 passed) | `backend/app/services/science_services.py`, `backend/app/api/*`, `tests/services`, `tests/api` |
| 8 | tests patched `decide` / `run_examination`, but the job still reported success | code bug | `_make_failure_final` went through the patchable `decide_verdict`; the job never re-saved `final` | failure `FinalResult` built directly; `JobManager` re-saves the returned `final` (idempotent) | `backend/app/services/science_services.py`, `backend/app/services/jobs.py` |
| 9 | job "completed" state never matched EDIT_INDICATORS / TECHNICAL_FAILURE | code bug | `_COMPLETED` held a subset of the verdict vocabulary | full contract vocabulary | `backend/app/api/science_routes.py`, `backend/app/services/jobs.py` |
| 10 | `tests/experiments`: `KeyError: 'config_hash'` | code bug | study rows omitted `config_hash` and `data_kind` | both written into every row | `backend/app/experiments/edit_study.py` |

## Task 4 — extraction chain (dsp / physics / synthetic)

| # | Failure | Class | Root cause | Change | Files |
|---|---------|-------|------------|--------|-------|
| 11 | `test_tracking` ×3 | code bug | Viterbi DP used `-1` as a "gap" sentinel — indistinguishable from index `-1` (last important column); `<=` broke ties against the candidate; the gap→candidate toll ignored the accumulated gap cost | real gap column index, documented cost model, gap→candidate toll = `prev_gap_cost + gap_cost`; extraction `valid_frac` 0.49 → **0.982** | `backend/app/dsp/tracking.py` |
| 12 | `test_fusion` ×1 | code bug | weights were not normalised per frame, so the fused value was a weighted *sum* that could exceed the inputs | per-frame normalisation (`w_norm`, `mean_weight ∈ [0,1]`); fused RMS now within 15 mHz of truth | `backend/app/dsp/fusion.py` |
| 13 | `test_refuses_non_reverting` | code bug | `phi` computed as `1.0` in float never left `(0,1)` | `_PHI_UNIT_ROOT_EPS = 1e-6` rejection | `backend/app/physics/ou_model.py` |
| 14 | `synthetic/test_audio` phase continuity, "mean instantaneous frequency 0.0 Hz" | code bug | a noiseless harmonic was rendered at zero amplitude (amplitude tied to `noise_rms`) | `amp_scale` when `noise_rms == 0`; phase measured over whole periods | `backend/app/synthetic/audio.py`, `tests/synthetic/test_audio.py` |
| 15 | `synthetic/test_edits` 0.0508 < 0.05 | test bug | quadrature over a partial period | whole-period quadrature in the assertion | `tests/synthetic/test_edits.py` |
| 16 | `dsp/test_filtering` zero-phase tone peak (12924 ≤ 2) | test bug | the peak position of a flat-envelope tone is arbitrary; the test asserted a specific bin | xcorr-peak-at-lag-0 design (the only statement zero phase supports) | `tests/dsp/test_filtering.py` |
| 17 | `test_reference_processor` gap (21.001 < 21.0) | test bug | half-open boundary asserted strictly | gap `[21.0, 31.0)` expressed as a half-open interval | `tests/dsp/test_reference_processor.py` |
| 18 | clean synthetic audio reported 6.00 % "clipped" | test bug | fixture drove samples into full scale | fixture peak-normalised to 0.9 (clipping detection itself untouched) | `tests/dsp/test_extraction.py`, `tests/dsp/test_reference_processor.py` |
| 19 | `detection/test_time_scale` 0.004975 > 0.005 | test bug | boundary of the estimator's settle window | window expressed as 0.25/50.25 s (whole settled span) | `tests/detection/test_time_scale.py` |
| 20 | `ml_synthetic_demo`: no quality model could train | wrong spec | every clip in `SNR_BY_CLIP` was below 3 dB, so no clip was ever `usable` | values spread across usable/weak/unusable | `experiments/ml_synthetic_demo.py` |

## Task 5 — the null test was miscalibrated (highest priority)

| # | Failure | Class | Root cause | Change | Files |
|---|---------|-------|------------|--------|-------|
| 21 | `test_p_value_uniformity_under_true_null`: P(p≤0.05)=0.163; `test_false_accept_rate_across_seeds`: FAR 0.17 | **code bug** | phase randomisation of the *whole* clip destroys the coherent low-frequency shape of a short, strongly autocorrelated OU segment (a finite segment is trend-dominated). Surrogates therefore correlate systematically worse with the reference than the observed trace, so observed maxima sit in the null's tail. Measured (150 trials): observed max q95 0.916 vs surrogate 0.849; `S_obs` above the null 95th percentile in 26.7 % of trials. | randomise the phases of the **least-squares residual** and add the trend back (the trend is the clip's own structure, not a relation to the reference). Spectrum/ac1/first-difference statistics of the residual are preserved exactly | `backend/app/matching/null_models.py` |
| 22 | `test_block_shuffle_permutes_and_keeps_mask` (24/200 masks differ) | code bug | block shuffle permuted the validity mask with the blocks | mask kept **in place**, invalid samples zeroed | `backend/app/matching/null_models.py` |
| 23 | `test_anti_correlated_copy_gives_minus_one` (98 vs 30) | test bug | an anti-correlated copy is the **minimum** of ρ at the true lag; the test used `argmax` | `argmin` (intent: recover the true lag of a −1 correlation) | `tests/matching/test_correlation.py` |
| 24 | `test_true_lag_recovered_and_significant` (coverage 1.0 < 1.0) | test bug | the fixture's gaps are in the **audio** trace; reference coverage measures the reference's validity over the matched span, so 1.0 is correct | assert coverage == 1.0 and point at the reference-gap test | `tests/matching/test_search.py` |
| 25 | same test: p = 1/1000 expected, 0.04 observed | test bug | with a **calibrated** null, SNR = 1 (noise == OU stationary σ) is genuinely borderline: ρ=0.712 vs null 95th percentile 0.702 | fixture noise 0.005 → 0.002 (SNR 2.5): ρ=0.930, p = p_min, MATCH_SIGNIFICANT | `tests/matching/test_search.py` |
| 26 | uniform-p check: KS D=0.125, p=0.0002 | test bug | the empirical p-value is discrete (a multiple of 1/(M+1)=0.005); a continuous KS test rejects on the grid alone even when every coverage level is correct | χ² on 20 bins whose edges sit **on** the p-grid (ties cannot bias the counts); the P(p≤0.05) band is unchanged | `tests/matching/test_significance.py` |
| 27 | `test_phase_randomized_preserves_autocorrelation_and_spectrum` | test bug | asserted the *whole-trace* spectrum, which is exactly what the calibration fix must not preserve | asserts the **residual** spectrum (up to scale, rel < 1e-9) + the trend's sign/magnitude + lag-5 autocorrelation < 0.1 | `tests/matching/test_null_models.py` |

**Calibration evidence (300 independent negative trials, M = 199, phase-randomized null,
exact uniformity-test scenario: L=60 samples, R=200, α grid):**

| level | observed | Wilson 95 % |
|-------|----------|-------------|
| P(p ≤ 0.01) | 4/300 = **0.013** | [0.005, 0.034] |
| P(p ≤ 0.05) | 20/300 = **0.067** | [0.044, 0.101] |
| P(p ≤ 0.10) | 32/300 = **0.107** | [0.077, 0.147] |

Mean p = 0.457 (ideal 0.5). Every level is consistent with its nominal value; the
residual KS rejection (p = 0.0002) is discreteness of the p-grid, which the χ² test on
grid-aligned bins handles (p > 0.001). Search false-accept rate is now inside the
0.0–0.15 band (was 0.17).

## Task 6 — detection thresholds (the only contract change)

| # | Failure | Class | Root cause | Change | Files |
|---|---------|-------|------------|--------|-------|
| 28 | `test_cusum`: 15 alarms on 20 000 iid samples, expected < 10 | wrong spec + **PROVISIONAL default change** | the expectation was wrong, but the practical consequence was real: `h=6` at `k=0.5` has ARL0 ≈ 1 252 samples = one false alarm every ~21 min of 1 s data | `EditConfig.cusum_h` 6.0 → **8.0** (PROVISIONAL), mirrored in `01_CONTRACTS.md`; tests assert the ARL0 requirement and the detection delay instead of an arbitrary count | `backend/app/physics/config.py`, `01_CONTRACTS.md`, `tests/detection/test_cusum.py` |

**CUSUM table** (k = 0.5, 4000 runs, 30 000-sample cap, vectorised simulation):

| h | ARL0 (samples) | censored runs | mean delay for +1.5σ (samples) | p95 delay | missed |
|---|----------------|---------------|-------------------------------|-----------|--------|
| 6.0 | 1 252 | 0 | 5.4 | 11 | 0 |
| 7.0 | 3 420 | 0 | 6.9 | 13 | 0 |
| **8.0** | **9 093** | 181 | **8.2** | 14 | 0 |
| 9.0 | 17 793 | 1 262 | 9.3 | 15 | 0 |
| 10.0 | 24 242 | 2 596 | 10.3 | 16 | 0 |
| 12.0 | 29 139 | 3 774 | 12.3 | 19 | 0 |

`h = 8.0` is the smallest threshold that clears the ARL0 ≥ 7 200 budget (≈ 1 false alarm
per 2 h of 1 s data) while keeping the +1.5σ delay inside 10–15 samples. Real first
differences are autocorrelated, so the field stays **provisional / not validated**
(`detector_validated=False`).

## Task 7 — end-to-end and edit detectors

| # | Failure | Class | Root cause | Change | Files |
|---|---------|-------|------------|--------|-------|
| 29 | every e2e test: `TECHNICAL_FAILURE`, path "resolves outside the data root" | test bug (harness) | the harness built its dataset in a pytest tmp dir outside `get_data_root()`, and the path guard (correctly) refused it | the session fixture redirects `SAMAY_DATA_ROOT` to the tmp root and restores it afterwards; dataset at `<root>/synthetic`, reference at `<root>/synthetic/reference_trace.csv` | `tests/e2e/conftest.py` |
| 30 | e2e harness couldn't call the pipeline at all | code bug (harness) | the "guess the signature" adapter filled `run_examination(req, store, analysis_id)` by name and had no alias for `req`; artifact accessors did not exist on `InMemoryResultStore` | the fixture builds `ExamineRequest` and calls `run_examination(request, store, analysis_id)`; artifacts are loaded from the store by their canonical names (`quality/extraction/reference/match/edits/final`) | `tests/e2e/conftest.py`, `scripts/run_demo.py`, `scripts/preflight.py` |
| 31 | every scenario returned `EDIT_INDICATORS` | **code bug** | the CUSUM assumed iid increments, but standardised first differences of a smooth ENF trace have **lag-1 autocorrelation 0.966** (long-run variance ≈ 50× the sample variance), so ordinary wander drives the statistic to 34 at h = 8 → a false `EDIT_EVENTS_FLAGGED` on clean audio | increments divided by the long-run σ inflation factor (`long_run_sigma`, estimated from block-mean spread, clipped to [1, 20]) before the CUSUM; the threshold now means what its ARL0 table says | `backend/app/detection/cusum.py`, `backend/app/detection/event_detection.py` |
| 32 | `D_no_enf`: `enf_detected` was `True` on ENF-free audio | code bug | ENF presence only required one harmonic above the weak SNR gate; speech-like noise peaks near the nominal centres satisfied it | ENF presence also requires the harmonics to **agree** on the fundamental (`disagreement_mask ≤ 0.2`); D reports 100 % disagreement | `backend/app/dsp/quality.py` |
| 33 | `E_weak_enf` came back `CONSISTENT` (safety invariant: never CONSISTENT for E) | **wrong spec (fixture)** | −32 dB ENF-to-noise is not weak for a narrowband tracker: at fs = 8000 with a ~1 Hz band the processing gain is ≈ 36 dB per 1 s frame plus ≈ 15 dB of averaging, so the measured narrowband SNR was 23.2/19.4/15.5 dB — 15 dB above the 8 dB usability gate, and the recovered trace matched with ρ = 0.985 | scenario generated at −48/−52/−56 dB, which measures 7.5/5.9/5.1 dB (below `snr_usable_db = 8`) → `quality_class = weak` → INCONCLUSIVE. Recorded here because a fixture that cannot exercise its own intent is a spec bug, not a pipeline bug | `backend/app/synthetic/build_dataset.py` |
| 34 | truncated WAV was analysed as a shorter clip (`EDIT_INDICATORS`, no `DECODE_FAILURE`) | code bug | libsndfile derives the frame count from the bytes it can read, so a cut-off container decodes silently to a shorter recording | RIFF/WAVE declared-size check in the loader → `AudioDecodeError`; services map it to `DECODE_FAILURE` | `backend/app/dsp/audio_loader.py`, `backend/app/services/science_services.py` |
| 35 | `C_wrong_claim`: interval off by 351.5 s | test bug | `claim_from_truth` returns `claimed_interval_utc` when present, and for C that is the deliberately wrong claim, so recovery accuracy was compared against the fabricated claim | new `_true_interval()` helper (true start + duration); the claim itself is never used as truth | `tests/e2e/test_scenarios.py` |
| 36 | `test_different_seed_changes_nulls_not_rank1`: `(999,) == (199,)` | test bug | the test overrode `n_null` (199 vs the contract default 999), so it compared null-score arrays of different lengths instead of the seed's effect | only `random_seed` overridden | `tests/e2e/test_determinism.py` |
| 37 | agent-style sequence diverged from `run_examination` | test bug + code bug | the test used `MatchConfig(n_null=199, random_seed=42)` while the pipeline used the defaults (p 1/200 vs 1/1000, different `config_hash`); and the "which trace was matched" note was appended by the orchestrator, so `decide()` alone could never reproduce it | test uses default configs and passes the same `config_hashes`; the note now lives in `MatchResult.limitations` (folded into the final result by `decide_verdict`) | `tests/e2e/test_agent_wrapper_equivalence.py`, `backend/app/services/science_services.py` |
| 38 | `B2_edited_splice`: event at 116.5 s vs join at 120.0 s | wrong spec / documented limitation (xfail) | the spliced block (a different grid time) makes the estimator lose lock, so every frame whose window touches the block is invalid; the trace is NaN from 117 s and the first-difference jump sits at the last valid frame before the dropout | the splice **is** flagged (`EDIT_INDICATORS`); the timing assertion becomes an xfail carrying the observed outcome (B9 permits xfail for scenario rows) | `tests/e2e/test_scenarios.py` |
| 39 | scripts printed the wrong data root and never built the dataset | code bug | `SAMAY_DATA_ROOT` was defaulted to the repo root, and `--out` was missing | scripts use `get_data_root()`/`synthetic_dir()`/`results_dir()` and pass `--out` | `scripts/run_demo.py`, `scripts/preflight.py`, `scripts/run_backend.py` |
| 40a | 4 e2e tests xfailed with "no raw reference session in the quick dataset" | test bug (harness) | `build_dataset` writes ONE raw session in place (`<synthetic>/reference/{manifest.json,blocks.jsonl,samples.bin}`); the resolver only looked for a session *subdirectory* | accept the in-place session dir; the raw-reference arm of every safety invariant now really runs (21 passed, 3 xfailed instead of 16/8) | `tests/e2e/conftest.py` |
| 41 | `test_negative_control_sweep` was vacuous: every clip came back INCONCLUSIVE in 0.1 s | code bug (fixture) | the fallback generator renders at 2000 Hz, but the fixture wrote those samples as an 8000 Hz WAV — every hum frequency was multiplied by 4, so no clip carried ENF at the 100/150/200 Hz nominal centres and the quality gate (LOW_SNR, 4–6 dB) rejected all of them before any search | clip written at `scenario.audio.sample_rate_hz` and 240 s long; all 20 negative clips are now analysed (~1 s each) and **0/20** are confident at α=0.01 (budget 2/20) | `tests/e2e/conftest.py` |
| 40 | preflight: `examine -> poll -> artifacts` FAIL, "routes not discovered" | code bug | this FastAPI keeps an included router as one nested `_IncludedRouter` entry, so walking `app.routes` finds only `/api/health`; the POST payload also omitted the required `reference_source` | discovery reads the flattened `app.openapi()["paths"]`, the payload carries `reference_source`, and the artifact check uses `/api/analysis/{id}/final` | `scripts/preflight.py` |

---

## Changed thresholds / tolerances / PROVISIONAL defaults (summary)

| What | Before | After | Justification |
|------|--------|-------|---------------|
| `EditConfig.cusum_h` (PROVISIONAL, contract) | 6.0 | **8.0** | ARL0 1 252 → 9 093 samples; +1.5σ delay 5.4 → 8.2 samples (table above) |
| `tests/matching/test_search.py` fixture noise | 0.005 | 0.002 | with a calibrated null, SNR 1 gives ρ = 0.712 vs null q95 0.702 → p = 0.04; the test wants a clear match |
| `tests/matching` uniform-p check | KS vs U(0,1) | χ² on p-grid bins | empirical p is discrete (1/200 grid); KS rejects on discreteness alone |
| `E_weak_enf` synthetic level | −32/−36/−40 dB | −48/−52/−56 dB | measured narrowband SNR 23.2/19.4/15.5 → 7.5/5.9/5.1 dB (gate is 8 dB) |
| `tests/dsp/test_extraction.py` fixture peak | 1.0 | 0.9 | 6.00 % of samples counted as clipped (full scale) |
| `experiments/ml_synthetic_demo.py` `SNR_BY_CLIP` | all < 3 dB | spans usable/weak/unusable | no clip was ever `usable`, so no quality model could train |

No other contract value, threshold or tolerance changed. Contract files
(`dsp/types.py`, `physics/config.py`, `schemas/science.py`, `schemas/convert.py`) are
otherwise untouched.

---

## Repo hygiene (E0)

Every move/delete in this section is byte-for-byte content-preserving (the only
changes are the four renames required by the hygiene brief). No API, schema,
threshold, algorithm or test expectation was touched.

| Old path | New path / action |
|---|---|
| `Samay/` (nested clone, own `.git`) | removed **after** every wanted file was moved; nested `git log --oneline` saved first |
| `Samay/.git/` | deleted (history preserved as text in `HISTORY.txt`) |
| `Samay/extract_enf.py` | `tools/legacy_prototypes/engineer01/extract_enf.py` (moved) |
| `Samay/detect_tampering.py` | `tools/legacy_prototypes/engineer01/detect_tampering.py` (moved) |
| `Samay/2harmonics.py` | `tools/legacy_prototypes/engineer01/2harmonics.py` (moved) |
| `Samay/main.py` | `tools/legacy_prototypes/engineer01/plot_spectrogram_main.py` (moved + renamed) |
| `Samay/rec_into_tem.py` | `tools/legacy_prototypes/engineer01/rec_into_tem.py` (moved) |
| `Samay/examiner.py` | `tools/legacy_prototypes/engineer01/prototype_examiner.py` (moved + renamed) |
| `Samay/intake_evidence.py` | `tools/legacy_prototypes/engineer01/prototype_intake_evidence.py` (moved + renamed) |
| `Samay/database.py` | `tools/legacy_prototypes/engineer01/prototype_database.py` (moved + renamed) |
| `Samay/01_ENGINEER_01_IOT_AGENTIC_AI.md` | `tools/legacy_prototypes/engineer01/ENGINEER_01_IOT_AGENTIC_AI.md` (moved) |
| `Samay/.git` log | `tools/legacy_prototypes/engineer01/HISTORY.txt` (created) |
| `Samay/record.wav` | `tests/fixtures/real/record.wav` (moved; 0.7 MB < 20 MB) |
| `Samay/tampered.wav` | `tests/fixtures/real/tampered.wav` (moved; 0.7 MB < 20 MB) |
| `Samay/data/evidence/EV-20261111-111238/` | `tests/fixtures/legacy_e01/evidence/EV-20261111-111238/` (moved) |
| `Samay/data/evidence/EV-20261111-123127/` | `tests/fixtures/legacy_e01/evidence/EV-20261111-123127/` (moved) |
| `Samay/data/reports/AN-20261111-123540/` | `tests/fixtures/legacy_e01/reports/AN-20261111-123540/` (moved) |
| `Samay/samay.db` | `tests/fixtures/legacy_e01/samay_prototype.db` (moved) |
| `datasets/` | deleted — it held six `.gitkeep` placeholders and no tracked content |
| `tools/legacy_prototypes/README.md` | created (reference-only warning + known problems) |
| `tests/fixtures/real/PROVENANCE.md` | created (placeholders for what is not documented) |
| `tests/fixtures/legacy_e01/README.md` | created (legacy format warning) |
| `pyproject.toml` | created (`pip install -e .` packages `backend/app` as `app`) |
| `data/{reference,synthetic,results,uploads,evidence,reports,models}/.gitkeep` | ensured present |
| `.gitignore` | rewritten for `data/**` + `*.db` / `*.joblib` |
| `backend/requirements.txt` | added `sqlalchemy>=2.0`, `pyserial>=3.5`, `alembic>=1.13` (nothing removed) |
| `backend/app/main.py` docstring | stale "batch B5" label replaced by a neutral description (no code change) |

Greps for `datasets/` were performed across code, docs, scripts, tests, README,
`.gitignore` and the frontend; the only remaining user-facing mentions were in
`docs/RUN_ME.md`, which now documents the `data/` layout. The four contract files
(`dsp/types.py`, `physics/config.py`, `schemas/science.py`, `schemas/convert.py`)
were not edited.
