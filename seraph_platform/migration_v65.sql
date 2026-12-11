-- Canonical identity history only; no merge command is enabled by this schema.
CREATE TABLE entity_redirect_revisions (
 source_id TEXT NOT NULL,scope_id TEXT NOT NULL,revision INTEGER NOT NULL CHECK(revision>0),
 target_id TEXT,state TEXT NOT NULL CHECK(state IN ('active','released')),
 reason TEXT NOT NULL,operation_id TEXT NOT NULL,created_at REAL NOT NULL,
 PRIMARY KEY(source_id,revision),UNIQUE(source_id,revision,scope_id),UNIQUE(scope_id,operation_id),
 CHECK((state='active' AND target_id IS NOT NULL AND source_id<>target_id) OR (state='released' AND target_id IS NULL)),
 FOREIGN KEY(source_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(target_id,scope_id) REFERENCES entities(id,scope_id)
);
CREATE TABLE entity_redirect_heads (
 source_id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,revision INTEGER NOT NULL,
 FOREIGN KEY(source_id,revision,scope_id) REFERENCES entity_redirect_revisions(source_id,revision,scope_id)
);
CREATE TRIGGER entity_redirect_revision_sequence BEFORE INSERT ON entity_redirect_revisions BEGIN
 SELECT CASE WHEN EXISTS (SELECT 1 FROM entity_redirect_revisions WHERE source_id=NEW.source_id AND revision=NEW.revision)
 OR NEW.revision<>COALESCE((SELECT revision+1 FROM entity_redirect_heads WHERE source_id=NEW.source_id),1)
 OR (NEW.revision=1 AND NEW.state<>'active')
 THEN RAISE(ABORT,'invalid redirect revision sequence') END;
END;
CREATE TRIGGER entity_redirect_no_update BEFORE UPDATE ON entity_redirect_revisions BEGIN SELECT RAISE(ABORT,'immutable redirect history'); END;
CREATE TRIGGER entity_redirect_no_delete BEFORE DELETE ON entity_redirect_revisions BEGIN SELECT RAISE(ABORT,'immutable redirect history'); END;
CREATE TRIGGER entity_redirect_head_no_delete BEFORE DELETE ON entity_redirect_heads BEGIN SELECT RAISE(ABORT,'retain redirect head'); END;
CREATE TRIGGER entity_redirect_head_insert BEFORE INSERT ON entity_redirect_heads BEGIN
 SELECT CASE WHEN NEW.revision<>1 OR EXISTS (SELECT 1 FROM entity_redirect_heads WHERE source_id=NEW.source_id) THEN RAISE(ABORT,'invalid initial redirect head') END;
 SELECT CASE WHEN EXISTS (
  WITH RECURSIVE chain(id) AS (
   SELECT target_id FROM entity_redirect_revisions WHERE source_id=NEW.source_id AND revision=NEW.revision AND state='active'
   UNION
   SELECT r.target_id FROM chain c JOIN entity_redirect_heads h ON h.source_id=c.id
    JOIN entity_redirect_revisions r ON r.source_id=h.source_id AND r.revision=h.revision
    WHERE r.state='active'
  ) SELECT 1 FROM chain WHERE id=NEW.source_id
 ) THEN RAISE(ABORT,'redirect cycle') END;
END;
CREATE TRIGGER entity_redirect_head_update BEFORE UPDATE ON entity_redirect_heads BEGIN
 SELECT CASE WHEN NEW.source_id<>OLD.source_id OR NEW.scope_id<>OLD.scope_id OR NEW.revision<>OLD.revision+1
 THEN RAISE(ABORT,'invalid redirect head transition') END;
 SELECT CASE WHEN EXISTS (
  WITH RECURSIVE chain(id) AS (
   SELECT target_id FROM entity_redirect_revisions WHERE source_id=NEW.source_id AND revision=NEW.revision AND state='active'
   UNION
   SELECT r.target_id FROM chain c JOIN entity_redirect_heads h ON h.source_id=c.id
    JOIN entity_redirect_revisions r ON r.source_id=h.source_id AND r.revision=h.revision
    WHERE r.state='active'
  ) SELECT 1 FROM chain WHERE id=NEW.source_id
 ) THEN RAISE(ABORT,'redirect cycle') END;
END;

-- Preserve complete ordinary-table mutation coverage for incremental reads.
CREATE TRIGGER "read_mutation_track_entity_redirect_heads_insert" AFTER INSERT ON "entity_redirect_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_redirect_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_entity_redirect_heads_update" AFTER UPDATE ON "entity_redirect_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_redirect_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_entity_redirect_heads_delete" AFTER DELETE ON "entity_redirect_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_redirect_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_entity_redirect_revisions_insert" AFTER INSERT ON "entity_redirect_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_redirect_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_entity_redirect_revisions_update" AFTER UPDATE ON "entity_redirect_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_redirect_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_entity_redirect_revisions_delete" AFTER DELETE ON "entity_redirect_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_redirect_revisions','DELETE'); END;
