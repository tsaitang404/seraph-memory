-- Revisioned lifecycle on the existing adoption ID; original receipts stay intact.
CREATE TABLE coalescence_adoption_states (
 adoption_id TEXT NOT NULL,scope_id TEXT NOT NULL,revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>0),
 state TEXT NOT NULL CHECK(state IN ('active','paused')),semantic_digest TEXT,
 workspace_id TEXT NOT NULL REFERENCES workspaces(id),principal_id TEXT NOT NULL REFERENCES principals(id),operation_id TEXT NOT NULL CHECK(typeof(operation_id)='text' AND length(operation_id) BETWEEN 1 AND 200),
 reason TEXT NOT NULL CHECK(typeof(reason)='text' AND length(reason) BETWEEN 1 AND 2000),created_at REAL NOT NULL,
 PRIMARY KEY(adoption_id,revision),UNIQUE(adoption_id,scope_id,revision),UNIQUE(workspace_id,principal_id,operation_id),
 CHECK((state='active' AND typeof(semantic_digest)='text' AND length(semantic_digest)=64 AND semantic_digest NOT GLOB '*[^0-9a-f]*') OR (state='paused' AND semantic_digest IS NULL)),
 FOREIGN KEY(adoption_id,scope_id) REFERENCES coalescence_adoptions(id,scope_id),
 FOREIGN KEY(workspace_id,principal_id,operation_id) REFERENCES operations(workspace_id,principal_id,operation_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE coalescence_adoption_state_heads (
 adoption_id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,revision INTEGER NOT NULL,
 FOREIGN KEY(adoption_id,scope_id,revision) REFERENCES coalescence_adoption_states(adoption_id,scope_id,revision)
);
CREATE TRIGGER coalescence_adoption_states_insert BEFORE INSERT ON coalescence_adoption_states BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM coalescence_adoption_states WHERE adoption_id=NEW.adoption_id AND revision=NEW.revision)
 OR NEW.revision<>COALESCE((SELECT revision+1 FROM coalescence_adoption_state_heads WHERE adoption_id=NEW.adoption_id),1)
 OR NEW.workspace_id IS NOT (SELECT workspace_id FROM scopes WHERE id=NEW.scope_id)
 OR NEW.workspace_id IS NOT (SELECT workspace_id FROM principals WHERE id=NEW.principal_id)
 OR NEW.principal_id IS NOT (SELECT principal_id FROM coalescence_adoptions WHERE id=NEW.adoption_id)
 THEN RAISE(ABORT,'invalid adoption lifecycle revision') END;
END;
CREATE TRIGGER coalescence_adoption_states_no_update BEFORE UPDATE ON coalescence_adoption_states BEGIN SELECT RAISE(ABORT,'immutable adoption lifecycle'); END;
CREATE TRIGGER coalescence_adoption_states_no_delete BEFORE DELETE ON coalescence_adoption_states BEGIN SELECT RAISE(ABORT,'immutable adoption lifecycle'); END;
CREATE TRIGGER coalescence_adoption_state_head_insert BEFORE INSERT ON coalescence_adoption_state_heads BEGIN
 SELECT CASE WHEN NEW.revision<>1 OR EXISTS(SELECT 1 FROM coalescence_adoption_state_heads WHERE adoption_id=NEW.adoption_id) THEN RAISE(ABORT,'invalid initial adoption lifecycle head') END;
END;
CREATE TRIGGER coalescence_adoption_state_head_update BEFORE UPDATE ON coalescence_adoption_state_heads BEGIN
 SELECT CASE WHEN NEW.adoption_id<>OLD.adoption_id OR NEW.scope_id<>OLD.scope_id OR NEW.revision<>OLD.revision+1 THEN RAISE(ABORT,'invalid adoption lifecycle head transition') END;
END;
CREATE TRIGGER coalescence_adoption_state_head_no_delete BEFORE DELETE ON coalescence_adoption_state_heads BEGIN SELECT RAISE(ABORT,'retain adoption lifecycle head'); END;

-- Keep global and scoped mutation fences complete.
CREATE TRIGGER "read_mutation_track_coalescence_adoption_states_insert" AFTER INSERT ON "coalescence_adoption_states" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoption_states','INSERT'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoption_states_update" AFTER UPDATE ON "coalescence_adoption_states" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoption_states','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoption_states_delete" AFTER DELETE ON "coalescence_adoption_states" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoption_states','DELETE'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoption_state_heads_insert" AFTER INSERT ON "coalescence_adoption_state_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoption_state_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoption_state_heads_update" AFTER UPDATE ON "coalescence_adoption_state_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoption_state_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_coalescence_adoption_state_heads_delete" AFTER DELETE ON "coalescence_adoption_state_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('coalescence_adoption_state_heads','DELETE'); END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoption_state_heads_insert" AFTER INSERT ON "coalescence_adoption_state_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoption_state_heads_update" BEFORE UPDATE ON "coalescence_adoption_state_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoption_state_heads_delete" BEFORE DELETE ON "coalescence_adoption_state_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoption_states_insert" AFTER INSERT ON "coalescence_adoption_states" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoption_states_update" BEFORE UPDATE ON "coalescence_adoption_states" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_coalescence_adoption_states_delete" BEFORE DELETE ON "coalescence_adoption_states" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
