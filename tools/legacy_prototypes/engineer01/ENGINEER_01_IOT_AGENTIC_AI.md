---
title: "SAMAY — Engineer 01 Work Plan | IoT, Acquisition & Agentic AI"
project: "SAMAY (समय)"
role: "Engineer 01 — IoT + Agentic AI Engineer"
source_blueprint: "SAMAY Technical Implementation Documentation v1.0 — 10 November 2026"
status: "Working document"
version: "1.0"
---

# SAMAY — Engineer 01 Work Plan
## IoT, Acquisition Infrastructure, Evidence Intake & Agentic AI Examiner

> **How to use this workbook:** Work through the tasks in order. Tick a box only after the implementation exists and its acceptance evidence has been checked in or linked. The checkboxes are standard Markdown tasks for Obsidian and Notion import.

**Project:** SAMAY (समय) — *The Invisible Clock Inside Every Recording*  
**Owner:** Engineer 01 — IoT + Agentic AI Engineer  
**Partner:** Divya — Physics, DSP, Matching, Statistics, ML and Web Dashboard  
**Deployment:** One ESP32, one INMP441 microphone, one laptop; offline-first.

---

# 0. Project documentation — shared brief

This project brief is deliberately repeated in Divya's workbook so either engineer can understand the complete project independently.

## 0.1 Project concept

SAMAY is an experimental Electrical Network Frequency (ENF) audio-forensics system. It examines whether a time-varying grid-related frequency component extracted from an audio recording is temporally consistent with an independently collected, timestamped reference-frequency trace.

There are two separate acquisition paths:

1. **Reference path:** A certified, enclosed, professionally approved isolated measurement interface provides a documented extra-low-voltage waveform. The ESP32 samples and transfers raw, time-indexed blocks to the laptop. Divya's scientific engine processes these blocks into a frequency-versus-time reference trace.
2. **Audio path:** The INMP441 captures acoustic audio using the ESP32's I2S interface. The original recording is transferred to the laptop and preserved. Divya's DSP engine attempts to recover grid-related harmonic traces from it.

The paths converge in the numerical matching engine. They must remain independently traceable: each has its own timestamps, sample rate, quality measurements, calibration metadata and gap information.

**Core comparison:** `audio-derived ENF trace ↔ timestamped reference ENF trace`

SAMAY is not a speaker-identification system, lie detector, universal AI-generated-audio detector or proof-of-authenticity machine. A match supports temporal consistency under defined assumptions; it does not prove authenticity, identify a speaker or establish where a recording was made.

## 0.2 Project objectives

- [ ] Collect a raw reference waveform with one ESP32 through an approved isolated low-voltage interface.
- [ ] Preserve sample indices, timestamps, sample-rate metadata and acquisition-health flags.
- [ ] Capture audio using one INMP441 microphone and preserve the original WAV.
- [ ] Transfer reference blocks and audio recordings reliably to the laptop.
- [ ] Preserve original evidence, calculate SHA-256 hashes and record provenance.
- [ ] Provide local storage/database records for devices, sessions, evidence, analyses and audit events.
- [ ] Implement a deterministic examiner state machine.
- [ ] Connect a local GPU-hosted LLM as a restricted workflow/explanation assistant.
- [ ] Keep core examination and deterministic report generation working when the LLM is unavailable.
- [ ] Support reproducible demonstration using prepared, validated samples.

## 0.3 Whole-project research questions

1. Can the reference acquisition chain produce a stable, timestamped frequency trace with quantified uncertainty?
2. Does the INMP441 capture a measurable grid-related acoustic component in realistic environments?
3. Which harmonic bands are repeatable for the tested microphone/device/source?
4. How does recording duration affect correct candidate ranking and false acceptance?
5. How do device, distance, room, compression and noise affect trace quality?
6. Can controlled cuts, splices or time-scale changes be flagged using continuity features?
7. Does quality ML improve rejection beyond deterministic thresholds?
8. Can a constrained agent execute the workflow without altering numerical results or bypassing quality gates?

## 0.4 Scope and exclusions

**In scope:** one ESP32 reference logger; one INMP441 I2S microphone; laptop-based acquisition, processing, storage and dashboard; WAV analysis and controlled MP3/AAC working copies; matching/statistics; controlled edit experiments; modest quality/edit ML; bilingual local reports.

**Out of scope:** speaker recognition; deciding whether a person lied or committed a crime; universal AI-audio detection; guaranteed ENF presence; guaranteed edit detection; nationwide Nepal frequency archive; unique Nepal/Kathmandu/building localization from ENF; court-ready forensic certification; additional IoT nodes, GPS, RTC, Raspberry Pi, cameras or microphones unless scope is formally changed.

## 0.5 Scientific and hardware facts

- Nominal grid frequency is 50 Hz. SAMAY needs the time-varying deviation around nominal, not just a stable-looking 50 Hz peak.
- The INMP441 datasheet specifies a flat response from 60 Hz to 15 kHz. 100 Hz is the preferred first harmonic candidate; 50 Hz is at the lower response boundary. A measurable acoustic 100 Hz component is not guaranteed.
- INMP441 is an acoustic microphone, not a general magnetic-field probe. The exhibition extension cable is not guaranteed to produce measurable acoustic hum.
- Candidate harmonic centres include 50, 100, 150 and 200 Hz. Divya evaluates and normalizes appropriate tracks.
- ESP32 ADC headline specifications do not guarantee ENF-grade measurement. Actual sample rate, clock stability, noise, interface behaviour and calibration must be tested.
- Reference and audio clocks are independent. Network/serial arrival time is not the original sample time.
- The blueprint describes Nepal's grid as synchronously interconnected with India. ENF alone cannot uniquely locate a recording in Nepal or Kathmandu.

## 0.6 Non-negotiable electrical safety

> **Mains is not a student breadboard signal.**

- [ ] Use only a commercially enclosed, appropriately rated isolated measurement product with documented low-voltage output, selected and installed/approved by a qualified electrician or supervisor.
- [ ] Record the exact product, rating, datasheet, output characteristics and approval.
- [ ] Keep the mains side enclosed, inaccessible and unmodified.
- [ ] Never connect ESP32 ADC, microphone, jumper wires or exposed sensors directly to mains.
- [ ] Never open, probe, modify or attach bare wires to an extension board or mains cable.
- [ ] If approved isolated hardware is unavailable, use a validated prerecorded reference dataset. Do not improvise a mains circuit.

This workbook covers only the approved low-voltage side and software. It is not a mains wiring guide.

## 0.7 What success looks like

