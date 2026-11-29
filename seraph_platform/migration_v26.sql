-- Explicit deferred-review holds; never rewrite imported evidence or identity.
CREATE TABLE migration_review_holds (
 batch_id TEXT NOT NULL, scope_id TEXT NOT NULL, review_id TEXT NOT NULL,
 ledger_kind TEXT NOT NULL, legacy_id TEXT NOT NULL, ledger_ordinal INTEGER NOT NULL,
 record_digest TEXT NOT NULL, source_id TEXT,
 report_digest TEXT NOT NULL, reviewer TEXT NOT NULL, reason TEXT NOT NULL, evidence_ref TEXT NOT NULL,
 operation_id TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL,
 PRIMARY KEY(batch_id,review_id),
 FOREIGN KEY(batch_id,scope_id) REFERENCES import_batches(id,scope_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE INDEX migration_hold_source ON migration_review_holds(scope_id,source_id);
CREATE TRIGGER immutable_migration_review_holds_update BEFORE UPDATE ON migration_review_holds
BEGIN
 SELECT RAISE(ABORT, 'immutable review hold');
END;
CREATE TRIGGER immutable_migration_review_holds_delete BEFORE DELETE ON migration_review_holds
BEGIN
 SELECT RAISE(ABORT, 'immutable review hold');
END;
