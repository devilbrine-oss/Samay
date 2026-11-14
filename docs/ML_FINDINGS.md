# ML audit findings (E6-D)

Scope: `backend/app/ml/*`, `backend/app/experiments/ml_synthetic_demo.py`, `tests/ml/*`.
Advisory only: no model here sets `quality_class`, changes a verdict, or infers authenticity.

| # | Concern | Finding | Severity | Change |
|---|---------|---------|----------|--------|
| 1 | Label leakage | **PRESENT** | high | Labels now come from generation truth via `TRUTH_LABEL_RULE` |
| 2 | Grouped splits | not present | — | Verified: `group_split(..., group_key="session_id", holdout_devices=...)`, `assert_no_leakage` |
| 3 | Imputation/scaling inside the pipeline | not present | — | Verified: imputer + scaler are pipeline steps fitted on training folds only |
| 4 | Baseline comparison on the same test groups | not present | — | Verified: `deterministic_quality_baseline` scored on the held-out groups, `metrics["baseline_comparison"]` |
| 5 | Small-class guard and denominators | not present | — | Verified: `MIN_GROUPS_PER_CLASS`, `proportion()` (Wilson CI) everywhere, `small_sample_metrics` |
| 6 | Feature definitions / inference parity | partially present | medium | `features_from_quality_result` + `NOT_AVAILABLE_AT_INFERENCE` added (E6-Q) |
| 7 | Registry safety | not present | — | Verified: `load_model` refuses a SHA-256 mismatch, `list_models` flags `hash_ok: False` |
| 8 | Reproducibility | not present | — | Verified: seeds and numpy/sklearn versions recorded in the card |
| 9 | Model card honesty | partially present | medium | Card now renders a **Truth-label rule** section; synthetic-only banner unchanged |
| 10 | Edit model | not present (check) | — | Labels come from the edit truth manifests, not detector output; `MIN_GROUPS_PER_CLASS` refusal kept; card marked `experimental=True`; not wired anywhere |

## 1. Label leakage (fixed)

The demo previously labelled each recording with
`_objective_quality_label(snr_db, features)` — a threshold over `snr_db`,
`valid_window_fraction` and `duration_s`, i.e. over the *same measured values the
model consumes*. A model trained on such labels only re-learns the threshold, so any
"ML beats the deterministic gate" claim was circular.

Replacement: `TRUTH_LABEL_RULE` and `truth_quality_label(...)` in
`backend/app/experiments/ml_synthetic_demo.py`, taking generator truth only
(per-harmonic ENF-to-noise dB, ENF present/absent, generated duration, clipped
fraction). The rule is printed in the demo report and stored in every quality model
card (`model_card.py` renders it).

Evidence: `tests/ml/test_truth_label_rule.py` — the labeller's signature contains no
measured feature, extra measured arguments raise `TypeError`, the old
`_objective_quality_label` no longer exists, labels stay inside
`usable|weak|unusable`, and per-harmonic truth uses the best harmonic.

## What cannot be concluded

Synthetic-only results say nothing about real-world accuracy: the corpus has no real
interferers, no real clock error, one grid and one synthetic device family. Numbers
are pipeline demonstrations; the card says so and the UI repeats it.

## Environment note

`tests/ml/test_quality_model.py` and parts of `test_registry.py` cannot run on this
host: scikit-learn's imputer imports pandas, whose extension DLLs are blocked here
(`FileNotFoundError: WinError 206 ... pandas.libs`). Both pass in isolation where
pandas is unused; the failures are the host's, not the code's.
