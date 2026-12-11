-- Canonical knowledge association metadata only. No evidence/approval adoption.
CREATE TABLE assertion_identity_link_revisions (
 source_id TEXT NOT NULL,scope_id TEXT NOT NULL,revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>0),
 target_id TEXT,state TEXT NOT NULL CHECK(state IN ('active','released')),
 source_assertion_revision INTEGER NOT NULL CHECK(typeof(source_assertion_revision)='integer' AND source_assertion_revision>0),target_assertion_revision INTEGER,
 identity_digest TEXT,workspace_id TEXT NOT NULL REFERENCES workspaces(id),principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL,reason TEXT NOT NULL CHECK(typeof(reason)='text' AND length(reason) BETWEEN 1 AND 2000),created_at REAL NOT NULL,
 PRIMARY KEY(source_id,revision),UNIQUE(source_id,revision,scope_id),UNIQUE(workspace_id,principal_id,operation_id),
 CHECK((state='active' AND target_id IS NOT NULL AND source_id<>target_id AND target_assertion_revision IS NOT NULL AND typeof(target_assertion_revision)='integer' AND target_assertion_revision>0 AND identity_digest IS NOT NULL AND typeof(identity_digest)='text' AND length(identity_digest)=64 AND identity_digest NOT GLOB '*[^0-9a-f]*') OR (state='released' AND target_id IS NULL AND target_assertion_revision IS NULL AND identity_digest IS NULL)),
 FOREIGN KEY(source_id,source_assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(target_id,target_assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(workspace_id,principal_id,operation_id) REFERENCES operations(workspace_id,principal_id,operation_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE assertion_identity_link_heads (
 source_id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,revision INTEGER NOT NULL,
 FOREIGN KEY(source_id,revision,scope_id) REFERENCES assertion_identity_link_revisions(source_id,revision,scope_id)
);
CREATE INDEX assertion_identity_link_targets ON assertion_identity_link_revisions(scope_id,target_id,source_id,revision);
CREATE TRIGGER assertion_identity_link_sequence BEFORE INSERT ON assertion_identity_link_revisions BEGIN
 SELECT CASE WHEN NEW.revision<>COALESCE((SELECT revision+1 FROM assertion_identity_link_heads WHERE source_id=NEW.source_id),1)
 OR (NEW.revision=1 AND NEW.state<>'active')
 OR NEW.workspace_id IS NOT (SELECT workspace_id FROM scopes WHERE id=NEW.scope_id)
 OR NEW.workspace_id IS NOT (SELECT workspace_id FROM principals WHERE id=NEW.principal_id)
 THEN RAISE(ABORT,'invalid assertion identity history') END;
END;
CREATE TRIGGER assertion_identity_link_no_update BEFORE UPDATE ON assertion_identity_link_revisions BEGIN SELECT RAISE(ABORT,'immutable assertion identity history'); END;
CREATE TRIGGER assertion_identity_link_no_delete BEFORE DELETE ON assertion_identity_link_revisions BEGIN SELECT RAISE(ABORT,'immutable assertion identity history'); END;
CREATE TRIGGER assertion_identity_link_head_no_delete BEFORE DELETE ON assertion_identity_link_heads BEGIN SELECT RAISE(ABORT,'retain assertion identity head'); END;
CREATE TRIGGER assertion_identity_link_head_insert BEFORE INSERT ON assertion_identity_link_heads BEGIN
 SELECT CASE WHEN NEW.revision<>1 OR EXISTS(SELECT 1 FROM assertion_identity_link_heads WHERE source_id=NEW.source_id) THEN RAISE(ABORT,'invalid initial assertion identity head') END;
 SELECT CASE WHEN EXISTS (
  WITH RECURSIVE chain(id) AS (
   SELECT target_id FROM assertion_identity_link_revisions WHERE source_id=NEW.source_id AND revision=NEW.revision AND state='active'
   UNION SELECT r.target_id FROM chain c JOIN assertion_identity_link_heads h ON h.source_id=c.id
    JOIN assertion_identity_link_revisions r ON r.source_id=h.source_id AND r.revision=h.revision WHERE r.state='active'
  ) SELECT 1 FROM chain WHERE id=NEW.source_id
 ) THEN RAISE(ABORT,'assertion identity cycle') END;
END;
CREATE TRIGGER assertion_identity_link_head_update BEFORE UPDATE ON assertion_identity_link_heads BEGIN
 SELECT CASE WHEN NEW.source_id<>OLD.source_id OR NEW.scope_id<>OLD.scope_id OR NEW.revision<>OLD.revision+1 THEN RAISE(ABORT,'invalid assertion identity head transition') END;
 SELECT CASE WHEN EXISTS (
  WITH RECURSIVE chain(id) AS (
   SELECT target_id FROM assertion_identity_link_revisions WHERE source_id=NEW.source_id AND revision=NEW.revision AND state='active'
   UNION SELECT r.target_id FROM chain c JOIN assertion_identity_link_heads h ON h.source_id=c.id
    JOIN assertion_identity_link_revisions r ON r.source_id=h.source_id AND r.revision=h.revision WHERE r.state='active'
  ) SELECT 1 FROM chain WHERE id=NEW.source_id
 ) THEN RAISE(ABORT,'assertion identity cycle') END;
END;

-- Keep native global and per-scope read fences complete.
CREATE TRIGGER "read_mutation_track_assertion_identity_link_heads_insert" AFTER INSERT ON "assertion_identity_link_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_identity_link_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_assertion_identity_link_heads_update" AFTER UPDATE ON "assertion_identity_link_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_identity_link_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_assertion_identity_link_heads_delete" AFTER DELETE ON "assertion_identity_link_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_identity_link_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_assertion_identity_link_revisions_insert" AFTER INSERT ON "assertion_identity_link_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_identity_link_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_assertion_identity_link_revisions_update" AFTER UPDATE ON "assertion_identity_link_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_identity_link_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_assertion_identity_link_revisions_delete" AFTER DELETE ON "assertion_identity_link_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_identity_link_revisions','DELETE'); END;

CREATE TRIGGER "scope_mutation_track_assertion_identity_link_heads_insert" AFTER INSERT ON "assertion_identity_link_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_identity_link_heads_update" BEFORE UPDATE ON "assertion_identity_link_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_identity_link_heads_delete" BEFORE DELETE ON "assertion_identity_link_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_identity_link_revisions_insert" AFTER INSERT ON "assertion_identity_link_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_identity_link_revisions_update" BEFORE UPDATE ON "assertion_identity_link_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_identity_link_revisions_delete" BEFORE DELETE ON "assertion_identity_link_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
