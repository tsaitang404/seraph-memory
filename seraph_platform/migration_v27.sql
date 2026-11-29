-- One explicit audited resolution of an immutable migration hold. Subsequent
-- identity/content edits remain separate revision-bound core commands.
CREATE TABLE migration_review_resolutions (
 batch_id TEXT NOT NULL, scope_id TEXT NOT NULL, review_id TEXT NOT NULL,
 disposition TEXT NOT NULL CHECK(disposition IN ('bind_entity','supplement','independent_entity','historical','retract')),
 record_digest TEXT NOT NULL, source_id TEXT, source_revision INTEGER,
 document_digest TEXT NOT NULL, reviewer TEXT NOT NULL, reason TEXT NOT NULL, evidence_json TEXT NOT NULL,
 operation_id TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL,
 PRIMARY KEY(batch_id,review_id),
 FOREIGN KEY(batch_id,review_id) REFERENCES migration_review_holds(batch_id,review_id),
 FOREIGN KEY(batch_id,scope_id) REFERENCES import_batches(id,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE TRIGGER immutable_migration_review_resolutions_update BEFORE UPDATE ON migration_review_resolutions
BEGIN
 SELECT RAISE(ABORT, 'immutable review resolution');
END;
CREATE TRIGGER immutable_migration_review_resolutions_delete BEFORE DELETE ON migration_review_resolutions
BEGIN
 SELECT RAISE(ABORT, 'immutable review resolution');
END;
