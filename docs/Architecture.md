# SAMAY Architecture and Complete Pipeline

**Document purpose:** Explain the SAMAY system from a code and operations perspective.

**Scope:** Backend, frontend, scientific pipeline, database, evidence store, reference acquisition, reports, synthetic demos, and deployment.

**Scientific status:** SAMAY is an experimental ENF audio-forensics platform. It is not forensic-certified and must not be described as a detector of authenticity or fabrication.

---

## 1. Executive Summary

SAMAY (समय) is an offline system that compares the mains-frequency wander embedded in an audio recording with timestamped ENF data captured from a power grid reference.

ENF stands for Electrical Network Frequency. In a synchronously interconnected grid, the nominal frequency may be 50 Hz, but real operation produces a slow, location-dependent wander around that nominal value. The system extracts that wander from harmonics in audio, compares it with a reference trace, and separately checks the audio trace for suspicious discontinuities.

The system does not produce only an authenticity label. It produces structured evidence in a closed vocabulary:

| Final status | Interpretation |
|---|---|
| `CONSISTENT_WITH_CLAIMED_INTERVAL` | The measured match supports the supplied claimed interval |
| `INCONSISTENT_WITH_CLAIMED_INTERVAL` | A significant match conflicts with the claimed interval |
| `EDIT_INDICATORS` | Internal discontinuity indicators require expert review |
| `INCONCLUSIVE` | The available evidence is insufficient or ambiguous |
| `TECHNICAL_FAILURE` | Processing could not complete |

These statuses do not mean that the audio is authentic or fake. Correlation is not proof of recording authenticity, and edit indicators are not proof that a person deliberately edited the recording.

---

## 2. System Objectives

SAMAY separates four related questions:

1. **Quality:** Is a usable ENF signal present in the audio?
2. **Timestamp:** Does the audio ENF trace align with a grid reference at or near the claimed time?
3. **Internal consistency:** Does the audio contain discontinuities suggestive of cuts or time-scale changes?
4. **Evidence integrity:** Is the examined recording the same file that was ingested and hashed?

These questions are intentionally independent in the implementation.

For example:

- Weak or unusable quality can lead to `INCONCLUSIVE` even if edit-looking events are present.
- A timestamp match is not automatically equivalent to an edit result.
- Edit detection can run even when no claimed interval was supplied.
- Evidence provenance and scientific verdict provenance are separate records.

---

## 3. Repository Map

```text
samay/
├── backend/
│   └── app/
│       ├── acquisition/       Serial/TCP and reference ingestion
│       ├── agent/             Agent replacement seam
│       ├── api/               FastAPI routes, middleware, dependencies
│       ├── core/              Paths, IDs, logging, analysis states
│       ├── database/          SQLAlchemy models and repositories
│       ├── detection/         CUSUM, phase, jump, and time-scale detection
│       ├── dsp/               Audio loading and ENF DSP
│       ├── evidence/          Consent, intake, validation, integrity
│       ├── experiments/       Identifiability and synthetic studies
│       ├── matching/          Correlation, nulls, significance, uncertainty
│       ├── ml/                Advisory synthetic quality/edit models
│       ├── physics/           Grid and configuration defaults
│       ├── reports/           English and Nepali reports
│       ├── schemas/           Pydantic contracts
│       ├── services/          Jobs, examiner, state machine, verdict
│       └── synthetic/         Synthetic grid/audio scenario generator
├── frontend/
│   ├── app/                   Next.js routes/pages
│   ├── components/            Dashboard UI and visualizations
│   ├── lib/                   API client, schemas, hooks, formatting
│   └── tests/                 Frontend unit/component tests
├── firmware/
│   ├── esp32/                 Reserved ESP32 firmware scope
│   └── esp32_s3_cam/          Operational MicroPython firmware
├── scripts/                   Launchers, seeding, backup, training
├── tests/                     Python pytest suite
├── docs/                      Operations and architecture documentation
└── data/                      Runtime artifacts, evidence, models, logs
```

---

## 4. Runtime Architecture

```mermaid
flowchart LR
    U[User or operator] --> F[Next.js dashboard]
    F -->|HTTP/JSON| A[FastAPI application]
    A --> J[Job or examiner service]
    J --> S[Scientific pipeline]
    S --> D[DSP harmonics]
    D --> Q[Quality classifier]
    Q -->|usable| R[Reference processor]
    R --> M[Matching engine]
    M --> E[Edit detector]
    Q --> V[Verdict engine]
    M --> V
    E --> V
    V --> K[JSON artifacts]
    V --> P[Deterministic report]
    K --> DB[SQLite metadata/audit]
    P --> F
    X[ESP32 reference logger] -->|serial/TCP frames| C[Acquisition controller]
    C --> R
```

The normal exhibition deployment runs:

- FastAPI on loopback port `8000`
- Next.js on loopback port `3000`
- SQLite under the configured data root
- JSON artifacts under `data/results`
- A single optional process-local thread pool for scientific jobs

The full launcher is [scripts/start_all.py](../scripts/start_all.py).

---

## 5. Backend Entry Point

The backend application is created in [backend/app/main.py](../backend/app/main.py).

At startup, the application:

1. Creates the runtime directories.
2. Initializes or opens the database.
3. Creates database tables if needed.
4. Recovers orphaned reference acquisition sessions.
5. Installs CORS and body-size middleware.
6. Installs typed API exception handlers.
7. Registers route modules.
8. Exposes `/api/health`.

