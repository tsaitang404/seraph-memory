-- Immutable Git object inclusion receipts; repository identity is not attested.
CREATE TABLE skill_git_links (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), skill_id TEXT NOT NULL,
 skill_revision INTEGER NOT NULL, repository_label TEXT NOT NULL, algorithm TEXT NOT NULL,
 commit_id TEXT NOT NULL, path TEXT NOT NULL, blob_id TEXT NOT NULL, proof_digest TEXT NOT NULL,
 direction TEXT NOT NULL CHECK(direction IN ('import','release')), principal_id TEXT NOT NULL REFERENCES principals(id),
 reason TEXT NOT NULL, created_at REAL NOT NULL,
 FOREIGN KEY(scope_id,skill_id,skill_revision) REFERENCES skill_revisions(scope_id,skill_id,revision),
 UNIQUE(scope_id,repository_label,commit_id,path,direction)
);
CREATE TRIGGER immutable_skill_git_update BEFORE UPDATE ON skill_git_links BEGIN SELECT RAISE(ABORT,'immutable Skill Git receipt'); END;
CREATE TRIGGER immutable_skill_git_delete BEFORE DELETE ON skill_git_links BEGIN SELECT RAISE(ABORT,'immutable Skill Git receipt'); END;