SAMAY succeeds when the team collects real reference measurements, preserves real audio, extracts a usable trace when one exists, identifies a correct held-out interval under a validated procedure, quantifies false matches, reports uncertainty and limitations, and preserves the original evidence. An honest `INCONCLUSIVE` result is correct when there is no usable ENF. Never manufacture a match or silently substitute a prepared result for a failed live test.

## 0.8 Overall architecture

```text
PHYSICAL ACQUISITION
Approved enclosed isolated interface -> ESP32 ADC reference capture --+
INMP441 microphone -> ESP32 I2S audio capture -------------------------+ 
                                                                        |
                                      USB Serial / tested Wi-Fi transport
                                                                        |
LAPTOP / LOCAL APPLICATION                                              v
Acquisition receiver -> reference/audio ingestion -> local files + SQLite
                                      |                                 |
                                      +----> Divya's scientific engine  |
                                             physics / DSP / ML / match |
                                                                        v
                                           Examiner state machine + tools
                                                     |
                                           Local GPU-hosted LLM
                                           (explanation, not calculation)
                                                     |
                                            FastAPI local application
                                                     |
                                            Next.js dashboard
```

**Runtime distinction:** MicroPython runs on the ESP32. FastAPI, acquisition receiver, database and agent run on the laptop. The LLM uses the local GPU. The dashboard runs locally in the browser.

## 0.9 Source blueprint

This execution workbook is derived from *SAMAY — Technical Implementation Documentation*, Version 1.0, 10 November 2026, 55 pages. The source blueprint defines requirements and the proposed architecture; it does not assign two-person task ownership. The division in these workbooks is the team's implementation arrangement.

| Blueprint pages | Topic | Relevance to you |
|---|---|---|
| 3–4 | Project purpose, objectives, scope | Correct project claims |
| 7–8 | Architecture and requirements | Separate acquisition paths |
| 9–12 | Hardware, safety, ESP32 and timebase | Firmware and acquisition |
| 28–29 | Agent/examiner | State machine and tool contracts |
| 30–34 | Stack, APIs, data model, evidence | Backend and persistence |
| 36–37 | Day-one feasibility experiment | Go/no-go gate |
| 38–39 | Roadmap and repository layout | Implementation sequence |
| 42–43 | Exhibition samples | Demo reliability |
| 46–49 | Failure handling and operational checklists | Safe failure behaviour |
| 52–53 | Example manifests/configuration | Data contracts |

---

# 1. Role, responsibility and boundaries

## 1.1 Your mission

Build the physical acquisition system and the controlled laptop-side workflow that receives evidence, preserves its provenance and coordinates an examination.

You own:

1. ESP32 MicroPython firmware and physical acquisition integration.
2. ADC reference capture and INMP441 I2S audio capture.
3. Reference/audio transport to laptop.
4. Timestamp metadata, session management and device-health monitoring.
5. Acquisition receiver, ingestion and evidence persistence.
6. SHA-256 intake, original-file preservation, manifests and audit events.
7. Database infrastructure and acquisition/evidence/examiner API routes.
8. Examiner state machine, agent tool wrappers, local LLM and explanation layer.
9. Report orchestration and deterministic fallback.
10. Hardware/deployment reliability and exhibition readiness.

## 1.2 Explicitly not your ownership

- [ ] Do not independently implement Divya's reference frequency estimator.
- [ ] Do not duplicate the audio ENF extraction/DSP pipeline.
- [ ] Do not calculate matching correlation, empirical p-values or uncertainty inside the LLM.
- [ ] Do not independently develop/tune the two scientific ML classifiers.
- [ ] Do not build the Next.js dashboard.
- [ ] Do not allow the LLM to invent or change scientific conclusions.

You may write wrappers and integration tests around Divya's deterministic functions. The underlying numerical algorithms remain Divya's modules.

## 1.3 Shared responsibilities

- [ ] Agree on data formats and API contracts before expanding implementation.
- [ ] Provide reproducible raw acquisition fixtures and controlled recordings.
- [ ] Review database fields with Divya before migrations become difficult to change.
- [ ] Connect your agent tools to Divya's scientific services.
- [ ] Maintain the sample manifests, ground truth and consent records.
- [ ] Run end-to-end tests together.

---

# 2. Technology stack

## 2.1 ESP32 firmware

| Technology | Use | Important note |
|---|---|---|
| MicroPython | Firmware on ESP32 | Verify support on the exact board/build before committing |
| ESP32 ADC | Raw isolated reference waveform sampling | Low-voltage output only; characterize actual ADC performance |
| ESP32 I2S | INMP441 digital audio capture | Check exact I2S support, pins and breakout documentation |
| USB Serial | Initial data transfer/debug | Recommended first transport if reliable |
| Wi-Fi | Optional wireless transfer | Test for acquisition timing impact and dropped blocks |

Start with the simplest reliable transport. USB serial is a sensible first prototype route. Add Wi-Fi only if needed and after acquisition stability is measured.

## 2.2 Laptop acquisition/backend

| Technology | Use |
|---|---|
| Python | Receiver, backend and agent logic |
| FastAPI | Main local HTTP API |
| Pydantic | Input/output schema validation |
| PySerial | USB serial receiver, if USB is selected |
| Uvicorn | Run FastAPI locally |
| SQLite | Initial local database |
| SQLAlchemy | Database models and queries |
| Alembic | Database migrations |
| `hashlib` | SHA-256 |
| `pathlib` | Safe path handling |
| Pytest | Tests |

## 2.3 Agentic AI

| Component | Use |
|---|---|
| Local model runtime | Host the selected LLM on the GPU laptop |
| Local model client | Structured request/response to local model |
| Python tool wrappers | Call allow-listed deterministic functions |
| Python state machine | Enforce workflow transitions and quality gates |
| Pydantic | Validate tool arguments and model response |
| Deterministic report templates | Work without LLM |

The blueprint does not mandate an LLM, model size or runtime. Select one after checking actual GPU/VRAM, model licence, local inference speed, context capacity and structured-output/tool-call support. Core scientific processing must not depend on the GPU or LLM.

## 2.4 Important communication distinction

- ESP32-to-laptop acquisition transport: USB Serial or tested Wi-Fi.
- Laptop-to-browser live updates: FastAPI WebSocket or documented polling.
- REST API: uploads, sessions, analysis status, results and reports.

These are three distinct interfaces. Do not treat a browser WebSocket as the ESP32 acquisition protocol.

---

# 3. Repository ownership

Recommended project structure:

```text
samay/
├── firmware/esp32/
│   ├── reference_logger/
│   ├── audio_capture/
│   ├── common/
│   └── config/
├── backend/app/
│   ├── acquisition/       # Engineer 01
│   ├── evidence/           # Engineer 01
│   ├── agent/              # Engineer 01
│   ├── database/           # Engineer 01 infrastructure
│   ├── api/                # routes split by owner
│   ├── physics/             # Divya
│   ├── dsp/                 # Divya
│   ├── matching/            # Divya
│   ├── detection/            # Divya
│   ├── ml/                  # Divya
│   └── reports/             # shared output; scientific content from Divya
├── frontend/                # Divya
├── datasets/{reference,original,manipulated,synthetic}/
├── models/
├── reports/
├── tests/
└── docs/
```

Your owned paths:

```text
firmware/esp32/
backend/app/acquisition/
backend/app/evidence/
backend/app/agent/
backend/app/database/
backend/app/api/acquisition_routes.py
backend/app/api/evidence_routes.py
backend/app/api/examiner_routes.py
```

Coordinate changes to shared `main.py`, settings, Pydantic schemas and database migrations with Divya. Do not casually edit her DSP/ML/frontend modules.

---

# 4. Phase 0 — Feasibility experiment (first 1–2 days)

> **Do not build the full platform before the sensor experiment passes.** Your immediate goal is to deliver correctly described raw data. Divya independently checks whether the data contain usable frequency information.

## 4.1 Pre-flight and safety

- [ ] Confirm exact ESP32 board model/revision.
- [ ] Confirm exact INMP441 breakout model and pin labels.
- [ ] Obtain component datasheets and actual board pinout.
- [ ] Confirm the enclosed isolated measurement interface is selected/approved by qualified personnel.
- [ ] Record interface model, rating, datasheet, output characteristics and approval note.
- [ ] Confirm only the documented low-voltage output reaches the ESP32.
- [ ] Confirm the mains side is inaccessible and unmodified.
- [ ] Identify a tested, permitted powered acoustic source that produces measurable hum.
- [ ] Do not assume the exhibition extension cable itself is an acoustic ENF source.

## 4.2 Minimal reference acquisition

- [ ] Create a minimal MicroPython firmware project.
- [ ] Confirm the exact board/build supports the chosen ADC acquisition mode.
- [ ] Confirm the isolated interface's low-voltage output range is compatible with the exact board; obtain qualified review.
- [ ] Acquire a short raw waveform.
- [ ] Preserve raw samples, configuration, sample count and sample type.
- [ ] Check amplitude range, clipping, flatline and obvious acquisition gaps.
- [ ] Attach a session ID, block sequence and sample index.
- [ ] Add a block timestamp anchor and note its source/uncertainty.
- [ ] Send the block to the laptop over the selected transport.
- [ ] Confirm the receiver reconstructs the expected samples and ordering.

A visible nominal 50 Hz peak is not proof that the acquisition system can resolve small time-varying frequency deviations. Divya will investigate estimator quality and calibration.

## 4.3 Minimal audio acquisition

- [ ] Confirm the exact ESP32 board and MicroPython build support the intended I2S configuration.
- [ ] Configure the INMP441 through its documented low-voltage I2S interface.
- [ ] Check BCLK/SCK, WS/LRCLK, SD and L/R channel roles against the exact board/breakout documentation.
- [ ] Record the actual sample rate (the blueprint gives 48 kHz as an example starting point, not a guaranteed setting).
- [ ] Correctly document sample representation, bit depth, signedness, channel and WAV conversion.
- [ ] Capture an original recording near a tested acoustic hum source.
- [ ] Transfer it to the laptop.
- [ ] Confirm the WAV opens and its metadata agrees with the capture configuration.
- [ ] Record source, room, distance, microphone orientation and environmental notes.

## 4.4 Joint overlap experiment

- [ ] Start the reference acquisition.
- [ ] Record audio during a known overlapping UTC interval.
- [ ] Record laptop clock synchronization source and estimated uncertainty.
- [ ] Keep reference and audio timebases independently documented.
- [ ] Give both records and manifests to Divya.
- [ ] Ask Divya to inspect 50/100/150/200 Hz candidates, prioritizing 100 Hz.
- [ ] Ask Divya to compare the audio-derived trace with the reference trace.
- [ ] Repeat for at least three independent sessions.
- [ ] Record raw plots, quality information and a joint go/no-go decision.

## 4.5 Pass criteria

- [ ] Reference frequency estimates are repeatable and have no unexplained sample gaps or clipping.
- [ ] Audio contains a stable candidate harmonic in sufficient windows.
- [ ] Audio-derived fundamental-equivalent trace follows reference variations over a known overlap.
- [ ] Observed maximum match is distinguishable from empirical nonmatching trials under a predeclared procedure.
- [ ] The result repeats across independent sessions.

## 4.6 Pause/fail criteria

- [ ] Reference has only a nominal 50 Hz peak but cannot resolve small changes.
- [ ] Frequency estimates drift with Wi-Fi or temperature beyond a validated tolerance.
- [ ] Audio has no usable ENF component.
- [ ] Audio/reference traces do not align when the true overlap is known.
- [ ] Null comparisons regularly produce similar or stronger matches.

If a gate fails, pause expansion and document the failure. Revise the safe reference interface/timebase or test a different approved acoustic source/capture arrangement. If live outdoor audio has no usable ENF, keep that result inconclusive and use a validated prepared sample for the full demonstration.

---

# 5. Phase 1 — ESP32 reference logger

**Blueprint timing:** Week 1, subject to the feasibility gate and hardware access.

## 5.1 Suggested firmware layout

```text
firmware/esp32/reference_logger/
├── main.py
├── config.py
├── adc_capture.py
├── block_buffer.py
├── timestamp.py
├── transport.py
├── health.py
├── session.py
└── README.md
```

- [ ] Keep board-specific pin/configuration values in `config.py`.
- [ ] Separate acquisition from transport logic.
- [ ] Separate timestamp handling from network/serial arrival time.
- [ ] Keep health flags separate from Divya's scientific frequency estimator.
- [ ] Include device ID, firmware version and configuration ID in every session.

## 5.2 Acquisition requirements