The lifespan shutdown path resets or stops:

- Scientific examiner workers
- Standalone job workers
- Acquisition threads and controller state
- Database service singletons

Database initialization failures do not stop the API process. The health endpoint should still answer, and artifact-only operation can fall back to `FileResultStore`.

---

## 6. API Surface

### Scientific standalone API

The standalone routes live in [backend/app/api/science_routes.py](../backend/app/api/science_routes.py).

Important operations:

| Operation | Endpoint |
|---|---|
| Submit examination | `POST /api/science/examine` |
| Read job status | `GET /api/science/jobs/{analysis_id}` |
| List synthetic scenarios | `GET /api/science/demo-scenarios` |
| Upload standalone audio | `POST /api/science/upload-audio` |
| Read quality | `GET /api/analysis/{analysis_id}/quality` |
| Read extraction | `GET /api/analysis/{analysis_id}/extraction` |
| Read reference | `GET /api/analysis/{analysis_id}/reference` |
| Read match | `GET /api/analysis/{analysis_id}/match` |
| Read edits | `GET /api/analysis/{analysis_id}/edits` |
| Read final verdict | `GET /api/analysis/{analysis_id}/final` |

### Integrated analysis API

The integrated evidence-based routes live in [backend/app/api/analysis_routes.py](../backend/app/api/analysis_routes.py).

```text
POST /api/analysis/start
GET  /api/analysis
GET  /api/analysis/{analysis_id}
```

`/api/analysis/start` requires an evidence ID and uses the stateful `ScienceExaminer` instead of the standalone `JobManager`.

### Evidence API

Evidence routes live in [backend/app/api/evidence_routes.py](../backend/app/api/evidence_routes.py).

```text
POST /api/evidence/upload
GET  /api/evidence
GET  /api/evidence/{evidence_id}
POST /api/evidence/{evidence_id}/verify
GET  /api/evidence/{evidence_id}/audio
```

### Reference API

Reference and acquisition routes live in [backend/app/api/reference_routes.py](../backend/app/api/reference_routes.py).

They expose status, the latest session, session discovery, trace upload, simulator control, serial control, and TCP control.

### API error convention

Errors use a nested envelope:

```json
{
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable explanation",
    "details": null
  }
}
```

This separates transport failures from domain failures and gives the frontend a stable `code` field.

---

## 7. Configuration and Paths

All runtime paths come from [backend/app/core/paths.py](../backend/app/core/paths.py).

The default layout is:

```text
<repository>/data/
├── evidence/
├── models/
├── reference/
├── results/
├── synthetic/
├── uploads/
└── logs/
```

`SAMAY_DATA_ROOT` replaces the whole data root. This setting is resolved at call time rather than import time. This makes tests and redirected deployments possible without cached module state.

Important environment variables:

| Variable | Purpose |
|---|---|
| `SAMAY_DATA_ROOT` | Runtime data root |
| `SAMAY_DB_URL` | SQLAlchemy SQLite/database URL |
| `SAMAY_API_TOKEN` | Optional token for mutating APIs |
| `SAMAY_DISABLE_DB` | Run artifact-only without SQLite |
| `NEXT_PUBLIC_API_BASE` | Frontend backend URL |
| `NEXT_PUBLIC_BACKEND_MODE` | `standalone` or `integrated` |
| `NEXT_PUBLIC_USE_MOCKS` | Enable frontend mock data |

Every file path used by the science service is checked against the data root. Relative `..` components are rejected, and symlink-resolved paths must remain beneath the root.

---

## 8. Pydantic Contracts and Configuration

The public schemas live in [backend/app/schemas](../backend/app/schemas).

The contract groups are:

- Science result models
- Platform models
- FastAPI request/response models
- Conversion helpers

The algorithm settings live in [backend/app/physics/config.py](../backend/app/physics/config.py).

There are separate configuration models for:

- Extraction
- Quality
- Reference processing
- Matching
- Edit detection
- Verdict rules

Configurations reject unknown fields and validate assigned values. The public configuration is converted to canonical JSON and hashed. The final result includes an aggregate configuration hash.

Several defaults are explicitly marked **PROVISIONAL**:

- Quality thresholds
- CUSUM thresholds
- Edit jump thresholds
- Match correlation thresholds
- Reference clock thresholds

Provisional defaults are engineering starting points, not real-data validation claims.

---

## 9. Standalone Analysis Pipeline

`run_examination()` in [backend/app/services/science_services.py](../backend/app/services/science_services.py) is the main standalone orchestrator.

```mermaid
flowchart TD
    A[ExamineRequest] --> B[Validate config and paths]
    B --> C[Load audio once]
    C --> D[Extract all configured harmonics]
    D --> E[Compute quality]
    E --> F{Quality usable?}
    F -->|No| G[Skip reference and edit search]
    F -->|Yes| H[Process reference]
    H --> I[Prepare traces]
    I --> J[Masked NCC match search]
    J --> K[Null-model significance test]
    K --> L[Internal edit detection]
    G --> M[Deterministic verdict]
    L --> M
    M --> N[Save JSON artifacts]
    N --> O[Attach optional ML advisory]
    O --> P[Return final result]
```

The orchestrator does not run audio decoding twice. It keeps the loaded audio and one set of extracted harmonic products throughout the run.

---

## 10. Audio Loading and Preprocessing

The audio loader is in [backend/app/dsp/audio_loader.py](../backend/app/dsp/audio_loader.py).

