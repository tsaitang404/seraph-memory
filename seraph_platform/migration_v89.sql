-- Pending source extensions reuse a canonical knowledge ID, never support votes.
CREATE TABLE coalescence_evidence_extensions (
 id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,adoption_id TEXT NOT NULL,
 assertion_id TEXT NOT NULL,assertion_revision INTEGER NOT NULL,
 source_id TEXT NOT NULL,source_revision INTEGER NOT NULL,
 body_digest TEXT NOT NULL CHECK(typeof(body_digest)='text' AND length(body_digest)=64 AND body_digest NOT GLOB '*[^0-9a-f]*'),
 request_json TEXT NOT NULL CHECK(typeof(request_json)='text' AND length(CAST(request_json AS BLOB))<=262144 AND json_valid(request_json)),
 plan_json TEXT NOT NULL CHECK(typeof(plan_json)='text' AND length(CAST(plan_json AS BLOB))<=262144 AND json_valid(plan_json)),
 workspace_id TEXT NOT NULL REFERENCES workspaces(id),principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL CHECK(typeof(operation_id)='text' AND length(operation_id) BETWEEN 1 AND 200),
 reason TEXT NOT NULL CHECK(typeof(reason)='text' AND length(reason) BETWEEN 1 AND 2000),created_at REAL NOT NULL,
 UNIQUE(scope_id,assertion_id,assertion_revision,source_id,source_revision),
 FOREIGN KEY(adoption_id,scope_id) REFERENCES coalescence_adoptions(id,scope_id),
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id),
 FOREIGN KEY(workspace_id,principal_id,operation_id) REFERENCES operations(workspace_id,principal_id,operation_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX coalescence_extensions_scope_lookup ON coalescence_evidence_extensions(scope_id,id);
CREATE TRIGGER coalescence_extensions_insert BEFORE INSERT ON coalescence_evidence_extensions BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM coalescence_evidence_extensions WHERE id=NEW.id OR (scope_id=NEW.scope_id AND assertion_id=NEW.assertion_id AND assertion_revision=NEW.assertion_revision AND source_id=NEW.source_id AND source_revision=NEW.source_revision))
 OR NEW.workspace_id IS NOT (SELECT workspace_id FROM scopes WHERE id=NEW.scope_id)
 OR NEW.workspace_id IS NOT (SELECT workspace_id FROM principals WHERE id=NEW.principal_id)
 OR NEW.assertion_id IS NOT (SELECT canonical_id FROM coalescence_adoptions WHERE id=NEW.adoption_id AND scope_id=NEW.scope_id)
 OR NEW.assertion_revision IS NOT (SELECT canonical_revision FROM coalescence_adoptions WHERE id=NEW.adoption_id AND scope_id=NEW.scope_id)
 THEN RAISE(ABORT,'invalid pending coalescence extension') END;
END;
CREATE TRIGGER coalescence_extensions_no_update BEFORE UPDATE ON coalescence_evidence_extensions BEGIN SELECT RAISE(ABORT,'immutable pending coalescence extension'); END;
CREATE TRIGGER coalescence_extensions_no_delete BEFORE DELETE ON coalescence_evidence_extensions BEGIN SELECT RAISE(ABORT,'retain pending coalescence extension'); END;

-- Native mutation observers.
CREATE TRIGGER "read_mutation_track_coalescence_evidence_extensions_insert" AFTER INSERT ON "coalescence_evidence_extensions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_evidence_extensions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_coalescence_evidence_extensions_update" AFTER UPDATE ON "coalescence_evidence_extensions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_evidence_extensions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_coalescence_evidence_extensions_delete" AFTER DELETE ON "coalescence_evidence_extensions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_evidence_extensions','DELETE'); END;

CREATE TRIGGER "scope_mutation_track_coalescence_evidence_extensions_insert" AFTER INSERT ON "coalescence_evidence_extensions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_evidence_extensions_update" BEFORE UPDATE ON "coalescence_evidence_extensions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_evidence_extensions_delete" BEFORE DELETE ON "coalescence_evidence_extensions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
