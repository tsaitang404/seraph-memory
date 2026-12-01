-- Explicit owner-only lexical scheduling policy; no enablement or anchor creation.
CREATE TABLE lexical_policy_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), revision INTEGER NOT NULL CHECK(revision>0),
 policy_json TEXT NOT NULL CHECK(json_valid(policy_json)), principal_id TEXT NOT NULL REFERENCES principals(id),
 reason TEXT NOT NULL, operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,revision)
);
CREATE TABLE lexical_policy_heads (
 scope_id TEXT PRIMARY KEY REFERENCES scopes(id), revision INTEGER NOT NULL CHECK(revision>0),
 FOREIGN KEY(scope_id,revision) REFERENCES lexical_policy_revisions(scope_id,revision)
);
CREATE TABLE lexical_schedule_state (
 scope_id TEXT PRIMARY KEY REFERENCES scopes(id), last_enqueued_at REAL NOT NULL
);
CREATE TRIGGER lexical_policy_sequence BEFORE INSERT ON lexical_policy_revisions
WHEN NEW.revision!=coalesce((SELECT max(revision) FROM lexical_policy_revisions WHERE scope_id=NEW.scope_id),0)+1
BEGIN SELECT RAISE(ABORT,'noncontiguous lexical policy revision'); END;
CREATE TRIGGER lexical_policy_no_update BEFORE UPDATE ON lexical_policy_revisions
BEGIN SELECT RAISE(ABORT,'immutable lexical policy revision'); END;
CREATE TRIGGER lexical_policy_no_delete BEFORE DELETE ON lexical_policy_revisions
BEGIN SELECT RAISE(ABORT,'immutable lexical policy revision'); END;