It uses `soundfile` to:

- Decode WAV and FLAC
- Read sample rate and channel count
- Convert audio into a single NumPy float array
- Record duration and provenance
- Attach evidence ID and source SHA-256 when available

The output is an `AudioData` dataclass with:

- Samples
- Sample rate
- Duration
- Channel count
- Start time
- Data kind
- Evidence identity
- Source hash

The preprocessor removes DC and prepares each harmonic for lower-rate narrow-band work.

The DSP implementation uses harmonic-specific decimation rather than processing one full-rate signal for every harmonic. This reduces the processing cost and isolates the analysis bandwidth.

---

## 11. Harmonic Extraction

Harmonic extraction is implemented in [backend/app/dsp/harmonics.py](../backend/app/dsp/harmonics.py) and orchestrated by [backend/app/dsp/extraction.py](../backend/app/dsp/extraction.py).

The default harmonics are:

- Harmonic 2: approximately 100 Hz
- Harmonic 3: approximately 150 Hz
- Harmonic 4: approximately 200 Hz

For harmonic `k`, the extraction stages are:

```text
Raw mono samples
  -> Remove DC
  -> Resample to approximately 2.4 times k*50 Hz
  -> Narrow-band filter around k*50 Hz
  -> Zero-padded STFT
  -> Three candidate peaks per frame
  -> Viterbi or peak tracking
  -> Fundamental-equivalent Hz trace
```

Frequencies are internally converted to fundamental-equivalent Hz. A trace for the 100 Hz harmonic is normalized by 2, a 150 Hz trace by 3, and a 200 Hz trace by 4.

This permits harmonics to contribute to a shared fundamental-frequency estimate.

### STFT configuration

Default configuration:

- Window: 8 seconds
- Hop: 0.5 seconds
- Hann window
- 8× zero padding
- Approximately ±1 Hz search around each harmonic

The window size is a demonstration-friendly default and affects the frequency resolution and minimum useful clip duration.

### Tracking

[backend/app/dsp/tracking.py](../backend/app/dsp/tracking.py) implements a constrained Viterbi tracker.

The cost model combines:

- Spectral peak emission cost
- Frequency jump penalty
- A gap state
- Gap re-acquisition cost

A candidate transition is penalized when the change is much larger than the configured legitimate wander rate.

The gap state:

- Handles weak frames
- Avoids forcing a physically implausible jump
- Allows the tracker to reacquire a valid signal
- Produces `NaN`/invalid values for frames that remain in the gap state

The final tracked values include both fundamental-equivalent frequency and a rolling uncertainty heuristic.

---

## 12. Harmonic Fusion

Fusion is implemented in [backend/app/dsp/fusion.py](../backend/app/dsp/fusion.py).

Three methods are available:

| Method | Weight |
|---|---|
| `inverse_variance` | 1 / sigma² |
| `quality_weighted` | 10^(SNR/10) |
| `unweighted` | Equal for valid traces |

The default is inverse variance.

### Disagreement rule

For each frame:

1. Collect the fundamental-equivalent values of valid harmonics.
2. Find the highest and lowest values.
3. If the spread exceeds the configured harmonic disagreement threshold, mark the frame as disagreement.
4. Mark that frame invalid in the fused trace.
5. Never silently average contradictory harmonic estimates.

The default disagreement threshold is 20 mHz.

### Fusion fallback

The fused trace is used for matching if enough frames remain valid. Otherwise, the pipeline selects the harmonic with the best median SNR.

This fallback is why extraction exposes both:

- A fused trace
- Individual harmonic traces
- Fusion weights
- A disagreement mask

---

## 13. Quality Classification

[backend/app/dsp/quality.py](../backend/app/dsp/quality.py) computes quality independently for every extracted harmonic and then classifies the entire recording.

Per-harmonic metrics include:

- Median SNR
- Tenth-percentile SNR
- Median spectral peak sharpness
- Valid fraction
- Tracking continuity
- Frequency standard deviation

### Usable harmonic rule

A harmonic is usable when:

- Median SNR is at least 8 dB
- Valid fraction is at least 70%
- Tracking continuity is at least 70%

These are provisional defaults.

### Overall quality class

`usable` requires:

- At least one usable harmonic
- Fused or primary valid fraction at least 70%
- Duration at least 25 seconds
- Clipping ratio no greater than 1%

`weak` means that at least one harmonic passes the weaker SNR and validity thresholds.

`unusable` means that no meaningful ENF evidence is available.

### Constant-peak rejection

A near-constant frequency peak can be generated by a tone, oscillator, or synthetic noise. The quality engine rejects harmonic evidence if:

- The measured frequency has too little wander
- Harmonics disagree on the fundamental location
- A fixed track remains stable for a suspiciously long interval

This does not prove that a real ENF signal exists; it only reduces obvious false positives.

### Quality gate

If quality is not `usable`, the pipeline:

1. Saves the quality and extraction artifacts.
2. Skips reference processing.
3. Skips matching.
4. Skips edit detection.
5. Produces an inconclusive final result or a quality-related reason code.

The quality gate prevents weak audio from creating seemingly significant correlation values.

---

## 14. Reference Processing

Reference processing supports raw sessions and prerecorded CSV traces.

### Raw reference session format

A raw session directory contains:

```text
manifest.json
blocks.jsonl
samples.bin
```

The loader is in [backend/app/dsp/reference_loader.py](../backend/app/dsp/reference_loader.py).

The manifest carries metadata such as:

