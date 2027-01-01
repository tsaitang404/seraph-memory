# SQLite contention in background services

Model and processing Skill preflight reads, and Trilium mapping, entity snapshot and connection reads, use read-only WAL snapshots. They keep the existing authorization and input checks. Nested calls inside a write command inherit that command's transaction, so command validation and effects remain atomic.

Previously these reads acquired `BEGIN IMMEDIATE`. A concurrent writer could make model preflight return HTTP 500; graph snapshots could also hold the writer lock while traversing eligible knowledge. Worker startup validates the schema under a write transaction and can encounter the same contention.

The pipeline CLI supports `--batch-size` (1–1000, default 16) to bound the number of outbox events per dispatch transaction and `--database-timeout` (0.01–60 seconds, default 30) for SQLite lock admission, including startup. Store callers retain a five-second default unless they explicitly supply `timeout`. Waiting occurs in SQLite before transaction admission; no transaction body, model request or uncertain remote write is replayed. These controls do not impose a wall-clock limit on one event's validation.

Regression coverage uses disposable WAL databases, without model network access:

- An external writer remains open while model/Skill preflight succeeds directly and over authenticated HTTP.
- Trilium snapshot, mapping and connection reads succeed while another connection owns the writer lock.
- Explicit startup and transaction admission waits succeed after a controlled lock release.
- A lock timeout never enters or replays the transaction body.
- The pipeline CLI passes its bounded batch and database timeout to the real boundaries.

For production diagnosis, record exception type, SQLite numeric error code and code locations only. Avoid SQL, arguments, exception messages and source content. Per-line Python tracing can heavily distort transaction timing; use transaction-boundary timing and separate acquisition wait from time held. Service activation is checked separately from package installation, and stability requires unchanged process identities and restart counts over an observation interval.
