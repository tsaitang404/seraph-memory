-- Local platform database v1. Never run against the legacy Hermes store.
CREATE TABLE platform_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO platform_meta VALUES ('schema_version','1');
CREATE TABLE workspaces (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE principals (
 id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
 name TEXT NOT NULL, admin INTEGER NOT NULL DEFAULT 0 CHECK(admin IN (0,1)),
 disabled INTEGER NOT NULL DEFAULT 0 CHECK(disabled IN (0,1)), UNIQUE(id,workspace_id)
);
CREATE TABLE scopes (
 id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id), name TEXT NOT NULL,
 UNIQUE(id,workspace_id), UNIQUE(workspace_id,name)
);
CREATE TABLE scope_grants (
 principal_id TEXT NOT NULL, workspace_id TEXT NOT NULL, scope_id TEXT NOT NULL,
 permission TEXT NOT NULL CHECK(permission IN ('read','write','accept','work')),
 PRIMARY KEY(principal_id,scope_id,permission),
 FOREIGN KEY(principal_id,workspace_id) REFERENCES principals(id,workspace_id),
 FOREIGN KEY(scope_id,workspace_id) REFERENCES scopes(id,workspace_id)
);
CREATE TABLE operations (
 workspace_id TEXT NOT NULL REFERENCES workspaces(id), principal_id TEXT NOT NULL,
 operation_id TEXT NOT NULL, input_digest TEXT NOT NULL, result_json TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(workspace_id,principal_id,operation_id),
 FOREIGN KEY(principal_id,workspace_id) REFERENCES principals(id,workspace_id)
);
CREATE TABLE sources (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), system TEXT NOT NULL,
 external_id TEXT NOT NULL, current_revision INTEGER NOT NULL CHECK(current_revision>0),
 UNIQUE(scope_id,system,external_id), UNIQUE(id,scope_id),
 FOREIGN KEY(id,current_revision) REFERENCES source_revisions(source_id,revision) DEFERRABLE INITIALLY DEFERRED
);
-- Source text is archived transactionally in SQLite for phase 1 (not in an external blob store).
CREATE TABLE source_revisions (
 source_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 external_revision TEXT, content TEXT NOT NULL, content_hash TEXT NOT NULL,
 observed_at TEXT, recorded_at REAL NOT NULL, operation_id TEXT NOT NULL,
 PRIMARY KEY(source_id,revision), UNIQUE(source_id,revision,scope_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE UNIQUE INDEX source_external_revision ON source_revisions(source_id,external_revision) WHERE external_revision IS NOT NULL;
CREATE TABLE entities (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), type_key TEXT NOT NULL,
 current_revision INTEGER NOT NULL CHECK(current_revision>0), UNIQUE(id,scope_id),
 FOREIGN KEY(id,current_revision) REFERENCES entity_revisions(entity_id,revision) DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE entity_keys (
 scope_id TEXT NOT NULL, namespace TEXT NOT NULL, external_key TEXT NOT NULL, entity_id TEXT NOT NULL,
 PRIMARY KEY(scope_id,namespace,external_key),
 FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id)
);
CREATE TABLE entity_revisions (
 entity_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 name TEXT NOT NULL, description TEXT NOT NULL, reason TEXT NOT NULL, operation_id TEXT NOT NULL, recorded_at REAL NOT NULL,
 PRIMARY KEY(entity_id,revision), FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id)
);
CREATE TABLE assertions (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id),
 current_revision INTEGER NOT NULL CHECK(current_revision>0), UNIQUE(id,scope_id),
 FOREIGN KEY(id,current_revision) REFERENCES assertion_revisions(assertion_id,revision) DEFERRABLE INITIALLY DEFERRED
);
-- All historical identity keys remain reserved for the same assertion.
CREATE TABLE assertion_keys (
 scope_id TEXT NOT NULL, identity_key TEXT NOT NULL, assertion_id TEXT NOT NULL,
 PRIMARY KEY(scope_id,identity_key), FOREIGN KEY(assertion_id,scope_id) REFERENCES assertions(id,scope_id)
);
CREATE TABLE assertion_revisions (
 assertion_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 body_json TEXT NOT NULL, source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 reason TEXT NOT NULL, operation_id TEXT NOT NULL, recorded_at REAL NOT NULL,
 PRIMARY KEY(assertion_id,revision), UNIQUE(assertion_id,revision,scope_id),
 FOREIGN KEY(assertion_id,scope_id) REFERENCES assertions(id,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE TABLE assertion_evidence (
 assertion_id TEXT NOT NULL, assertion_revision INTEGER NOT NULL, scope_id TEXT NOT NULL,
 source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 PRIMARY KEY(assertion_id,assertion_revision,source_id,source_revision),
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE TABLE acceptances (
 assertion_id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, accepted_revision INTEGER NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>0), status TEXT NOT NULL CHECK(status IN ('accepted','disputed','retracted')),
 FOREIGN KEY(assertion_id,accepted_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id)
);
CREATE TABLE acceptance_history (
 assertion_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 accepted_revision INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('accepted','disputed','retracted')),
 reason TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, recorded_at REAL NOT NULL,
 PRIMARY KEY(assertion_id,revision),
 FOREIGN KEY(assertion_id,accepted_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id)
);
CREATE TABLE outbox (
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE,
 scope_id TEXT NOT NULL REFERENCES scopes(id), aggregate_type TEXT NOT NULL,
 aggregate_id TEXT NOT NULL, aggregate_revision INTEGER NOT NULL,
 event_type TEXT NOT NULL, operation_id TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE INDEX outbox_scope_sequence ON outbox(scope_id,sequence);
CREATE TABLE outbox_deliveries (
 event_id TEXT NOT NULL REFERENCES outbox(event_id), consumer TEXT NOT NULL, job_id TEXT NOT NULL REFERENCES jobs(id),
 PRIMARY KEY(event_id,consumer)
);
CREATE TABLE jobs (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), kind TEXT NOT NULL,
 dedupe_key TEXT NOT NULL, input_digest TEXT NOT NULL, payload_json TEXT NOT NULL, input_versions_json TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('queued','running','retry_wait','succeeded','failed','cancelled','superseded')),
 attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0), max_attempts INTEGER NOT NULL CHECK(max_attempts BETWEEN 1 AND 100),
 run_after REAL NOT NULL, lease_owner TEXT REFERENCES principals(id), lease_until REAL,
 fencing_token INTEGER NOT NULL DEFAULT 0 CHECK(fencing_token>=0),
 result_json TEXT, completion_digest TEXT, retry_digest TEXT, error_code TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
 UNIQUE(scope_id,dedupe_key),
 CHECK ((state='running' AND lease_owner IS NOT NULL AND lease_until IS NOT NULL) OR (state!='running' AND lease_until IS NULL))
);
CREATE INDEX jobs_due ON jobs(scope_id,state,run_after,created_at);
CREATE INDEX jobs_lease ON jobs(state,lease_until);