- Session ID
- Device ID
- Data kind
- Nominal sample rate
- Start time
- Calibration ID
- Clock synchronization source
- Clock uncertainty

The block file describes:

- Sequence number
- Sample index
- Block length
- Flags
- Monotonic tick timestamps
- Host timestamps when available

The sample file contains little-endian raw 12-bit ADC counts.

### Reference conditioning

[backend/app/dsp/reference_processor.py](../backend/app/dsp/reference_processor.py) applies:

- A conditioning bandpass around 50 Hz
- Clip and flatline detection
- Cycle or zero-crossing estimation
- Bin aggregation
- Uniform output resampling
- Gap detection
- Estimator disagreement checks
- Host or device time mapping

The default output step is 1 second.

Gaps are preserved as invalid intervals. Reference values are never invented through bridge interpolation.

### Reference health

Reference health reports:

- Whether the trace passed health checks
- Clip ratio
- Flatline or low-amplitude blocks
- Peak-to-peak range
- Estimator disagreement
- Gap intervals
- Coverage
- Warnings

Raw reference sessions require reference health to pass for normal forensic use. CSV traces and synthetic traces may carry a more limited health model.

---

## 15. Binary Reference Protocol

The ESP32 protocol is implemented in [backend/app/acquisition/protocol.py](../backend/app/acquisition/protocol.py).

Every frame has this structure:

```text
"SM" magic
Protocol version
Frame type
Payload length
Payload
CRC-16/CCITT-FALSE
```

The frame types are:

| Type | Purpose |
|---|---|
| 1 | Reference ADC block |
| 2 | Device heartbeat |
| 3 | Optional I2S audio block |
| 4 | Device hello |

The firmware is in [firmware/esp32_s3_cam/main.py](../firmware/esp32_s3_cam/main.py).

Reference blocks contain 200 samples by default, giving 100 ms blocks at 2 kHz.

CRC validation uses:

- Polynomial `0x1021`
- Initial value `0xFFFF`
- No reflection
- No final XOR
- Known check value `crc16("123456789") = 0x29B1`

The parser resynchronizes after invalid magic, bad length, CRC errors, or unknown data.

Device monotonic counters are unwrapped in firmware because MicroPython ticks wrap. The logger accumulates `ticks_diff()` deltas into a 64-bit timestamp.

### Electrical safety

The ESP32 ADC must never connect directly to mains wiring.

The intended interface is an approved, certified, isolated extra-low-voltage conditioning circuit that:

- Provides galvanic isolation
- Biased clamps the signal into the 0–3.3 V ADC range
- Keeps the ADC from seeing direct mains voltage
- Uses approved passive or active components

This is an electrical safety contract, not merely a software warning.

---

## 16. Acquisition Sessions

Acquisition is managed by [backend/app/acquisition](../backend/app/acquisition).

The session system tracks:

- Device hello frames
- Open and closed sessions
- Blocks and sample counts
- Heartbeats
- Overrun flags
- Reset flags
- Start and end times
- Host/device clock mapping
- Session status

Receivers support:

- Serial input
- TCP input
- A deterministic simulator
- Fault injection for testing

The simulator can introduce:

- Dropped blocks
- Duplicate blocks
- Corrupt blocks
- Swapped blocks
- Overrun blocks
- Reset events
- Garbage bytes

This is used to test parser recovery and acquisition robustness.

---

## 17. Trace Preparation and Matching

Matching is orchestrated in [backend/app/matching/search.py](../backend/app/matching/search.py).

Before correlation:

1. Detrend both traces.
2. Interpolate only onto the matching step.
3. Standardize values if enabled.
4. Mask invalid samples.
5. Compute a fixed search range.

Matching is not allowed to choose a search range after seeing the correlation scores.

The default search step is 1 second.

### Search range

The lag range is derived from:

- The reference origin
- The complete reference coverage, or
- Explicit configured start/end values

Out-of-range claims are marked as coverage-limited rather than as a false match.

### Masked normalized cross-correlation

The correlation engine computes correlation only for lag positions with sufficient overlap.

The default gates require:

- At least 25 seconds of overlap
- At least 60% valid samples in the overlap

The engine records:

- Every lag tested
- Correlation curve
- Best correlation
- Secondary correlation
- Overlap count
- Candidate intervals
- Candidate p-values

---

## 18. Null Models and Statistical Significance

ENF matching cannot simply compare a correlation coefficient against an arbitrary visual threshold.

The matching engine generates a null distribution using one of:

| Model | Mechanism |
|---|---|
| Phase-randomized residual | Preserves spectrum while destroying alignment |
| Segment null | Shuffles reference segments outside the guard region |
| Block shuffle | Shuffles fixed blocks |

The default automatic behavior prefers:

- Segment null when there is enough reference outside the search region
- Phase-randomized residual otherwise

The implementation is in [backend/app/matching/null_models.py](../backend/app/matching/null_models.py).

The number of null replicates defaults to 999.

The empirical p-value:

- Uses maximum null correlation over the searched range
- Requires at least 199 replicates for a reported p-value
- Is conditional on the chosen null model
- Does not become a probability that the recording is authentic

The match engine reports a p-value unavailable reason whenever the null condition is not met.

---

## 19. Candidate Ranking and Timestamp Uncertainty

Distinct correlation peaks are found using a lag exclusion window.

The default exclusion distance is 30 seconds. Peaks closer than this are treated as one correlated feature, not separate candidates.

The engine returns up to five ranked candidates.

