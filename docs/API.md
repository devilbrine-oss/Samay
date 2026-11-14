# SAMAY API

Generated from the app's OpenAPI schema by `python scripts/gen_api_doc.py`
(the committed copy was written by hand where the audio stack is unavailable —
regenerate before publishing).

Auth column: `token` means the route is mutating and requires `X-Samay-Token`
when `SAMAY_API_TOKEN` is set.

| Method | Path | Auth | Request | Response | Errors |
|---|---|---|---|---|---|
| GET | `/api/health` | — | — | `HealthResponse` | — |
| GET | `/api/evidence` | — | query `limit`, `offset` | `list[EvidenceManifest]` | 422 |
| POST | `/api/evidence/upload` | token | multipart `file` + consent fields | `EvidenceManifest` (201) | 400, 413, 422 |
| GET | `/api/evidence/{evidence_id}` | — | — | `EvidenceManifest` | 400, 404 |
| POST | `/api/evidence/{evidence_id}/verify` | token | — | `{ok, sha256_expected, sha256_actual, checked_utc}` | 400, 404 |
| GET | `/api/evidence/{evidence_id}/audio` | — | `Range` header | audio bytes (200/206) | 400, 404 |
| POST | `/api/analysis/start` | token | `AnalysisStartRequest` | `JobStatus` (202) | 400, 404, 422, 503 |
| GET | `/api/analysis` | — | query `limit`, `offset` | `list[AnalysisRun]` (no transitions) | 422 |
| GET | `/api/analysis/{analysis_id}` | — | — | `AnalysisRun` (with transitions) | 400, 404 |
| GET | `/api/analysis/{analysis_id}/quality` | — | — | `QualityResult` | 404 |
| GET | `/api/analysis/{analysis_id}/extraction` | — | — | `ExtractionResult` | 404 |
| GET | `/api/analysis/{analysis_id}/trace` | — | — | `ExtractionResult` | 404 |
| GET | `/api/analysis/{analysis_id}/reference` | — | — | `ReferenceResult` | 404 |
| GET | `/api/analysis/{analysis_id}/match` | — | — | `MatchResult` | 404 |
| GET | `/api/analysis/{analysis_id}/edits` | — | — | `EditResult` | 404 |
| GET | `/api/analysis/{analysis_id}/final` | — | — | `FinalResult` | 404 |
| GET | `/api/analysis/{analysis_id}/audio` | — | `Range` header | audio bytes (200/206) | 404 |
| GET | `/api/reports/{analysis_id}` | — | query `lang=en|ne` | `ReportDocument` | 404 `REPORT_NOT_READY`, 422 |
| GET | `/api/reports/{analysis_id}/manifest` | — | — | `ReportManifest` | 404 |
| GET | `/api/reports/{analysis_id}/download` | — | query `lang`, `format=md|json` | file (`Content-Disposition`) | 404, 422 |
| POST | `/api/reports/{analysis_id}/regenerate` | token | — | `ReportManifest` | 404 |
| GET | `/api/reference/status` | — | — | `ReferenceStatus` | — |
| GET | `/api/reference/latest` | — | — | `ReferenceLatest` | — |
| GET | `/api/reference/sessions` | — | — | `list[ReferenceSessionInfo]` | — |
| POST | `/api/reference/upload` | token | multipart `manifest`+`blocks`+`samples` or `trace_csv` | `ReferenceSessionInfo` (201) | 409, 413, 422 |
| POST | `/api/reference/sessions/{session_id}/process` | token | — | `{session_id, processed, n_points, data_kind}` | 404, 422 |
| POST | `/api/reference/simulator/start` | token | `{duration_s, speedup, seed, faults?}` | `ReferenceSessionInfo` | 409, 422 |
| POST | `/api/reference/simulator/stop` | token | — | `ReferenceSessionInfo` | 409 `NO_ACTIVE_SESSION` |
| POST | `/api/reference/serial/ports` | token | — | `list[{device, description}]` | — |
| POST | `/api/reference/serial/start` | token | `{port, baud}` | `ReferenceSessionInfo` | 422, 504, 409 |
| POST | `/api/reference/tcp/start` | token | `{host, port}` | `ReferenceSessionInfo` | 422, 504, 409 |
| POST | `/api/reference/stop` | token | — | `ReferenceSessionInfo \| null` | — |
| GET | `/api/science/models` | — | — | `list[ModelInfo]` | — |
| GET | `/api/science/jobs/{analysis_id}` | — | — | `JobStatus` | 404 |
| GET | `/api/science/demo-scenarios` | — | — | `list[DemoScenario]` | — |
| POST | `/api/science/examine` | — | `ExamineRequest` | `JobStatus` (202) | 400, 422 |
| POST | `/api/science/upload-audio` | — | multipart `file` | `UploadAudioResponse` | 400, 413 |
| GET | `/api/science/spectrogram` | — | query `audio_path`, `harmonic` | `SpectrogramView` | 400 |
| GET | `/api/reference/{session_id}/trace` | — | query `start`, `end` | `ReferenceTraceWindow` | 400, 404, 422 |

## Error envelope

Every error is `{"error": {"code", "message", "details"}}` — never a stack trace,
an absolute path or client input echoed back.