- [ ] Use a hardware-timed or otherwise stable acquisition method supported by the exact board/build; avoid irregular software polling as the primary sample clock.
- [ ] Record configured nominal sampling rate.
- [ ] Record measured/calibrated effective sample rate when available; otherwise mark it unavailable.
- [ ] Record ADC configuration and acquisition mode.
- [ ] Preserve raw sample blocks before frequency estimation.
- [ ] Maintain monotonically increasing sample indices.
- [ ] Assign an increasing sequence number to every block.
- [ ] Add block-level timestamp anchors.
- [ ] Detect clipping and abnormal amplitude.
- [ ] Detect flatline and abnormal noise conditions.
- [ ] Detect missing/duplicate blocks.
- [ ] Detect unexpected reset/restart.
- [ ] Record firmware and calibration identifiers.
- [ ] If Wi-Fi is used, compare acquisition with wireless on/off and log the result.

## 5.3 Timebase metadata

Use UTC as the canonical stored timezone. The dashboard may display Asia/Kathmandu local time, but data storage and analysis must retain canonical UTC values.

Required fields:

- [ ] `utc_anchor`: wall-clock time associated with a known sample index.
- [ ] `sample_index`: monotonically increasing sample count.
- [ ] `monotonic_anchor`: monotonic timing anchor, where available.
- [ ] `fs_nominal_hz`: configured sample rate.
- [ ] `fs_estimated_hz`: measured/calibrated rate when available.
- [ ] `clock_uncertainty_ms`: estimated time-anchor uncertainty.
- [ ] `clock_sync_method`: synchronization source/method.
- [ ] `gap_flag`: missing/uncertain sample indicator.

Document the sample mapping:

`t_n = t_0 + n / f_s`

Packet arrival time is not sample time because transport latency varies.

## 5.4 Buffering and transport

- [ ] Choose a block size suitable for ESP32 memory and the selected transport.
- [ ] Include protocol version, block sequence, first sample index and sample count in each block header.
- [ ] Ensure the receiver can detect missing, duplicate and out-of-order blocks.
- [ ] Add acknowledgement/retry or explicit gap reporting appropriate to the selected transport.
- [ ] Do not silently overwrite/drop old data when buffers fill.
- [ ] Record transport failures and recovery events.
- [ ] Confirm memory use remains stable for the intended capture duration.
- [ ] Ensure the laptop writes blocks to disk as they arrive; do not treat ESP32 memory as long-term storage.

**Recommended team protocol:** use a small versioned frame header plus a binary sample payload. Define framing, byte order, sample encoding, maximum payload and error handling with Divya before either person hardcodes the format. This is an implementation recommendation, not a source-document-mandated protocol.

## 5.5 Acceptance tests

- [ ] Sample indices increment correctly.
- [ ] Block sequence increments correctly.
- [ ] Missing test blocks are detected.
- [ ] Duplicate/out-of-order blocks are detected.
- [ ] A reset creates an explicit event/session boundary.
- [ ] Raw samples can be reconstructed in correct order.
- [ ] Accepted sessions contain no unexplained clipping/flatline.
- [ ] Sampling configuration and timestamp anchors are persisted.
- [ ] Wireless-on/off comparison is recorded if Wi-Fi is used.
- [ ] A repeatable reference session can be exported with its manifest.

---

# 6. Phase 2 — INMP441 audio acquisition

## 6.1 Microphone integration

- [ ] Check the exact breakout supply requirements and vendor documentation.
- [ ] Use only the documented low-voltage interface.
- [ ] Confirm VDD, GND, BCLK/SCK, WS/LRCLK, SD and L/R roles.
- [ ] Select GPIO pins only after checking the exact ESP32 pinout and restrictions.
- [ ] Store pin mapping and I2S configuration rather than scattering pin numbers through code.
- [ ] Confirm output format and channel order.
- [ ] Correctly align/sign-handle the microphone's digital samples.
- [ ] Record actual audio sample rate and sample format.
- [ ] Detect recording interruption, overflow and missing buffers.

## 6.2 Original recording preservation

- [ ] Preserve the original stream or original WAV as received.
- [ ] Do not overwrite the original when converting/resampling/normalizing.
- [ ] Create a working copy for conversion and analysis.
- [ ] Record sample rate, channel count, encoding/codec and duration.
- [ ] Record start/end time only to the precision supported by capture timing.
- [ ] Record microphone placement, room, acoustic source and source distance.
- [ ] Record consent status for volunteer/judge recordings.

## 6.3 Audio capture acceptance

- [ ] Known-duration test duration agrees with sample count and actual rate within an explained tolerance.
- [ ] WAV header agrees with the captured stream.
- [ ] No unexpected channel swap or corruption.
- [ ] Divya's audio loader can open the WAV without repair.
- [ ] Transfer completeness is verified by size/hash after intake.
- [ ] Repeated capture tests and setup metadata are saved.

---

# 7. Phase 3 — Laptop receiver and ingestion API

You own acquisition transport, evidence intake and persistence. Divya owns numerical processing and scientific result routes. Keep these boundaries explicit.

## 7.1 Recommended data flow

```text
ESP32 MicroPython
   | USB Serial (initial option) OR tested Wi-Fi transport
   v
Python acquisition receiver
   |-- validate protocol/frame/sequence
   |-- reconstruct sample blocks
   |-- persist raw block + metadata
   |-- update session health/gap records
   v
FastAPI local application
   |-- acquisition endpoints
   |-- evidence endpoints
   |-- database and local files
   |-- examiner endpoints
   v
Divya's scientific modules + Next.js frontend
```

FastAPI runs on the laptop, not on the ESP32. With USB serial, a local Python receiver (e.g. PySerial) reads the serial stream and hands validated blocks to storage/backend logic. With Wi-Fi, document the actual transport and endpoint contract.

## 7.2 Suggested acquisition module

```text
backend/app/acquisition/
├── serial_receiver.py
├── wifi_receiver.py          # only if Wi-Fi is selected
├── frame_parser.py
├── reference_ingest.py
├── audio_ingest.py
├── session_manager.py
├── device_monitor.py
└── schemas.py
```

- [ ] Implement the selected transport receiver.
- [ ] Validate protocol version and required fields.
- [ ] Validate frame length and payload boundaries.
- [ ] Validate sample count against payload length.
- [ ] Validate sample indices and block sequence.
- [ ] Detect missing, duplicate and out-of-order blocks.
- [ ] Persist explicit gap metadata; never synthesize missing measurements.
- [ ] Associate every block/file with a device and session.
- [ ] Record firmware/configuration versions.
- [ ] Persist data in a documented format Divya can read without guessing.
- [ ] Expose device/session health to the API.

## 7.3 FastAPI endpoints you own

