-- Native plugin lifecycle and config-document synchronization are scoped data.
CREATE TABLE plugin_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), plugin_id TEXT NOT NULL, revision INTEGER NOT NULL,
 manifest_digest TEXT NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
 grants_json TEXT NOT NULL, config_json TEXT NOT NULL, reason TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,plugin_id,revision)
);
CREATE TABLE plugin_heads (
 scope_id TEXT NOT NULL, plugin_id TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(scope_id,plugin_id), FOREIGN KEY(scope_id,plugin_id,revision) REFERENCES plugin_revisions(scope_id,plugin_id,revision)
);
CREATE TABLE plugin_documents (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), plugin_id TEXT NOT NULL,
 profile_id TEXT NOT NULL, relative_path TEXT NOT NULL, note_id TEXT NOT NULL,
 source_id TEXT NOT NULL, revision INTEGER NOT NULL, cache_id TEXT REFERENCES memory_caches(id),
 UNIQUE(scope_id,plugin_id,profile_id,relative_path), UNIQUE(scope_id,plugin_id,note_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE TABLE plugin_document_baselines (
 document_id TEXT NOT NULL REFERENCES plugin_documents(id), scope_id TEXT NOT NULL,
 revision INTEGER NOT NULL, content TEXT NOT NULL, local_content TEXT NOT NULL, remote_content TEXT NOT NULL, remote_blob_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('synced','adopt_local','conflict')),
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(document_id,revision)
);
CREATE TABLE plugin_sync_attempts (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES plugin_documents(id), scope_id TEXT NOT NULL,
 document_revision INTEGER NOT NULL, configuration_digest TEXT NOT NULL,
 target_content TEXT NOT NULL, local_content TEXT NOT NULL, remote_content TEXT NOT NULL, remote_blob_id TEXT NOT NULL,
 platform_source_revision INTEGER NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL, created_at REAL NOT NULL, job_id TEXT NOT NULL REFERENCES jobs(id)
);
CREATE TABLE plugin_sync_results (
 attempt_id TEXT PRIMARY KEY REFERENCES plugin_sync_attempts(id), scope_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('synced','conflict')), detail_json TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL
);
CREATE TRIGGER immutable_plugin_revisions_update BEFORE UPDATE ON plugin_revisions BEGIN SELECT RAISE(ABORT,'immutable plugin revision'); END;
CREATE TRIGGER immutable_plugin_revisions_delete BEFORE DELETE ON plugin_revisions BEGIN SELECT RAISE(ABORT,'immutable plugin revision'); END;
CREATE TRIGGER immutable_plugin_baselines_update BEFORE UPDATE ON plugin_document_baselines BEGIN SELECT RAISE(ABORT,'immutable plugin baseline'); END;
CREATE TRIGGER immutable_plugin_baselines_delete BEFORE DELETE ON plugin_document_baselines BEGIN SELECT RAISE(ABORT,'immutable plugin baseline'); END;
CREATE TRIGGER immutable_plugin_attempts_update BEFORE UPDATE ON plugin_sync_attempts BEGIN SELECT RAISE(ABORT,'immutable plugin attempt'); END;
CREATE TRIGGER immutable_plugin_attempts_delete BEFORE DELETE ON plugin_sync_attempts BEGIN SELECT RAISE(ABORT,'immutable plugin attempt'); END;
CREATE TRIGGER immutable_plugin_results_update BEFORE UPDATE ON plugin_sync_results BEGIN SELECT RAISE(ABORT,'immutable plugin result'); END;
CREATE TRIGGER immutable_plugin_results_delete BEFORE DELETE ON plugin_sync_results BEGIN SELECT RAISE(ABORT,'immutable plugin result'); END;
-- Scheduling cursors/diagnostic codes are mutable runtime state, not evidence.
CREATE TABLE plugin_runtime_state (
 scope_id TEXT NOT NULL REFERENCES scopes(id), plugin_id TEXT NOT NULL,
 key TEXT NOT NULL, value_json TEXT NOT NULL, PRIMARY KEY(scope_id,plugin_id,key)
);
