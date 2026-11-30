-- Native-plugin operational state, never knowledge or credential storage.
CREATE TABLE plugin_state_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), plugin_id TEXT NOT NULL, state_key TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>0), value_json TEXT NOT NULL,
 configuration_revision INTEGER NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 reason TEXT NOT NULL, operation_id TEXT NOT NULL, recorded_at REAL NOT NULL,
 PRIMARY KEY(scope_id,plugin_id,state_key,revision)
);
CREATE TABLE plugin_state_heads (
 scope_id TEXT NOT NULL, plugin_id TEXT NOT NULL, state_key TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(scope_id,plugin_id,state_key),
 FOREIGN KEY(scope_id,plugin_id,state_key,revision) REFERENCES plugin_state_revisions(scope_id,plugin_id,state_key,revision)
);
CREATE TRIGGER immutable_plugin_state_update BEFORE UPDATE ON plugin_state_revisions BEGIN SELECT RAISE(ABORT,'immutable plugin state revision'); END;
CREATE TRIGGER immutable_plugin_state_delete BEFORE DELETE ON plugin_state_revisions BEGIN SELECT RAISE(ABORT,'immutable plugin state revision'); END;