| Endpoint | Method | Purpose | Owner |
|---|---|---|---|
| `/api/reference/status` | GET | Reference-node status/quality | Engineer 01 + Divya processing fields |
| `/api/reference/latest` | GET | Latest available reference reading, with validity/freshness | Shared integration |
| `/api/reference/sessions` | GET | List reference sessions | Engineer 01 |
| `/api/reference/upload` | POST | Receive reference blocks/session file | Engineer 01 |
| `/api/evidence/upload` | POST | Save original audio and create evidence ID | Engineer 01 |
| `/api/evidence/{id}` | GET | Evidence metadata and hash | Engineer 01 |
| `/api/analysis/start` | POST | Start examiner workflow | Engineer 01 |
| `/api/analysis/{id}` | GET | Examination state/progress | Engineer 01 |
| `/api/analysis/{id}/trace` | GET | Extracted ENF trace | Divya |
| `/api/analysis/{id}/match` | GET | Candidate matches/significance | Divya |
| `/api/analysis/{id}/edits` | GET | Candidate edit events | Divya |
| `/api/reports/{id}` | GET | Retrieve report/manifest | Engineer 01 orchestration; Divya scientific content |

## 7.4 API engineering checklist

- [ ] Use one shared FastAPI application.
- [ ] Separate routers for acquisition, evidence, analysis and examiner.
- [ ] Use Pydantic request/response schemas.
- [ ] Agree a consistent error shape with Divya.
- [ ] Validate upload file type/size and handle decode failures safely.
- [ ] Restrict file operations to approved SAMAY data directories.
- [ ] Never trust user-supplied filesystem paths.
- [ ] Add a local health endpoint.
- [ ] Document routes through OpenAPI.
- [ ] Keep settings in config/environment, not scattered hard-coded values.
- [ ] Test APIs using fixtures without physical hardware.

---

# 8. Phase 4 — Evidence integrity, database and provenance

## 8.1 Database ownership

You own database infrastructure and migrations. Divya supplies the scientific result fields and agrees the schemas with you.

Start with SQLite. Do not add PostgreSQL, Redis, a message broker or a separate database service for the first prototype unless a measured requirement appears.

Core blueprint entities:

| Entity | Important fields | Purpose |
|---|---|---|
| `device` | device ID, board revision, firmware version, calibration ID | Identify logger/configuration |
| `reference_session` | session ID, start/end UTC, clock source, uncertainty, status | One reference collection period |
| `reference_window` | timestamp, sample index, frequency, SNR, quality, gap flag | Processed reference estimates |
| `evidence_file` | evidence ID, original name, size, codec, SHA-256, intake UTC | Original recording record |
| `analysis_run` | analysis ID, evidence ID, algorithm version, params, state, creation time | Reproducible examination |
| `candidate_match` | analysis ID, session ID, offset, correlation, p-value, overlap, uncertainty | Matching results |
| `edit_event` | analysis ID, start/end, detector, score/class, review status | Candidate discontinuities |
| `artifact` | analysis ID, path, artifact type, SHA-256 | Derived files and reports |
| `audit_event` | event time, actor, action, object ID, details hash | Audit/provenance record |

## 8.2 Database implementation checklist

- [ ] Create SQLAlchemy models for devices and reference sessions.
- [ ] Create a raw reference block index or persistence model.
- [ ] Create evidence-file model.
- [ ] Create analysis-run/state model.
- [ ] Create candidate-match model using Divya's agreed schema.
- [ ] Create edit-event model using Divya's agreed schema.
- [ ] Create artifact model.
- [ ] Create audit-event model.
- [ ] Add Alembic migrations.
- [ ] Add indexes for IDs and timestamps where useful.
- [ ] Add foreign keys/relationships and agree retention/deletion behaviour.
- [ ] Represent unknown values as null/unknown, not invented measurements.
- [ ] Test database creation from a clean state.
- [ ] Test migrations, inserts, queries and persistence after restart.

## 8.3 Evidence intake and SHA-256

Hash the original audio as soon as it is received.

- [ ] Generate a unique evidence ID.
- [ ] Save original bytes in an originals-only area.
- [ ] Calculate SHA-256 from the original bytes.
- [ ] Record file size and intake timestamp.
- [ ] Record original filename and transfer method.
- [ ] Inspect and record format, sample rate, channels and duration.
- [ ] Create a separate working copy for decoding/conversion/analysis.
- [ ] Hash derived audio, traces, plots and reports where stored as artifacts.
- [ ] Record algorithm/configuration/model versions with each analysis.
- [ ] Keep an append-only audit record or hash-linked manifest.
- [ ] Test that changing a copy produces a different digest.

A hash verifies byte consistency against a previously recorded digest. It does not prove file creation time, identity of the recorder, truthfulness of the recording or correctness of the logger clock.

## 8.4 Recommended evidence directory

```text
data/
├── reference/
│   └── REF-YYYYMMDD-NNN/
│       ├── raw_blocks/
│       ├── reference_manifest.json
│       └── raw_index.json
├── evidence/
│   └── EV-YYYYMMDD-NNN/
│       ├── original.wav
│       ├── original.sha256
│       ├── metadata.json
│       ├── intake.json
│       └── working/
├── derived/
│   └── AN-YYYYMMDD-NNN/
│       ├── traces/
│       ├── plots/
│       ├── result.json
│       └── derived_manifest.json
└── reports/
    └── AN-YYYYMMDD-NNN/
        ├── report_en (chosen format)
        ├── report_ne (chosen format)
        └── manifest.json
```

- [ ] Agree the exact storage format and filenames with Divya.
- [ ] Keep original, working and derived artifacts separate.
- [ ] Prevent analysis code from overwriting originals.
- [ ] Back up the project dataset to a second location after important sessions/exhibition.

## 8.5 Reference-session manifest template

```json
{
  "session_id": "REF-YYYYMMDD-NNN",
  "device_id": "SAMAY-ESP32-01",
  "firmware_version": "0.1.0",
  "measurement_interface": "MODEL-TO-BE-RECORDED",
  "calibration_id": "CAL-TO-BE-ASSIGNED",
  "start_utc": null,
  "end_utc": null,
  "clock_sync_source": null,
  "clock_uncertainty_ms": null,
  "sampling_rate_nominal_hz": null,
  "sampling_rate_estimated_hz": null,
  "raw_file_sha256": null,
  "gaps": [],
  "notes": "Replace nulls with recorded values."
}
```

- [ ] Validate this manifest with a schema.
- [ ] Generate values from actual session metadata.
- [ ] Do not copy illustrative values into measured datasets.

## 8.6 Audio manifest template

