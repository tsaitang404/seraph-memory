-- Record new extraction executions only. Existing decisions are not backfilled.
CREATE TABLE evidence_producer_bindings (
 contribution_id TEXT NOT NULL PRIMARY KEY REFERENCES evidence_contributions(id),
 scope_id TEXT NOT NULL REFERENCES scopes(id), job_id TEXT NOT NULL REFERENCES jobs(id),
 ordinal INTEGER NOT NULL CHECK(ordinal>=0 AND ordinal<100),
 kind TEXT NOT NULL CHECK(kind IN ('extraction.auto','extraction.review_link')),
 decision_revision INTEGER NOT NULL,
 created_at REAL NOT NULL,
 UNIQUE(scope_id,job_id,ordinal,kind,decision_revision),
 CHECK((kind='extraction.auto' AND decision_revision=0) OR (kind='extraction.review_link' AND decision_revision>0))
);
CREATE TRIGGER evidence_producers_valid_context BEFORE INSERT ON evidence_producer_bindings
WHEN NOT EXISTS(SELECT 1 FROM evidence_contributions c JOIN jobs j ON j.id=NEW.job_id
 WHERE c.id=NEW.contribution_id AND c.scope_id=NEW.scope_id AND c.origin_kind='assertion.create'
 AND j.scope_id=NEW.scope_id AND j.kind='knowledge.extract')
BEGIN SELECT RAISE(ABORT,'invalid evidence producer context'); END;
CREATE TRIGGER evidence_producers_no_update BEFORE UPDATE ON evidence_producer_bindings
BEGIN SELECT RAISE(ABORT,'immutable evidence producer'); END;
CREATE TRIGGER evidence_producers_no_delete BEFORE DELETE ON evidence_producer_bindings
BEGIN SELECT RAISE(ABORT,'immutable evidence producer'); END;
