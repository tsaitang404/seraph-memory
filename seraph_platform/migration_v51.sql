-- Caller-owned fixed context references; never a second knowledge store.
CREATE TABLE context_pin_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 revision INTEGER NOT NULL CHECK(revision>0), references_json TEXT NOT NULL CHECK(json_valid(references_json)),
 reason TEXT NOT NULL, operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,principal_id,revision)
);
CREATE TABLE context_pin_heads (
 scope_id TEXT NOT NULL REFERENCES scopes(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 revision INTEGER NOT NULL CHECK(revision>0), PRIMARY KEY(scope_id,principal_id),
 FOREIGN KEY(scope_id,principal_id,revision) REFERENCES context_pin_revisions(scope_id,principal_id,revision) DEFERRABLE INITIALLY DEFERRED
);
CREATE TRIGGER context_pin_revision_sequence BEFORE INSERT ON context_pin_revisions
WHEN NEW.revision!=coalesce((SELECT max(revision) FROM context_pin_revisions
 WHERE scope_id=NEW.scope_id AND principal_id=NEW.principal_id),0)+1
BEGIN SELECT RAISE(ABORT,'noncontiguous context pin revision'); END;
CREATE TRIGGER context_pin_revision_no_update BEFORE UPDATE ON context_pin_revisions
BEGIN SELECT RAISE(ABORT,'immutable context pin revision'); END;
CREATE TRIGGER context_pin_revision_no_delete BEFORE DELETE ON context_pin_revisions
BEGIN SELECT RAISE(ABORT,'immutable context pin revision'); END;