Timestamp uncertainty is a budget containing components such as:

- Reference coverage
- Reference clock uncertainty
- Extraction uncertainty
- Matching/grid ambiguity

Uncertainty status is:

- `uncalibrated` by default
- `calibrated` only if calibration evidence is explicitly supplied

An uncertainty estimate is not a courtroom-grade confidence interval until the statistical model has been independently validated.

---

## 20. Edit-Indicator Detection

Edit detection is in [backend/app/detection/event_detection.py](../backend/app/detection/event_detection.py).

It receives the same extraction trace used for matching and runs separate detectors:

### Frequency jumps

The first differences of frequency are robustly standardized. Large standardized differences become jump candidates.

The default jump threshold is five robust standard deviations.

### CUSUM

The two-sided CUSUM detects sustained changes in first differences.

The default provisional settings are:

- Reference allowance `k = 0.5`
- Decision threshold `h = 8.0`

CUSUM is corrected for long-run variance because ENF differences are not independent samples.

### Phase residual

When a narrow-band phase product is available, phase residual spikes can identify abrupt phase discontinuities.

The default phase threshold is six robust standard deviations.

### Time-scale analysis

A local or whole-trace time-scale estimate detects speed changes.

The default provisional threshold is 0.5% change from unity.

### Gap handling

Runs of at least three invalid samples are recorded as gaps.

A gap edge is not double-counted as an edit event.

### Candidate merging

Candidate intervals from different detectors are merged when they occur within five seconds.

The merge score is the largest normalized detector score.

Events below the configured minimum event score are removed.

### Edit classification

Detector combinations receive provisional hints:

- `speed_change` for time-scale-only behavior
- `cut_or_splice` for combined frequency jumps and CUSUM
- `unknown` for other combinations

These hints are labels for review, not final classifications.

### Limits

The detector cannot prove editing.

It can miss:

- Aligned cuts
- Phase-preserving cuts
- Crossfades
- Integer-period cuts
- Edits with minimal grid-frequency impact

Natural grid disturbances and estimator failures can produce false candidates.

The repository marks the detector as unvalidated until a real false-alarm and missed-event study is performed.

---

## 21. Hybrid and Advisory Detection

[backend/app/services/hybrid_detection.py](../backend/app/services/hybrid_detection.py) and [backend/app/detection](../backend/app/detection) include additional experimental pillars:

- Prosodic features
- High-frequency residual features
- Spectro-temporal SSL-style streams
- Fusion utilities

These modules are optional or experimental and must not be mistaken for independently validated evidence.

They do not change the primary deterministic edit verdict unless explicitly wired and validated.

---

## 22. Verdict Engine

The verdict engine is [backend/app/services/verdict.py](../backend/app/services/verdict.py).

It is pure and deterministic:

- No I/O
- No randomness
- No network calls
- No LLM
- No direct model decisions

It evaluates quality, matching, edit indicators, reference health, claim presence, and technical failure inputs.

### Verdict precedence

The engine follows a strict ordered rule chain. The first terminal condition stops further promotion.

Technical failures take priority.

An absent claim produces `INCONCLUSIVE` and `CLAIM_NOT_PROVIDED`, even if edit analysis has detected a candidate.

For claim comparisons:

1. The best candidate interval is compared with the claimed interval.
2. The offset is the difference between the claimed start and candidate start.
3. The offset tolerance includes both the configured claim tolerance and uncertainty multiplier.
4. Insufficient reference coverage marks the match untestable.
5. Weak quality or short recordings remain inconclusive.

### Reason codes

The final result carries a deduplicated list of reason codes in encounter order.

Examples include:

- `CLAIM_NOT_PROVIDED`
- `SEARCH_NOT_RUN`
- `REFERENCE_COVERAGE_INSUFFICIENT`
- `NULL_UNAVAILABLE`
- `EDIT_DETECTOR_UNVALIDATED`
- `NO_USABLE_ENF`
- `TECHNICAL_FAILURE`

Reason codes are machine-readable and must be preserved without becoming unsupported scientific conclusions.

---

## 23. Evidence Intake

Evidence intake is implemented in [backend/app/evidence/intake.py](../backend/app/evidence/intake.py).

The process is:

```text
Consent required
  -> Sanitize and validate filename/extension
  -> Write to evidence staging directory
  -> Stream file in bounded chunks
  -> SHA-256 hash during streaming
  -> Decode and probe audio metadata
  -> Make the original read-only
  -> Copy original byte-for-byte to working copy
  -> Write sidecar metadata
  -> Write manifest.json
  -> Verify stored original against intake hash
  -> Register in SQLite
```

### Failure policy

If any stage fails:

- Partial folders are removed
- Partial original and working copies are deleted
- The database is not left with a seeming successful evidence record
- A typed evidence error is returned

### Manifest

The manifest includes:

- Evidence ID
- Original filename
- Original and working paths
- SHA-256
- Size
- Codec
- Sample rate
- Channel count
- Duration
- Intake time
- Consent
- Recording start
- Clock uncertainty
- Source/device metadata
- Data kind
- Known transformations

Evidence records may be `measured` or `synthetic`.

Only synthetic demo seeding is allowed to mark evidence as synthetic automatically.

---

## 24. Evidence and Database Integrity

SQLite is the metadata and audit layer. JSON artifacts remain recoverable if the database index is lost.

The database models are in [backend/app/database/models.py](../backend/app/database/models.py).

Main tables:

