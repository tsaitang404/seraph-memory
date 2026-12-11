-- Revision-bound endpoint meaning. These records do not grant split execution.
CREATE TABLE assertion_interpretations (
 scope_id TEXT NOT NULL, assertion_id TEXT NOT NULL, assertion_revision INTEGER NOT NULL,
 field TEXT NOT NULL CHECK(field IN ('subject_id','object_entity_id')),
 stored_entity_id TEXT NOT NULL, retained_entity_id TEXT NOT NULL,
 body_fingerprint TEXT NOT NULL, basis_digest TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL,
 PRIMARY KEY(scope_id,assertion_id,assertion_revision,field),
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(stored_entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(retained_entity_id,scope_id) REFERENCES entities(id,scope_id)
);
CREATE TRIGGER assertion_interpretation_context BEFORE INSERT ON assertion_interpretations
WHEN NOT EXISTS(SELECT 1 FROM assertion_revisions r WHERE r.scope_id=NEW.scope_id AND r.assertion_id=NEW.assertion_id AND r.revision=NEW.assertion_revision
 AND json_extract(r.body_json,'$.'||NEW.field)=NEW.stored_entity_id)
 OR NOT EXISTS(SELECT 1 FROM principals p JOIN scopes s ON s.workspace_id=p.workspace_id WHERE p.id=NEW.principal_id AND s.id=NEW.scope_id)
BEGIN SELECT RAISE(ABORT,'invalid interpretation context'); END;
CREATE TRIGGER assertion_interpretation_no_update BEFORE UPDATE ON assertion_interpretations
BEGIN SELECT RAISE(ABORT,'immutable assertion interpretation'); END;
CREATE TRIGGER assertion_interpretation_no_delete BEFORE DELETE ON assertion_interpretations
BEGIN SELECT RAISE(ABORT,'immutable assertion interpretation'); END;
CREATE TRIGGER "read_mutation_track_assertion_interpretations_insert" AFTER INSERT ON "assertion_interpretations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_interpretations','INSERT'); END;
CREATE TRIGGER "read_mutation_track_assertion_interpretations_update" AFTER UPDATE ON "assertion_interpretations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_interpretations','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_assertion_interpretations_delete" AFTER DELETE ON "assertion_interpretations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_interpretations','DELETE'); END;
