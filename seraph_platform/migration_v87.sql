-- Immutable native coalescence routing intent; not L3 acceptance.
CREATE TABLE coalescence_adoptions (
 id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,canonical_id TEXT NOT NULL,canonical_revision INTEGER NOT NULL CHECK(typeof(canonical_revision)='integer' AND canonical_revision>0),
 workspace_id TEXT NOT NULL REFERENCES workspaces(id),principal_id TEXT NOT NULL REFERENCES principals(id),operation_id TEXT NOT NULL,
 candidate_operation_id TEXT NOT NULL,semantic_digest TEXT NOT NULL CHECK(length(semantic_digest)=64 AND semantic_digest NOT GLOB '*[^0-9a-f]*'),
 member_count INTEGER NOT NULL CHECK(typeof(member_count)='integer' AND member_count BETWEEN 2 AND 100),members_digest TEXT NOT NULL CHECK(length(members_digest)=64 AND members_digest NOT GLOB '*[^0-9a-f]*'),
 reason TEXT NOT NULL CHECK(length(reason) BETWEEN 1 AND 2000),created_at REAL NOT NULL,
 UNIQUE(id,scope_id),UNIQUE(scope_id,canonical_id,canonical_revision),UNIQUE(workspace_id,principal_id,operation_id),
 FOREIGN KEY(canonical_id,canonical_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(workspace_id,principal_id,operation_id) REFERENCES operations(workspace_id,principal_id,operation_id) DEFERRABLE INITIALLY DEFERRED,
 FOREIGN KEY(workspace_id,principal_id,candidate_operation_id) REFERENCES operations(workspace_id,principal_id,operation_id)
);
CREATE TABLE coalescence_adoption_members (
 adoption_id TEXT NOT NULL,scope_id TEXT NOT NULL,assertion_id TEXT NOT NULL,assertion_revision INTEGER NOT NULL,
 PRIMARY KEY(adoption_id,assertion_id),
 FOREIGN KEY(adoption_id,scope_id) REFERENCES coalescence_adoptions(id,scope_id),
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id)
);
CREATE INDEX coalescence_adoption_member_lookup ON coalescence_adoption_members(scope_id,assertion_id,assertion_revision,adoption_id);
CREATE TRIGGER coalescence_adoptions_insert BEFORE INSERT ON coalescence_adoptions BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM coalescence_adoptions WHERE id=NEW.id OR (scope_id=NEW.scope_id AND canonical_id=NEW.canonical_id AND canonical_revision=NEW.canonical_revision))
 OR NEW.workspace_id IS NOT (SELECT workspace_id FROM scopes WHERE id=NEW.scope_id)
 OR NEW.workspace_id IS NOT (SELECT workspace_id FROM principals WHERE id=NEW.principal_id)
 THEN RAISE(ABORT,'invalid coalescence adoption') END;
END;
CREATE TRIGGER coalescence_adoption_members_insert BEFORE INSERT ON coalescence_adoption_members BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM coalescence_adoption_members WHERE adoption_id=NEW.adoption_id AND assertion_id=NEW.assertion_id)
 OR (SELECT count(*) FROM coalescence_adoption_members WHERE adoption_id=NEW.adoption_id)>=(SELECT member_count FROM coalescence_adoptions WHERE id=NEW.adoption_id)
 THEN RAISE(ABORT,'invalid coalescence adoption member') END;
END;
CREATE TRIGGER coalescence_adoptions_no_update BEFORE UPDATE ON coalescence_adoptions BEGIN SELECT RAISE(ABORT,'immutable coalescence adoption'); END;
CREATE TRIGGER coalescence_adoptions_no_delete BEFORE DELETE ON coalescence_adoptions BEGIN SELECT RAISE(ABORT,'immutable coalescence adoption'); END;
CREATE TRIGGER coalescence_adoption_members_no_update BEFORE UPDATE ON coalescence_adoption_members BEGIN SELECT RAISE(ABORT,'immutable coalescence adoption member'); END;
CREATE TRIGGER coalescence_adoption_members_no_delete BEFORE DELETE ON coalescence_adoption_members BEGIN SELECT RAISE(ABORT,'immutable coalescence adoption member'); END;

-- Native global and scope read fences.
CREATE TRIGGER "read_mutation_track_coalescence_adoptions_insert" AFTER INSERT ON "coalescence_adoptions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoptions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoptions_update" AFTER UPDATE ON "coalescence_adoptions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoptions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoptions_delete" AFTER DELETE ON "coalescence_adoptions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoptions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoption_members_insert" AFTER INSERT ON "coalescence_adoption_members" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoption_members','INSERT'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoption_members_update" AFTER UPDATE ON "coalescence_adoption_members" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoption_members','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoption_members_delete" AFTER DELETE ON "coalescence_adoption_members" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoption_members','DELETE'); END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoption_members_insert" AFTER INSERT ON "coalescence_adoption_members" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoption_members_update" BEFORE UPDATE ON "coalescence_adoption_members" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoption_members_delete" BEFORE DELETE ON "coalescence_adoption_members" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoptions_insert" AFTER INSERT ON "coalescence_adoptions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoptions_update" BEFORE UPDATE ON "coalescence_adoptions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoptions_delete" BEFORE DELETE ON "coalescence_adoptions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