| Table | Purpose |
|---|---|
| `evidence_files` | Evidence manifests |
| `reference_sessions` | Reference session metadata |
| `reference_blocks` | Sequence/time metadata for blocks |
| `analysis_runs` | One analysis run |
| `state_transitions` | 13-state transitions |
| `candidate_matches` | Ranked candidates |
| `edit_events` | Edit candidates |
| `artifacts` | Index of JSON artifact files |
| `audit_events` | Append-only audit trail |
| `devices` | Known acquisition devices |
| `schema_meta` | Schema version |

### SQLite guarantees

The engine enables:

- Foreign keys
- WAL journaling
- Five-second busy timeout
- Thread-independent SQLAlchemy sessions
- Static pool for in-memory test databases

UTC datetimes are converted to aware UTC values after reading.

Naive datetimes are rejected instead of guessed.

### Append-only audit

`audit_events` cannot be updated or deleted:

- SQLAlchemy model listeners raise on update/delete
- SQLite triggers reject update/delete

Audit details are stored as JSON and carry a SHA-256 details hash when used by repositories.

---

## 25. Integrated 13-State Machine

[backend/app/core/states.py](../backend/app/core/states.py) defines the legal graph.

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> HASHED
    HASHED --> INSPECTED
    INSPECTED --> QUALITY_CHECK
    INSPECTED --> REJECTED_FILE
    REJECTED_FILE --> REPORT_READY
    QUALITY_CHECK --> EXTRACTED
    QUALITY_CHECK --> INSUFFICIENT_SIGNAL
    INSUFFICIENT_SIGNAL --> REPORT_READY
    EXTRACTED --> REFERENCE_SEARCH
    REFERENCE_SEARCH --> MATCH_EVALUATION
    MATCH_EVALUATION --> EDIT_REVIEW
    MATCH_EVALUATION --> REPORT_READY
    EDIT_REVIEW --> REPORT_READY
    REPORT_READY --> CLOSED
    REPORT_READY --> [*]

    state "Any non-terminal state" as Any
    Any --> TECHNICAL_FAILURE
    TECHNICAL_FAILURE --> REPORT_READY
