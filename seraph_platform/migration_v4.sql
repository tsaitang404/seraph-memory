-- Revision-scoped feedback and privileged review; no model probability implied.
CREATE TABLE knowledge_feedback (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, assertion_id TEXT NOT NULL, assertion_revision INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('wrong','uncertain','helpful')), reason TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id)
);
CREATE TABLE review_revisions (
 assertion_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 assertion_revision INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('needs_review','verified','rejected')),
 confidence REAL CHECK(confidence BETWEEN 0 AND 1), reason TEXT NOT NULL, evidence_json TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(assertion_id,revision), UNIQUE(assertion_id,revision,scope_id),
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 CHECK(status!='verified' OR confidence IS NOT NULL)
);
CREATE TABLE review_heads (
 assertion_id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, revision INTEGER NOT NULL,
 FOREIGN KEY(assertion_id,revision,scope_id) REFERENCES review_revisions(assertion_id,revision,scope_id)
);
CREATE TRIGGER feedback_no_update BEFORE UPDATE ON knowledge_feedback BEGIN SELECT RAISE(ABORT,'immutable feedback'); END;
CREATE TRIGGER feedback_no_delete BEFORE DELETE ON knowledge_feedback BEGIN SELECT RAISE(ABORT,'immutable feedback'); END;
CREATE TRIGGER review_no_update BEFORE UPDATE ON review_revisions BEGIN SELECT RAISE(ABORT,'immutable review'); END;
CREATE TRIGGER review_no_delete BEFORE DELETE ON review_revisions BEGIN SELECT RAISE(ABORT,'immutable review'); END;
