-- Explicit recovery barrier for an operator-pinned complete stop catalog.
CREATE TABLE forgetting_recovery_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id),revision INTEGER NOT NULL CHECK(revision>0),
 state TEXT NOT NULL CHECK(state IN ('armed','released')),frozen_revision INTEGER NOT NULL CHECK(frozen_revision>0),
 manifest_digest TEXT NOT NULL,manifest_json TEXT NOT NULL,proof_json TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id),reason TEXT NOT NULL,operation_id TEXT NOT NULL,created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,revision)
);
CREATE TABLE forgetting_recovery_heads (
 scope_id TEXT PRIMARY KEY REFERENCES scopes(id),revision INTEGER NOT NULL,
 FOREIGN KEY(scope_id,revision) REFERENCES forgetting_recovery_revisions(scope_id,revision)
);
CREATE TRIGGER forgetting_recovery_no_update BEFORE UPDATE ON forgetting_recovery_revisions BEGIN SELECT RAISE(ABORT,'immutable recovery barrier'); END;
CREATE TRIGGER forgetting_recovery_no_delete BEFORE DELETE ON forgetting_recovery_revisions BEGIN SELECT RAISE(ABORT,'immutable recovery barrier'); END;
