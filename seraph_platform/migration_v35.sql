-- Stable publication identities and native-only task, attempt and confirmation receipts.
CREATE TABLE git_publications (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 repository_json TEXT NOT NULL, base_observation_job_id TEXT NOT NULL REFERENCES git_repository_observations(job_id),
 base_commit TEXT NOT NULL, skill_id TEXT NOT NULL, skill_revision INTEGER NOT NULL, document_json TEXT NOT NULL,
 requested_at INTEGER NOT NULL, reason TEXT NOT NULL,
 FOREIGN KEY(scope_id,skill_id,skill_revision) REFERENCES skill_revisions(scope_id,skill_id,revision)
);
CREATE TABLE git_publication_tasks (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), publication_id TEXT NOT NULL REFERENCES git_publications(id),
 kind TEXT NOT NULL CHECK(kind IN ('prepare','push','observe')), configuration_revision INTEGER NOT NULL,
 approval_revision INTEGER, target_attempt_id TEXT REFERENCES git_publication_attempts(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 payload_digest TEXT NOT NULL, reason TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE git_publication_preparations (
 publication_id TEXT PRIMARY KEY REFERENCES git_publications(id), proposal_json TEXT NOT NULL, proposal_digest TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), prepared_at REAL NOT NULL
);
CREATE TABLE git_publication_approvals (
 publication_id TEXT NOT NULL REFERENCES git_publications(id), revision INTEGER NOT NULL,
 task_job_id TEXT NOT NULL UNIQUE REFERENCES git_publication_tasks(job_id), configuration_revision INTEGER NOT NULL,
 plan_digest TEXT NOT NULL, proposal_digest TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), reason TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(publication_id,revision)
);
CREATE TABLE git_publication_attempts (
 id TEXT PRIMARY KEY, publication_id TEXT NOT NULL REFERENCES git_publications(id),
 task_job_id TEXT NOT NULL REFERENCES git_publication_tasks(job_id), fencing_token INTEGER NOT NULL,
 commit_id TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), issued_at REAL NOT NULL,
 UNIQUE(task_job_id,fencing_token)
);
CREATE TABLE git_publication_attempt_results (
 attempt_id TEXT PRIMARY KEY REFERENCES git_publication_attempts(id), state TEXT NOT NULL CHECK(state IN ('confirmed','unknown','rejected')),
 error_code TEXT, observed_tip TEXT, principal_id TEXT NOT NULL REFERENCES principals(id), recorded_at REAL NOT NULL
);
CREATE TABLE git_publication_check_results (
 job_id TEXT PRIMARY KEY REFERENCES git_publication_tasks(job_id), state TEXT NOT NULL CHECK(state IN ('confirmed','not_applied','conflict')),
 observed_tip TEXT NOT NULL, proof_json TEXT, principal_id TEXT NOT NULL REFERENCES principals(id), observed_at REAL NOT NULL
);
CREATE TABLE git_publication_confirmations (
 publication_id TEXT PRIMARY KEY REFERENCES git_publications(id), scope_id TEXT NOT NULL REFERENCES scopes(id),
 repository_label TEXT NOT NULL, endpoint TEXT NOT NULL, branch TEXT NOT NULL, configuration_revision INTEGER NOT NULL,
 commit_id TEXT NOT NULL, observed_tip TEXT NOT NULL, proof_json TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), confirmed_at REAL NOT NULL
);
CREATE TABLE skill_git_publication_links (
 link_id TEXT PRIMARY KEY REFERENCES skill_git_links(id), publication_id TEXT NOT NULL REFERENCES git_publication_confirmations(publication_id)
);
CREATE TRIGGER immutable_git_publications_update BEFORE UPDATE ON git_publications BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publications_delete BEFORE DELETE ON git_publications BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_tasks_update BEFORE UPDATE ON git_publication_tasks BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_tasks_delete BEFORE DELETE ON git_publication_tasks BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_preparations_update BEFORE UPDATE ON git_publication_preparations BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_preparations_delete BEFORE DELETE ON git_publication_preparations BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_approvals_update BEFORE UPDATE ON git_publication_approvals BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_approvals_delete BEFORE DELETE ON git_publication_approvals BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_attempts_update BEFORE UPDATE ON git_publication_attempts BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_attempts_delete BEFORE DELETE ON git_publication_attempts BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_attempt_results_update BEFORE UPDATE ON git_publication_attempt_results BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_attempt_results_delete BEFORE DELETE ON git_publication_attempt_results BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_check_results_update BEFORE UPDATE ON git_publication_check_results BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_check_results_delete BEFORE DELETE ON git_publication_check_results BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_confirmations_update BEFORE UPDATE ON git_publication_confirmations BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_git_publication_confirmations_delete BEFORE DELETE ON git_publication_confirmations BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_skill_git_publication_links_update BEFORE UPDATE ON skill_git_publication_links BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
CREATE TRIGGER immutable_skill_git_publication_links_delete BEFORE DELETE ON skill_git_publication_links BEGIN SELECT RAISE(ABORT,'immutable Git publication receipt'); END;