```

A transition:

- Can record the tool that performed the stage
- Can record elapsed milliseconds
- Can record success/failure
- Can record an explanation
- Does not allow arbitrary graph jumps

The machine is rebuildable from database transitions when a process restarts.

### Restart recovery

On startup or examiner recovery:

- Open runs are marked as technical failures unless they reached `REPORT_READY`
- Runs already in `REPORT_READY` are closed
- The final artifact is rewritten with an interrupted-by-restart explanation
- Job status is updated to failed

This makes interrupted work explicit rather than silently leaving it pending forever.

---

## 26. Examiner Architecture

The default examiner is [backend/app/services/examiner.py](../backend/app/services/examiner.py).

The API depends on an `ExaminerRunner` protocol rather than a concrete implementation.

The protocol only requires:

```python
start(req) -> JobStatus
get_run(analysis_id) -> AnalysisRun
```

This is the replacement seam for an agent or external orchestrator.

The deterministic default examiner:

1. Creates an analysis ID
2. Creates or restores an analysis run
3. Retrieves the evidence record
4. Verifies the evidence hash
5. Resolves the reference source
6. Builds an `ExamineRequest`
7. Runs the shared deterministic scientific pipeline
8. Advances legal state-machine transitions
9. Builds the report
10. Persists the final job state

The scientific pipeline remains deterministic whether run by:

- The standalone job manager
- The integrated examiner
- An alternative examiner implementation

---

## 27. Standalone Job Manager

The standalone job manager is [backend/app/services/jobs.py](../backend/app/services/jobs.py).

It creates:

- A random `AN-xxxxxxxx` analysis ID
- A request artifact
- A pending job
- A thread-pool worker

Job states include:

- `pending`
- `running`
- `completed`
- `inconclusive`
- `failed`

The worker:

1. Updates stage and progress
2. Runs `run_examination`
3. Saves intermediate artifacts
4. Attaches ML advisory if available
5. Saves the final artifact
6. Updates job status

Worker exceptions are converted into `TECHNICAL_FAILURE` instead of crashing the pool or leaking a traceback to a client.

---

## 28. Artifact Store

[backend/app/services/result_store.py](../backend/app/services/result_store.py) defines a protocol and two implementations:

- `FileResultStore`
- `InMemoryResultStore`

The file layout is:

```text
data/results/analyses/<analysis_id>/
├── request.json
├── quality.json
├── extraction.json
├── reference.json
├── match.json
├── edits.json
├── final.json
└── job.json
```

Atomic writes:

1. Create a temp file in the target directory.
2. Write Pydantic JSON.
3. Flush and `fsync`.
4. Rename over the destination.

Analysis IDs and artifact names are strictly validated.

The store is thread-safe and supports both standalone and integrated operation.

---

## 29. Database/Artifact Boundary

The architecture intentionally separates:

**Filesystem artifacts**

- Source of truth for scientific results
- Deterministic JSON
- Regenerable reports
- Available even if SQLite is unavailable

**SQLite index**

- Queryable analysis list
- State history
- Audit trail
- Candidate/edit/review records
- Integrity metadata

The database can be lost and rebuilt while artifacts remain. The inverse is less safe because scientific artifacts cannot be rebuilt from an index alone.

---

## 30. Frontend Architecture

The frontend uses Next.js App Router and React client components.

The main routes are:

| Route | Purpose |
|---|---|
| `/` | System overview and recent cases |
| `/examine` | Upload/claim/reference/run workflow |
| `/extraction` | Harmonics and quality visualizations |
| `/matching` | Correlation, candidates, uncertainty |
| `/edits` | CUSUM and edit event timeline |
| `/reports` | English/Nepali report |
| `/evidence` | Evidence inventory |
| `/live` | Reference acquisition status |
| `/experimental` | Experimental capabilities and diagnostics |

[frontend/components/AppShell.tsx](../frontend/components/AppShell.tsx) owns the shared investigation shell:

- Navigation
- Mobile drawer
- Language toggle
- Case selection
- Case strip
- Glossary

---

## 31. Frontend State Model

[frontend/lib/useAnalysis.ts](../frontend/lib/useAnalysis.ts) is the central cross-page analysis hook.

It reads the active case from:

1. The `a` URL query parameter
2. Recent IDs stored in local storage

It loads in parallel:

- Final result
- Quality
- Extraction
- Match
- Edits
- Job status

Running analyses are polled every 1.5 seconds.

When a case is selected:

- It is moved to the front of recent-case storage
- The URL query parameter is updated
- A browser event tells every mounted hook to synchronize

The maximum number of remembered cases is ten.

---

## 32. Frontend API Client

[frontend/lib/api.ts](../frontend/lib/api.ts) is the typed API client.

Every response is:

- Parsed as JSON
- Validated with Zod
- Converted to a typed TypeScript result
- Rejected if the schema mismatch is unexpected

The client distinguishes:

- Network errors
- HTTP errors
- Typed API errors
- Schema mismatch errors
- "Result not ready" responses

Its mock layer can serve synthetic placeholder data without a backend.

In integrated mode, it sends evidence IDs instead of direct file paths.

In standalone mode, it sends direct audio and reference paths.

---

## 33. Frontend UI Stages

The examination workflow in [frontend/app/examine/page.tsx](../frontend/app/examine/page.tsx) is organized around explicit operator decisions:

1. Consent and recording selection
2. Recording metadata
3. Claimed interval
4. Reference selection
5. Submission
6. Progress and state timeline
7. Final result

The user must explicitly confirm consent before integrated evidence upload.

Synthetic scenarios are clearly marked and cannot be presented as measured evidence.

The UI includes:

- Data-kind badges
- Waveform player
- Spectrogram view
- Quality summary
- Candidate table
- Correlation plot
- CUSUM plot
- Event table
- Report view

---

## 34. Report Architecture

Reports are implemented in [backend/app/reports/builder.py](../backend/app/reports/builder.py).

Supported languages:

- English
- Nepali

The report builder:

- Uses fixed templates
- Prints every limitation
- Uses `—` for missing values
- Sanitizes `None`, `NaN`, `null`, and `nan`
- Adds uncertainty to timestamps
- Shows UTC and Kathmandu time
- Adds a synthetic or placeholder watermark
- Preserves IDs and hashes across languages

The report document includes:

- Status
- Timestamp assessment
- Quality class
- Usable harmonics
- Correlation
- Empirical p-value
- Claimed interval
- Candidate interval
- Edit event count
- Limitations
- Evidence manifest
- Artifact SHA-256 hashes

The template version is `1.0`.

---

## 35. Advisory Machine Learning

The ML layer is isolated in [backend/app/ml](../backend/app/ml).

The quality model predicts an advisory estimate from extracted features.

The edit model is experimental and offline-oriented.

ML behavior is constrained by these rules:

- ML never changes `quality_class`
- ML never changes reason codes
- ML never changes match results
- ML never changes edit events
- ML never changes final status
- ML failures never block an analysis

Synthetic-only models are provided to demonstrate pipeline attachment and UI behavior.

They must not be represented as real-world forensic classifiers.

---

## 36. Synthetic Demo Architecture

The synthetic generator creates:

- Base grid frequency trajectories
- Synthetic audio
- Original scenarios
- Wrong-claim scenarios
- Edited/cut scenarios
- Splice scenarios
- Speed-change scenarios
- Weak-ENF scenarios
- Interference scenarios
- Short recordings

Data kinds are tracked end-to-end:

- `measured`
- `live`
- `synthetic`
- `placeholder`

Synthetic demos carry:

- Mandatory data-kind provenance
- A report watermark
- A dashboard amber banner
- Synthetic demo evidence records

The demo seeder is [scripts/seed_demo.py](../scripts/seed_demo.py). It is idempotent and avoids duplicating existing scenario evidence.

---

## 37. Security Architecture

### Request protection

The API body-size middleware rejects declared request bodies above 256 MB.

Standalone uploads have an additional 200 MB file cap.

### Authentication

If `SAMAY_API_TOKEN` is set:

- Mutating routes require `X-Samay-Token`
- The token is compared in constant time
- It is never logged or returned

Reads remain accessible for local exhibition use.

### Filesystem safety

The backend rejects:

- Traversal paths containing `..`
- Paths outside `SAMAY_DATA_ROOT`
- Symlinks that resolve outside the root
- Unsafe analysis or evidence IDs
- Unsafe artifact names

Reference upload limits apply to:

- Manifests
- Block logs
- Sample binaries
- CSV traces

### Upload safety

Audio names are sanitized or replaced with generated names.

Client-provided filenames are not used as filesystem paths.

Evidence requires consent and returns a specific `CONSENT_REQUIRED` error when absent.

### CORS

The backend permits frontend access from:

- `http://localhost:3000`
- `http://127.0.0.1:3000`

