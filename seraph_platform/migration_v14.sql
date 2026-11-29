CREATE TABLE session_snapshots (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id),
 principal_id TEXT NOT NULL REFERENCES principals(id), external_key TEXT NOT NULL,
 content_hash TEXT NOT NULL, total_bytes INTEGER NOT NULL, part_count INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('staging','complete')), created_at REAL NOT NULL,
 UNIQUE(scope_id,principal_id,external_key,content_hash), UNIQUE(id,scope_id)
);
CREATE TABLE session_snapshot_parts (
 snapshot_id TEXT NOT NULL, scope_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
 content TEXT NOT NULL, content_hash TEXT NOT NULL, source_id TEXT,
 PRIMARY KEY(snapshot_id,ordinal),
 FOREIGN KEY(snapshot_id,scope_id) REFERENCES session_snapshots(id,scope_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
