-- Controlled parent rebuild: preserve every existing review and head.
CREATE TABLE review_revisions_candidate (
 assertion_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 assertion_revision INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('needs_review','verified','rejected','unassessed')),
 confidence REAL CHECK(confidence BETWEEN 0 AND 1), reason TEXT NOT NULL, evidence_json TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(assertion_id,revision), UNIQUE(assertion_id,revision,scope_id),
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 CHECK(status!='verified' OR confidence IS NOT NULL),
 CHECK(status!='unassessed' OR (confidence IS NULL AND evidence_json='[]'))
);
INSERT INTO review_revisions_candidate SELECT * FROM review_revisions;
DROP TABLE review_revisions;
ALTER TABLE review_revisions_candidate RENAME TO review_revisions;
CREATE TRIGGER review_no_update BEFORE UPDATE ON review_revisions BEGIN SELECT RAISE(ABORT,'immutable review'); END;
CREATE TRIGGER review_no_delete BEFORE DELETE ON review_revisions BEGIN SELECT RAISE(ABORT,'immutable review'); END;
CREATE TRIGGER "read_mutation_track_review_revisions_insert" AFTER INSERT ON "review_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('review_revisions','INSERT'); END;
CREATE TRIGGER "read_mutation_track_review_revisions_update" AFTER UPDATE ON "review_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('review_revisions','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_review_revisions_delete" AFTER DELETE ON "review_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('review_revisions','DELETE'); END;
CREATE INDEX review_assertion_revision ON review_revisions(assertion_id,assertion_revision,revision);
