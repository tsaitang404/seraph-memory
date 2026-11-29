-- Durable bounded dispatcher cursor. Unconfigured/disabled execution does not consume events.
CREATE TABLE pipeline_cursors (
 scope_id TEXT NOT NULL REFERENCES scopes(id), consumer TEXT NOT NULL,
 last_sequence INTEGER NOT NULL CHECK(last_sequence>=0), PRIMARY KEY(scope_id,consumer)
);