-- Append-only audit and identity records. Cleanup requires a future explicit migration/protocol.
CREATE TRIGGER immutable_source_revisions_update BEFORE UPDATE ON source_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_source_revisions_delete BEFORE DELETE ON source_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_entity_revisions_update BEFORE UPDATE ON entity_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_entity_revisions_delete BEFORE DELETE ON entity_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_assertion_revisions_update BEFORE UPDATE ON assertion_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_assertion_revisions_delete BEFORE DELETE ON assertion_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_acceptance_history_update BEFORE UPDATE ON acceptance_history
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_acceptance_history_delete BEFORE DELETE ON acceptance_history
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_outbox_update BEFORE UPDATE ON outbox
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_outbox_delete BEFORE DELETE ON outbox
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_operations_update BEFORE UPDATE ON operations
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_operations_delete BEFORE DELETE ON operations
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_assertion_evidence_update BEFORE UPDATE ON assertion_evidence
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_assertion_evidence_delete BEFORE DELETE ON assertion_evidence
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_entity_keys_update BEFORE UPDATE ON entity_keys
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_entity_keys_delete BEFORE DELETE ON entity_keys
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_assertion_keys_update BEFORE UPDATE ON assertion_keys
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_assertion_keys_delete BEFORE DELETE ON assertion_keys
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_outbox_deliveries_update BEFORE UPDATE ON outbox_deliveries
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_outbox_deliveries_delete BEFORE DELETE ON outbox_deliveries
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
