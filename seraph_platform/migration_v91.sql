-- Durable per-executor fair scan position; never knowledge or approval authority.
CREATE TABLE evidence_append_scan_states (
 scope_id TEXT NOT NULL REFERENCES scopes(id),principal_id TEXT NOT NULL REFERENCES principals(id),
 after_sequence INTEGER NOT NULL CHECK(typeof(after_sequence)='integer' AND after_sequence>=0),
 observed_sequence INTEGER NOT NULL CHECK(typeof(observed_sequence)='integer' AND observed_sequence>=0),
 next_sweep_at REAL NOT NULL CHECK(typeof(next_sweep_at) IN ('real','integer') AND next_sweep_at>=0),
 policy_revision INTEGER NOT NULL CHECK(typeof(policy_revision)='integer' AND policy_revision>=1),
 revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>=1),
 PRIMARY KEY(scope_id,principal_id)
);
CREATE TRIGGER evidence_append_scan_insert BEFORE INSERT ON evidence_append_scan_states BEGIN
 SELECT CASE WHEN NEW.revision<>1 OR EXISTS(SELECT 1 FROM evidence_append_scan_states WHERE scope_id=NEW.scope_id AND principal_id=NEW.principal_id)
 OR (SELECT workspace_id FROM scopes WHERE id=NEW.scope_id) IS NOT (SELECT workspace_id FROM principals WHERE id=NEW.principal_id)
 THEN RAISE(ABORT,'invalid evidence scan identity') END;
END;
CREATE TRIGGER evidence_append_scan_update BEFORE UPDATE ON evidence_append_scan_states BEGIN
 SELECT CASE WHEN NEW.scope_id<>OLD.scope_id OR NEW.principal_id<>OLD.principal_id OR NEW.revision<>OLD.revision+1
 THEN RAISE(ABORT,'evidence scan requires adjacent revision') END;
END;
CREATE TRIGGER evidence_append_scan_no_delete BEFORE DELETE ON evidence_append_scan_states BEGIN SELECT RAISE(ABORT,'retain evidence scan state'); END;
CREATE INDEX evidence_append_pending_events ON outbox(scope_id,sequence,aggregate_id)
 WHERE aggregate_type='coalescence_extension' AND event_type='assertion.coalescence_evidence_pending';

-- Native mutation observers generated against complete predecessor schema.
CREATE TRIGGER "read_mutation_track_evidence_append_scan_states_insert" AFTER INSERT ON "evidence_append_scan_states" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_append_scan_states','INSERT'); END;

CREATE TRIGGER "read_mutation_track_evidence_append_scan_states_update" AFTER UPDATE ON "evidence_append_scan_states" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_append_scan_states','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_evidence_append_scan_states_delete" AFTER DELETE ON "evidence_append_scan_states" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_append_scan_states','DELETE'); END;

CREATE TRIGGER "scope_mutation_track_evidence_append_scan_states_insert" AFTER INSERT ON "evidence_append_scan_states" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_append_scan_states_update" BEFORE UPDATE ON "evidence_append_scan_states" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_append_scan_states_delete" BEFORE DELETE ON "evidence_append_scan_states" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