The standard exhibition deployment is designed for loopback services only.

---

## 38. Testing Architecture

The pytest suite is organized alongside the backend architecture.

Major test areas:

| Area | Covered behavior |
|---|---|
| DSP | Loader, filtering, harmonics, tracking, fusion, quality |
| Matching | Correlation, null models, significance, uncertainty |
| Detection | CUSUM, jumps, phase, time-scale, event merging |
| Database | Models, migrations in tests, repositories |
| Evidence | Consent, hashing, immutability, verification |
| Services | Examiner, jobs, state machine, verdict |
| API | Science, evidence, analysis, references, reports |
| Security | Uploads, audit integrity, path containment |
| Synthetic | Grid/audio/edited scenario generation |
| Platform E2E | Full pipeline, restart recovery, fault injection |
| E2E | Determinism, safety invariants, scenario outcomes |
| ML | Feature extraction, data rules, models, registry |
| Frontend | Components, schemas, formatting, state hooks |

Key tests pin:

- Closed verdict vocabulary
- Deterministic artifacts
- No synthetic values as measured reference values
- Append-only audit behavior
- Illegal state transitions
- Null-model conservatism
- CUSUM calibration
- Path traversal rejection
- Evidence SHA-256 verification
- No ML verdict mutation
- English/Nepali report consistency

Frontend tests use Vitest and Testing Library.

---

## 39. Operational Workflows

### Start the full system

```powershell
python scripts/start_all.py
```

This:

- Creates directories
- Seeds synthetic demos if absent
- Starts Uvicorn
- Starts Next.js
- Waits for both services
- Prints the dashboard and API URLs
- Stops child processes on termination

### Backend only

```powershell
python scripts/run_backend.py --seed-demo --reload
```

### Preflight

```powershell
python scripts/preflight.py
```

Preflight checks imports, synthetic data, determinism, API lifecycle, SQLite WAL, disk space, and loopback-only operation.

### Synthetic demo

```powershell
python scripts/seed_demo.py --quick
```

### Backup

```powershell
python scripts/backup_data.py
python scripts/backup_data.py --verify <backup.zip>
```

The backup process uses SQLite backup APIs and verifies archive hashes.

---

## 40. Complete End-to-End Execution

### Integrated example

```mermaid
sequenceDiagram
    participant O as Operator
    participant F as Next.js
    participant A as FastAPI
    participant E as Evidence Service
    participant X as Science Examiner
    participant P as Scientific Pipeline
    participant R as Report Service

    O->>F: Upload WAV/FLAC and record consent
    F->>A: POST /api/evidence/upload
    A->>E: Stream and hash file
    E-->>A: EvidenceManifest
    A-->>F: Evidence ID
    O->>F: Enter claim and select reference
    F->>A: POST /api/analysis/start
    A->>X: start(AnalysisStartRequest)
    X->>E: Verify evidence
    X->>P: Run extraction/matching/edit pipeline
    P-->>X: Quality, trace, match, edit, final
    X->>R: Generate report
    R-->>X: Report document
    X-->>A: Job status
    A-->>F: 202 Accepted
    F-->>O: Poll and display artifacts
```

### Internally

1. The evidence copy is hashed.
2. The examiner verifies that hash against the original.
3. The audio is loaded once.
4. Quality extraction runs.
5. If usable, the reference trace is processed.
6. The audio and reference traces are matched.
7. Null surrogates generate significance evidence.
8. The edit detector runs independently.
9. The verdict engine combines the outputs.
10. JSON artifacts are written atomically.
11. The ML advisory can attach only additional fields.
12. The report service builds a deterministic report.
13. The state machine closes or fails the run.
14. The frontend polls and presents the evidence stages.

---

## 41. Known Limitations and Research Boundaries

### Scientific limits

- ENF does not identify a location uniquely.
- Synchronous grids can share ENF patterns.
- Correlation is not authenticity.
- P-values depend on the null model.
- Timestamp uncertainty is often uncalibrated.
- Edit thresholds are provisional.
- Natural grid events can resemble edits.
- Phase-aligned edits can be invisible.
- Weak and noisy recordings can remain inconclusive.
- Hardware and environmental clock quality affect confidence.

### ML limits

- Quality and edit models are trained on synthetic data.
- The demo model card is not real clinical or forensic validation.
- ML cannot override the deterministic verdict.
- Experimental edit models must remain advisory/offline.

### Platform limits

- SQLite is a local exhibition database, not a distributed ledger.
- Filesystem evidence storage depends on local permissions and backup discipline.
- FastAPI is process-local in the default job manager.
- Concurrent worker runs share only thread-safe store, DB, and configuration resources.
- Restart recovery may mark work interrupted even if partial artifacts exist.
- The prototype is not a replacement for an examiner or forensic laboratory.

---

## 42. Architectural Strengths

The codebase is intentionally designed around:

- Pure scientific engines
- Thin orchestration
- Pydantic contracts
- Closed verdict vocabulary
- Explicit provenance
- JSON artifacts as scientific source of truth
- SQLite for audit and query metadata
- State-machine legality
- Deterministic reports
- Evidence hashing
- Append-only audit events
- Local-only operation
- An examiner protocol for agent replacement
- Extensive domain-specific tests

The core engineering boundary is simple:

> Scientists and services implement evidence calculation; the agent, API, and UI must not silently convert that evidence into unsupported conclusions.
