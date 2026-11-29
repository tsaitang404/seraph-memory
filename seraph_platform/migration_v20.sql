CREATE TABLE trilium_push_attempts (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), intent_id TEXT NOT NULL REFERENCES trilium_write_intents(id),
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE trilium_push_observations (
 attempt_id TEXT NOT NULL REFERENCES trilium_push_attempts(id), revision INTEGER NOT NULL CHECK(revision>0),
 scope_id TEXT NOT NULL REFERENCES scopes(id), state TEXT NOT NULL CHECK(state IN ('expected_present','target_present','conflict')),
 observation_json TEXT NOT NULL, error_code TEXT, principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL,
 PRIMARY KEY(attempt_id,revision)
);
CREATE TRIGGER trilium_attempt_no_update BEFORE UPDATE ON trilium_push_attempts BEGIN SELECT RAISE(ABORT,'immutable push attempt'); END;
CREATE TRIGGER trilium_attempt_no_delete BEFORE DELETE ON trilium_push_attempts BEGIN SELECT RAISE(ABORT,'immutable push attempt'); END;
CREATE TRIGGER trilium_push_observation_no_update BEFORE UPDATE ON trilium_push_observations BEGIN SELECT RAISE(ABORT,'immutable push observation'); END;
CREATE TRIGGER trilium_push_observation_no_delete BEFORE DELETE ON trilium_push_observations BEGIN SELECT RAISE(ABORT,'immutable push observation'); END;
