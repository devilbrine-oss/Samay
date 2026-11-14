# SAMAY — Decision log

Dated decisions, with the reason that made them. Newest last.

| Date | Decision | Rationale |
|---|---|---|
| 2026-11-10 | Data root is `data/` (override `SAMAY_DATA_ROOT`), resolved at call time | One portable folder for exhibition; tests redirect it without patching modules. |
| 2026-11-10 | Database is SQLite with WAL, `busy_timeout=5000`, foreign keys on | Readers never block the writer; a locked DB is a bounded wait, not a crash. |
| 2026-11-10 | JSON artifacts are the source of truth; the DB indexes them | A lost index is rebuildable; a lost artifact is not. Reports can always be regenerated. |
| 2026-11-10 | API errors use the nested envelope `{"error": {code, message, details}}` | A client can tell a transport failure from a parseable body; flat envelopes collide with result schemas. |
| 2026-11-10 | Null distribution = phase-randomised residual (with `segment`/`block_shuffle` available) | Keeps the ENF spectrum while destroying the time alignment; documented on every match. |
| 2026-11-10 | CUSUM threshold `cusum_h = 8.0` | Empirical compromise between missed edits and false alarms; declared provisional. |
| 2026-11-10 | The verdict vocabulary is closed | "fake" / "authentic" are conclusions a prototype cannot support; five statuses are all the engine may say. |
| 2026-11-10 | No claimed interval ⇒ `INCONCLUSIVE` + `CLAIM_NOT_PROVIDED` (edit analysis still runs) | Refusing to guess the claim is the honest behaviour. |
| 2026-11-10 | The ML quality model is advisory only | It never changes `quality_class`, reason codes or the verdict; trained on synthetic data it can only demonstrate a pipeline. |
| 2026-11-10 | Edit-type model stays offline / experimental | No labelled real edits exist; wiring it would be an unsupported claim. |
| 2026-11-10 | Firmware and the AI agent belong to Engineer 01 | Scope boundary in `00_CONTEXT.md`; this repo provides the seam, tools and contract. |
| 2026-11-10 | Reports are deterministic templates (`TEMPLATE_VERSION 1.0`), EN + NE | Reproducible, reviewable, and identical in wording to the dashboard. |
| 2026-11-10 | Synthetic data is always labelled (watermark in reports, badge in UI, `data_kind`) | The demo must never be mistaken for a measurement. |
| 2026-11-14 | Body-size middleware caps declared `Content-Length` | Hostile clients cannot exhaust memory before validation. |
| 2026-11-14 | `SAMAY_API_TOKEN` guards mutating routes only | Reads stay usable on the exhibition laptop; writes are opt-in protected. |
| 2026-11-14 | The examiner is a `Protocol`, the deterministic runner the default | Engineer 01's agent can replace orchestration without touching the science. |
