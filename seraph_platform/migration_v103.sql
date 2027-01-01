-- Per-instance/channel inbound credentials. Only digests and metadata persist.
CREATE TABLE instance_credentials (
 id TEXT PRIMARY KEY,
 scope_id TEXT NOT NULL REFERENCES scopes(id),
 instance_id TEXT NOT NULL,
 channel TEXT NOT NULL CHECK(channel IN ('hermes','magpie','direct')),
 principal_id TEXT NOT NULL REFERENCES principals(id),
 digest TEXT NOT NULL UNIQUE CHECK(length(digest)=64),
 expires_at REAL NOT NULL,
 created_at REAL NOT NULL,
 last_used_at REAL,
 revoked_at REAL,
 replaced_by TEXT REFERENCES instance_credentials(id),
 issued_by TEXT NOT NULL REFERENCES principals(id),
 FOREIGN KEY(instance_id,scope_id) REFERENCES hermes_instances(id,scope_id)
);
CREATE UNIQUE INDEX instance_credentials_live_binding ON instance_credentials(instance_id,channel) WHERE revoked_at IS NULL;
CREATE INDEX instance_credentials_scope_listing ON instance_credentials(scope_id,instance_id,created_at,id);
CREATE TABLE instance_credential_events (
 id TEXT PRIMARY KEY,
 credential_id TEXT NOT NULL REFERENCES instance_credentials(id),
 action TEXT NOT NULL CHECK(action IN ('issued','rotated','revoked')),
 actor_id TEXT NOT NULL REFERENCES principals(id),
 occurred_at REAL NOT NULL
);
CREATE TRIGGER instance_credential_events_no_update BEFORE UPDATE ON instance_credential_events BEGIN SELECT RAISE(ABORT,'Credential audit is immutable'); END;
CREATE TRIGGER instance_credential_events_no_delete BEFORE DELETE ON instance_credential_events BEGIN SELECT RAISE(ABORT,'Credential audit is immutable'); END;
CREATE TRIGGER "read_mutation_track_instance_credentials_insert" AFTER INSERT ON "instance_credentials" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('instance_credentials','INSERT'); END;
CREATE TRIGGER "read_mutation_track_instance_credentials_update" AFTER UPDATE ON "instance_credentials" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('instance_credentials','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_instance_credentials_delete" AFTER DELETE ON "instance_credentials" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('instance_credentials','DELETE'); END;
CREATE TRIGGER "read_mutation_track_instance_credential_events_insert" AFTER INSERT ON "instance_credential_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('instance_credential_events','INSERT'); END;
CREATE TRIGGER "read_mutation_track_instance_credential_events_update" AFTER UPDATE ON "instance_credential_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('instance_credential_events','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_instance_credential_events_delete" AFTER DELETE ON "instance_credential_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('instance_credential_events','DELETE'); END;