```json
{
  "sample_id": "AUD-YYYYMMDD-NNN",
  "evidence_sha256": null,
  "original_filename": null,
  "recording_device": "INMP441 / documented phone model",
  "sample_rate_hz": null,
  "channels": null,
  "codec": "PCM WAV",
  "recorded_start_utc": null,
  "recorded_end_utc": null,
  "reference_session_id": null,
  "environment": "indoor / outdoor / controlled",
  "source_distance_m": null,
  "known_transformations": [],
  "consent_recorded": true
}
```

- [ ] Generate one manifest per recording.
- [ ] Record only facts that were actually measured/observed.
- [ ] Keep transformations empty unless a documented transformation occurred.
- [ ] Link the recording to its reference session only when the relationship is known.

---

# 9. Phase 5 — Agentic AI forensic examiner

> **Core design rule:** The agent coordinates tools and explains validated outputs. It does not create, alter or override scientific evidence.

## 9.1 Examiner responsibilities

The SAMAY Examiner should:

1. Inspect evidence metadata.
2. Call deterministic DSP/statistical tools.
3. Enforce quality and statistical gates.
4. Stop or branch when evidence is insufficient.
5. Request human review where appropriate.
6. Generate a plain-language report from validated structured outputs.
7. Record actions, tool arguments and results.

It must function offline with deterministic template reporting if the local LLM is unavailable.

## 9.2 State machine

Implement the following workflow states and normal transitions:

| State | Entry condition | Permitted next state(s) |
|---|---|---|
| `RECEIVED` | Upload accepted | `HASHED` |
| `HASHED` | Original saved and digest calculated | `INSPECTED` |
| `INSPECTED` | File decoded and metadata recorded | `QUALITY_CHECK`, `REJECTED_FILE` |
| `QUALITY_CHECK` | DSP quality features calculated | `EXTRACTED`, `INSUFFICIENT_SIGNAL` |
| `EXTRACTED` | Frequency trace and mask available | `REFERENCE_SEARCH` |
| `REFERENCE_SEARCH` | Candidate intervals evaluated | `MATCH_EVALUATION` |
| `MATCH_EVALUATION` | Null/candidate statistics available | `EDIT_REVIEW`, `INCONCLUSIVE` |
| `EDIT_REVIEW` | Change-point tools completed | `REPORT_READY` |
| `INSUFFICIENT_SIGNAL` | Quality gate failed | `REPORT_READY` |
| `REPORT_READY` | Report and audit manifest stored | `CLOSED` |

Add explicit operational handling for rejected files, technical failures, tool errors and interrupted workflows. Never allow arbitrary state jumps to a positive conclusion.

## 9.3 State-machine implementation

- [ ] Define typed states and terminal states.
- [ ] Define an allowed-transition map.
- [ ] Persist every state transition.
- [ ] Record step start/end, tool ID and error reason.
- [ ] Make retries idempotent where practical; avoid duplicate evidence or duplicate analysis runs.
- [ ] Add tool-call timeout/failure handling.
- [ ] Define whether interrupted runs can resume and what state is safe to resume from.
- [ ] Prevent a later stage from running before prerequisite outputs exist.
- [ ] Prevent a failed quality gate from entering reference search.
- [ ] Prevent the LLM from directly changing state.
- [ ] Test all allowed transitions and representative forbidden transitions.

## 9.4 Agent tool contracts and responsibility split

| Tool | Wrapper owner | Underlying scientific operation owner |
|---|---|---|
| `inspect_audio` | Engineer 01 | Engineer 01 |
| `calculate_sha256` | Engineer 01 | Engineer 01 |
| `assess_signal_quality` | Engineer 01 wrapper | Divya |
| `extract_enf` | Engineer 01 wrapper | Divya |
| `search_reference_database` | Engineer 01 wrapper | Divya |
| `evaluate_match` | Engineer 01 wrapper | Divya |
| `detect_edit_events` | Engineer 01 wrapper | Divya |
| `generate_report` | Shared orchestration | Divya supplies validated scientific content; Engineer 01 formats/orchestrates |

Tool intent:

- `inspect_audio(evidence_id or approved working path)` → format, sample rate, channels, duration, decode status.
- `calculate_sha256(original_file_path)` → digest and file size.
- `assess_signal_quality(audio, configuration)` → feature vector, class and reasons.
- `extract_enf(audio, selected bands/configuration)` → harmonic traces, fused trace, uncertainty and masks.
- `search_reference_database(trace, search range)` → ranked candidates and overlap counts.
- `evaluate_match(candidates, null protocol)` → correlation, empirical p-value and calibrated statistics.
- `detect_edit_events(trace, configuration)` → candidate event intervals and feature evidence.
- `generate_report(validated result)` → English/Nepali report and hashes.

Do not reimplement Divya's scientific algorithms inside your wrappers. Call the agreed service/function and validate its returned structure.

## 9.5 Decision rules to enforce

- [ ] If the original cannot be hashed or decoded, stop and report intake failure.
- [ ] If the signal-quality gate fails, do not search the reference database for a forensic conclusion; report insufficient ENF.
- [ ] If reference data do not cover the relevant interval or have disqualifying gaps, report the limitation.
- [ ] If the maximum match is not statistically distinguishable from the validated null, report `INCONCLUSIVE`.
- [ ] If a candidate differs from the claimed time, report conflict with the claim, not proof of fabrication.
- [ ] If edit tools flag an event, report a candidate/suspicious discontinuity with supporting measurements, not proof of deliberate editing.
- [ ] Do not merge timestamp inconsistency and edit detection into a binary fake/real label.
- [ ] Preserve alternative candidates and limitations.
- [ ] Require human review where the agreed workflow calls for it.

## 9.6 Approved result statuses

| Status | Meaning |
|---|---|
| `CONSISTENT_WITH_CLAIMED_INTERVAL` | Usable trace, reference coverage and sufficient validated statistical evidence support the claimed interval. |
| `INCONSISTENT_WITH_CLAIMED_INTERVAL` | Evidence conflicts with the claimed time under defined uncertainty and validation. |
| `EDIT_INDICATORS` | One or more suspicious signal discontinuities are flagged with supporting evidence. |
| `INCONCLUSIVE` | Weak signal, missing reference, ambiguous candidates, uncalibrated significance or excessive uncertainty. |
| `TECHNICAL_FAILURE` | File/software/data issue prevented completion; not a forensic conclusion. |

The deterministic scientific result determines the status. The LLM may explain it but cannot select, upgrade or alter it.

## 9.7 Local GPU/LLM integration

