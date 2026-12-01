-- Caller-owned automatic refresh preferences, separate from shared knowledge and model configuration.
CREATE TABLE resident_policy_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 revision INTEGER NOT NULL CHECK(revision>0), policy_json TEXT NOT NULL CHECK(json_valid(policy_json)),
 reason TEXT NOT NULL, operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,principal_id,revision)
);
CREATE TABLE resident_policy_heads (
 scope_id TEXT NOT NULL REFERENCES scopes(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 revision INTEGER NOT NULL CHECK(revision>0), PRIMARY KEY(scope_id,principal_id),
 FOREIGN KEY(scope_id,principal_id,revision) REFERENCES resident_policy_revisions(scope_id,principal_id,revision) DEFERRABLE INITIALLY DEFERRED
);
CREATE TRIGGER resident_policy_sequence BEFORE INSERT ON resident_policy_revisions
WHEN NEW.revision!=coalesce((SELECT max(revision) FROM resident_policy_revisions
 WHERE scope_id=NEW.scope_id AND principal_id=NEW.principal_id),0)+1
BEGIN SELECT RAISE(ABORT,'noncontiguous resident policy revision'); END;
CREATE TRIGGER resident_policy_no_update BEFORE UPDATE ON resident_policy_revisions
BEGIN SELECT RAISE(ABORT,'immutable resident policy revision'); END;
CREATE TRIGGER resident_policy_no_delete BEFORE DELETE ON resident_policy_revisions
BEGIN SELECT RAISE(ABORT,'immutable resident policy revision'); END;
