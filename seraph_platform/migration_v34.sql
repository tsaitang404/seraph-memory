-- Administrator-reviewed native read requests; no credential values are stored.
CREATE TABLE git_repository_requests (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), scope_id TEXT NOT NULL REFERENCES scopes(id),
 principal_id TEXT NOT NULL REFERENCES principals(id), configuration_revision INTEGER NOT NULL,
 payload_digest TEXT NOT NULL, reason TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE git_repository_observations (
 job_id TEXT PRIMARY KEY REFERENCES git_repository_requests(job_id), scope_id TEXT NOT NULL REFERENCES scopes(id),
 configuration_revision INTEGER NOT NULL, repository_label TEXT NOT NULL, endpoint TEXT NOT NULL,
 branch TEXT NOT NULL, commit_id TEXT NOT NULL, path TEXT NOT NULL, proof_digest TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), observed_at REAL NOT NULL
);
CREATE TRIGGER immutable_git_request_update BEFORE UPDATE ON git_repository_requests BEGIN SELECT RAISE(ABORT,'immutable Git request'); END;
CREATE TRIGGER immutable_git_request_delete BEFORE DELETE ON git_repository_requests BEGIN SELECT RAISE(ABORT,'immutable Git request'); END;
CREATE TRIGGER immutable_git_observation_update BEFORE UPDATE ON git_repository_observations BEGIN SELECT RAISE(ABORT,'immutable Git observation'); END;
CREATE TRIGGER immutable_git_observation_delete BEFORE DELETE ON git_repository_observations BEGIN SELECT RAISE(ABORT,'immutable Git observation'); END;
CREATE TABLE skill_git_link_observations (
 link_id TEXT PRIMARY KEY REFERENCES skill_git_links(id), observation_job_id TEXT NOT NULL REFERENCES git_repository_observations(job_id)
);
CREATE TRIGGER immutable_git_link_observation_update BEFORE UPDATE ON skill_git_link_observations BEGIN SELECT RAISE(ABORT,'immutable Git link observation'); END;
CREATE TRIGGER immutable_git_link_observation_delete BEFORE DELETE ON skill_git_link_observations BEGIN SELECT RAISE(ABORT,'immutable Git link observation'); END;