- [ ] Check GPU model, available VRAM and supported local inference runtimes.
- [ ] Select a model only after checking licence, speed, context length, structured output and tool-call support.
- [ ] Record model name, version, quantization and runtime settings.
- [ ] Implement a small, replaceable LLM client wrapper.
- [ ] Send only the minimal structured examination result needed for explanation.
- [ ] Do not send raw audio to the LLM.
- [ ] Do not send unnecessary personal information.
- [ ] Request plain-language explanation of validated fields, limitations and uncertainty.
- [ ] Validate output using a strict schema.
- [ ] Reject output that adds unsupported numerical claims or changes an approved status.
- [ ] Allow-list tools and arguments; do not grant arbitrary shell, filesystem or network access.
- [ ] Ensure the LLM cannot overwrite evidence, alter calculations, change analysis parameters without authorization or bypass gates.
- [ ] Implement deterministic explanation/report fallback.
- [ ] Test unavailable model, timeout, malformed output and unsupported claims.

**The LLM is not the forensic examiner in the scientific sense. It is a controlled coordinator and explanation layer around deterministic tools.**

## 9.8 Report orchestration

You own the workflow/rendering layer; Divya owns the scientific values and numerical interpretation.

- [ ] Receive a validated result object from Divya's service.
- [ ] Validate required fields and approved status.
- [ ] Include evidence ID and original SHA-256.
- [ ] Include reference-session ID.
- [ ] Include algorithm, parameter and model versions.
- [ ] Include quality reasons, masks and gaps.
- [ ] Include candidate interval, correlation, null method, empirical p-value and uncertainty when available.
- [ ] Include edit-event candidates and supporting features when available.
- [ ] Include limitations and an explicit inconclusive/technical-failure explanation.
- [ ] Generate English output.
- [ ] Generate Nepali output/explanation.
- [ ] Generate deterministic report if LLM is unavailable.
- [ ] Hash report and manifest.
- [ ] Store report artifacts and an audit event.

---

# 10. Phase 6 — Shared contracts and integration with Divya

## 10.1 Contracts to approve before substantial parallel coding

- [ ] Raw reference block format: protocol version, sequence, sample index, sample count, encoding, byte order and timestamp metadata.
- [ ] Reference session manifest.
- [ ] Audio evidence manifest.
- [ ] Original/working/derived storage path convention.
- [ ] Reference processed-trace schema.
- [ ] Extracted ENF trace schema.
- [ ] Quality result schema.
- [ ] Candidate match schema.
- [ ] Edit event schema.
- [ ] Final analysis result schema.
- [ ] API error structure.
- [ ] State names and allowed transitions.
- [ ] Versioning fields for algorithms, configurations and models.

## 10.2 Initial shared analysis result shape

```json
{
  "analysis_id": "AN-0001",
  "evidence_id": "EV-0001",
  "status": "INCONCLUSIVE",
  "enf_detected": null,
  "quality_class": null,
  "usable_harmonics_hz": [],
  "candidate_interval_utc": null,
  "correlation": null,
  "empirical_p_value": null,
  "timestamp_uncertainty_ms": null,
  "edit_events": [],
  "limitations": [],
  "algorithm_version": "0.1.0"
}
```

The nulls and empty arrays are placeholders, not measured values.

## 10.3 Joint integration tests

- [ ] Start the FastAPI application without the ESP32 attached.
- [ ] Upload a known WAV fixture.
- [ ] Verify evidence ID and SHA-256.
- [ ] Start a mocked analysis and verify state transitions.
- [ ] Connect Divya's quality assessment function.
- [ ] Connect Divya's ENF extraction function.
- [ ] Connect Divya's reference matching function.
- [ ] Connect Divya's edit detection function.
- [ ] Persist each structured output.
- [ ] Verify dashboard retrieval of session, analysis and report data.
- [ ] Run the complete path offline.

---

# 11. Phase 7 — Reliability, privacy, security and tests

## 11.1 Reliability

- [ ] No silent sample/block loss.
- [ ] No synthetic filling of long gaps presented as measured data.
- [ ] Log every reset, power interruption and transfer failure.
- [ ] Prevent laptop sleep during a designated logging session.
- [ ] Monitor disk space.
- [ ] Record a session heartbeat or equivalent health indicator.
- [ ] Measure long-duration uptime before making any continuous/24/7 claim.
- [ ] Record analysis runtime.
- [ ] Confirm offline operation.

## 11.2 Privacy and consent

- [ ] Use team-created recordings or recordings from volunteers who explicitly consent.
- [ ] Show a clear purpose/consent notice before judge/volunteer recording.
- [ ] Avoid collecting names or unnecessary identifying details.
- [ ] Keep test audio local.
- [ ] Define a retention/deletion policy.
- [ ] Do not send audio or unnecessary personal data to external LLMs.

## 11.3 Security

- [ ] Validate upload type and size.
- [ ] Reject invalid/corrupt files safely.
- [ ] Restrict file operations to approved directories.
- [ ] Prevent path traversal and unsafe filename handling.
- [ ] Validate every tool argument.
- [ ] Allow-list agent tools/arguments.
- [ ] Do not expose arbitrary shell or filesystem access to the LLM.
- [ ] Keep logs useful without recording unnecessary private audio content.

## 11.4 Unit tests

- [ ] Frame parser accepts valid frames and rejects malformed frames.
- [ ] Sequence/sample-index logic works.
- [ ] Missing/duplicate block detection works.
- [ ] Manifest schema validation works.
- [ ] SHA-256 matches a known test vector.
- [ ] Evidence upload creates expected original and metadata.
- [ ] Database models/migrations work from a clean database.
- [ ] State transition rules reject forbidden transitions.
- [ ] Tool argument validation rejects invalid requests.
- [ ] LLM response validation rejects unsupported claims/status changes.

## 11.5 Integration tests

- [ ] ESP32 test frame can be received and persisted.
- [ ] Raw reference data can be read by Divya's reference processor.
- [ ] Original audio can be ingested, hashed and read by Divya's loader.
- [ ] Agent wrapper can call a mocked scientific function.
- [ ] Agent wrapper can call the real scientific function after integration.
- [ ] Analysis state and outputs persist after restart.
- [ ] Reports/manifests can be retrieved.

## 11.6 Fault-injection tests

- [ ] Missing reference blocks.
- [ ] ESP32 reset.
- [ ] Serial disconnect or Wi-Fi interruption.
- [ ] Invalid WAV/unsupported codec.
- [ ] Low-quality signal.
- [ ] Missing reference coverage.
- [ ] LLM timeout/unavailable.
- [ ] Malformed LLM JSON.
- [ ] Database failure/disk full.

