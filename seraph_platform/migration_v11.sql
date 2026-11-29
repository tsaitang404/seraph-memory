-- Stable skill identity, append-only drafts/releases and separate active release pointer.
CREATE TABLE skill_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), skill_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 state TEXT NOT NULL CHECK(state IN ('draft','published')), release_version TEXT,
 manifest_json TEXT NOT NULL, content_digest TEXT NOT NULL,
 source_revision INTEGER, principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL,
 reason TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,skill_id,revision), UNIQUE(scope_id,skill_id,release_version),
 FOREIGN KEY(scope_id,skill_id,source_revision) REFERENCES skill_revisions(scope_id,skill_id,revision),
 CHECK((state='draft' AND release_version IS NULL) OR (state='published' AND release_version IS NOT NULL))
);
CREATE TABLE skill_heads (
 scope_id TEXT NOT NULL, skill_id TEXT NOT NULL, revision INTEGER NOT NULL, published_revision INTEGER,
 PRIMARY KEY(scope_id,skill_id),
 FOREIGN KEY(scope_id,skill_id,revision) REFERENCES skill_revisions(scope_id,skill_id,revision),
 FOREIGN KEY(scope_id,skill_id,published_revision) REFERENCES skill_revisions(scope_id,skill_id,revision)
);
CREATE TRIGGER skill_revision_no_update BEFORE UPDATE ON skill_revisions BEGIN SELECT RAISE(ABORT,'immutable skill revision'); END;
CREATE TRIGGER skill_revision_no_delete BEFORE DELETE ON skill_revisions BEGIN SELECT RAISE(ABORT,'immutable skill revision'); END;
