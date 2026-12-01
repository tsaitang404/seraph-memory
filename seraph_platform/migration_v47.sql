-- Explicit scoped predicate cardinality; no inferred single-value semantics.
CREATE TABLE predicate_policy_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id),revision INTEGER NOT NULL CHECK(revision>0),
 policy_json TEXT NOT NULL,principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL,reason TEXT NOT NULL,created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,revision)
);
CREATE TABLE predicate_policy_heads (
 scope_id TEXT PRIMARY KEY REFERENCES scopes(id),revision INTEGER NOT NULL,
 FOREIGN KEY(scope_id,revision) REFERENCES predicate_policy_revisions(scope_id,revision)
);
CREATE TRIGGER predicate_policy_no_update BEFORE UPDATE ON predicate_policy_revisions BEGIN SELECT RAISE(ABORT,'immutable predicate policy'); END;
CREATE TRIGGER predicate_policy_no_delete BEFORE DELETE ON predicate_policy_revisions BEGIN SELECT RAISE(ABORT,'immutable predicate policy'); END;
