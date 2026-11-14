# app/database — persistence layer (owned by Engineer 02)

SQLite through SQLAlchemy 2.x. Created with `create_all()` plus a single
`schema_meta(version)` row; Alembic is optional and not required to run.

| Module | Responsibility |
|---|---|
| `engine.py` | `get_db_url()` (resolved at **call time**: `SAMAY_DB_URL`, else `<data root>/samay.db`), `Database` (`session()` context manager, `create_all()`, `dispose()`), the URL-keyed singleton `get_database()` and `reset_database_singleton()`. |
| `models.py` | Every table of CONTRACTS §6, the `UTCDateTime` type (naive datetimes are rejected, reads are tz-aware UTC) and the mapper events that make `audit_events` append-only. |
| `repositories.py` | One function per operation, taking a `Session`, returning Pydantic models. Illegal state transitions raise `ValueError`; unknown ids raise `KeyError`. |
| `indexed_store.py` | `IndexedResultStore(inner, db)` — delegates to the real store and mirrors artifacts, analysis state, candidate matches and edit events into the database. **JSON artifacts stay authoritative**; a mirroring failure is logged and never breaks `save`. |

## Concurrency

SQLite is opened with `check_same_thread=False`, `PRAGMA foreign_keys=ON`,
`journal_mode=WAL` and `busy_timeout=5000`. Every repository call uses its own
short-lived `Session` from `Database.session()`, so the API's worker threads
never share a session or a transaction. There is no global write lock in this
package; WAL plus the busy timeout bounds contention instead.

`IndexedResultStore` does not lock around the inner store beyond what the inner
store does itself; the two writes (JSON, then DB row) are not atomic with each
other. The JSON write is the durable one, so the worst case is a stale index
row, never a lost result.