---

# 12. Phase 8 — Exhibition and offline deployment

## 12.1 Offline deployment checklist

- [ ] Preinstall firmware tools, Python packages and frontend dependencies before exhibition day.
- [ ] Confirm backend starts without Internet.
- [ ] Confirm local model is available or can be disabled.
- [ ] Confirm deterministic report works without the model.
- [ ] Confirm SQLite and evidence directories are local.
- [ ] Confirm prepared reference/audio samples are stored locally.
- [ ] Confirm no core examination feature depends on cloud storage or external APIs.
- [ ] Write a startup procedure and a recovery procedure.

## 12.2 Prepared demonstration samples

- [ ] **A — Original:** Team-created recording with validated ENF and known overlapping reference interval.
- [ ] **B — Edited copy:** Controlled cut/splice in a copy of A, with exact edit metadata.
- [ ] **C — Wrong claimed time:** Original A checked against an intentionally incorrect claimed interval.
- [ ] **D — Synthetic speech:** Demonstrate that missing ENF leads to insufficient signal/inconclusive; do not claim AI detection.
- [ ] **E — Live judge recording:** Consent-based live intake and quality assessment. Attempt full matching only when duration and signal quality permit.

## 12.3 Exhibition-day checklist

- [ ] Secure extension board; keep mains-side equipment enclosed/inaccessible.
- [ ] Confirm isolated interface approval and physical condition.
- [ ] Confirm ESP32 starts and shows current acquisition health.
- [ ] Confirm laptop clock synchronization source is recorded.
- [ ] Confirm local API, database and dashboard are running.
- [ ] Confirm agent is available or fallback mode is ready.
- [ ] Run prepared datasets end to end.
- [ ] Label data live only when it is genuinely live.
- [ ] Obtain consent for every live volunteer recording.
- [ ] Prepare a clear explanation of `INCONCLUSIVE`.
- [ ] Keep a backup dataset and backup copy of project files.

---

# 13. Personal progress tracker

The blueprint's indicative sequence is Phase 0 (1–2 days), Week 1 reference logger, Week 2 audio acquisition, Weeks 3–4 extraction, Week 5 matching, Week 6 statistics/edits, Week 7 ML, Week 8 agent/backend and Week 9 dashboard/demo. Your tasks run across these phases. The timing is indicative, not a guaranteed schedule.

## Phase status

- [ ] Phase 0 — Feasibility completed and go/no-go recorded.
- [ ] Phase 1 — Reference logger completed.
- [ ] Phase 2 — Audio acquisition completed.
- [ ] Phase 3 — Acquisition receiver and ingestion API completed.
- [ ] Phase 4 — Evidence integrity and database completed.
- [ ] Phase 5 — Agent state machine and tool orchestration completed.
- [ ] Phase 6 — Shared API integration completed.
- [ ] Phase 7 — Reliability/security tests completed.
- [ ] Phase 8 — Offline exhibition deployment completed.

## Weekly engineering log

| Week/dates | Planned work | Completed work | Blockers | Evidence/commit links | Next actions |
|---|---|---|---|---|---|
|  |  |  |  |  |  |
|  |  |  |  |  |  |
|  |  |  |  |  |  |

## Decision log

| Date | Decision | Reason/evidence | Approved by | Follow-up |
|---|---|---|---|---|
|  |  |  |  |  |

## Blocker log

| Date opened | Blocker | Impact | Owner | Next action | Status |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

---

# 14. Definition of done — Engineer 01

- [ ] ESP32 collects/transfers raw reference blocks with sample indices, timestamps and health flags.
- [ ] ESP32 captures INMP441 audio using documented I2S settings and transfers a valid original WAV.
- [ ] Receiver detects gaps, duplicates, resets and interrupted transfers.
- [ ] Reference sessions/audio evidence have validated manifests.
- [ ] Original audio is preserved and hashed on intake.
- [ ] Working/derived copies are separate from originals.
- [ ] Acquisition/evidence/database APIs work locally.
- [ ] Database persists sessions, evidence, analysis state, artifacts and audit events.
- [ ] Examiner state machine enforces valid transitions and gates.
- [ ] Agent tools call Divya's scientific functions instead of duplicating them.
- [ ] LLM explains validated structured outputs and cannot alter science/status.
- [ ] Deterministic reporting works when the model is unavailable.
- [ ] Complete application works offline.
- [ ] Unit/integration/fault-injection tests pass or known limitations are documented.
- [ ] Exhibition safety and backup procedures are documented and rehearsed.

---

# 15. Working agreement with Divya

## Daily coordination

- [ ] Hold a brief engineering sync.
- [ ] Share completed work, blockers and interface/schema changes.
- [ ] Notify Divya before changing shared schemas or database fields.
- [ ] Push small, understandable commits.
- [ ] Keep reproducible fixtures for major modules.

## At least twice per week

- [ ] Integrate latest acquisition changes into the backend.
- [ ] Test raw reference/audio fixtures with Divya's scientific modules.
- [ ] Test scientific result schemas with the agent wrappers.
- [ ] Verify the agent cannot bypass quality/statistical gates.
- [ ] Run at least one end-to-end fixture examination.

## Git ownership

Suggested branches:

- `feature/esp32-firmware`
- `feature/acquisition-api`
- `feature/evidence-storage`
- `feature/agent-examiner`
- `feature/llm-integration`

Use a shared integration branch such as `dev`; merge to `main` only after agreed tests pass. Do not directly modify Divya's DSP, matching, ML or frontend modules without a joint review.

---

# 16. Source references

This plan is derived mainly from the SAMAY blueprint:

- Pages 3–4: project purpose, objectives, scope and exclusions.
- Pages 7–8: system architecture and functional/non-functional requirements.
- Pages 9–12: approved hardware, safety, reference acquisition, timestamps and raw-data preservation.
- Pages 28–29: agent role, state machine, tool contracts, decision rules and verdict taxonomy.
- Pages 30–34: local stack, APIs, database entities, hashes, manifests and privacy.
- Pages 36–37: day-one feasibility and go/no-go criteria.
- Pages 38–39: roadmap and repository structure.
- Pages 42–43: exhibition samples and demonstration.
- Pages 46–49: failure handling, limitations, risks and operating checklists.
- Pages 52–53: reference/audio manifests and examination configuration.

**Engineering principle:** Build the measurement before the interface. Validate the signal before the model. Quantify uncertainty before making a claim.
