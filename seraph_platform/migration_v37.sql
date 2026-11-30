-- Native gateway metadata and observations; no upstream credentials or results.
CREATE TABLE gateway_upstream_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), upstream_id TEXT NOT NULL, revision INTEGER NOT NULL,
 config_json TEXT NOT NULL, owner_principal_id TEXT NOT NULL REFERENCES principals(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 reason TEXT NOT NULL, operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,upstream_id,revision)
);
CREATE TABLE gateway_upstream_heads (
 scope_id TEXT NOT NULL, upstream_id TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(scope_id,upstream_id), FOREIGN KEY(scope_id,upstream_id,revision) REFERENCES gateway_upstream_revisions(scope_id,upstream_id,revision)
);
CREATE TABLE gateway_requests (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), scope_id TEXT NOT NULL, upstream_id TEXT NOT NULL, upstream_revision INTEGER NOT NULL,
 plugin_revision INTEGER NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), kind TEXT NOT NULL CHECK(kind IN ('discover','verify')),
 discovery_job_id TEXT REFERENCES gateway_observations(job_id), payload_digest TEXT NOT NULL, reason TEXT NOT NULL, created_at REAL NOT NULL,
 FOREIGN KEY(scope_id,upstream_id,upstream_revision) REFERENCES gateway_upstream_revisions(scope_id,upstream_id,revision)
);
CREATE TABLE gateway_observations (
 job_id TEXT PRIMARY KEY REFERENCES gateway_requests(job_id), tools_json TEXT NOT NULL, tools_digest TEXT NOT NULL,
 server_info_json TEXT NOT NULL, protocol_version TEXT NOT NULL, credential_used INTEGER NOT NULL CHECK(credential_used IN (0,1)), observed_at REAL NOT NULL
);
CREATE TABLE gateway_verifications (
 job_id TEXT PRIMARY KEY REFERENCES gateway_requests(job_id), discovery_job_id TEXT NOT NULL REFERENCES gateway_observations(job_id),
 tool_name TEXT NOT NULL, result_digest TEXT NOT NULL, verified_at REAL NOT NULL
);
CREATE TRIGGER immutable_gateway_upstream_revisions_update BEFORE UPDATE ON gateway_upstream_revisions BEGIN SELECT RAISE(ABORT,'immutable gateway receipt'); END;
CREATE TRIGGER immutable_gateway_upstream_revisions_delete BEFORE DELETE ON gateway_upstream_revisions BEGIN SELECT RAISE(ABORT,'immutable gateway receipt'); END;
CREATE TRIGGER immutable_gateway_requests_update BEFORE UPDATE ON gateway_requests BEGIN SELECT RAISE(ABORT,'immutable gateway receipt'); END;
CREATE TRIGGER immutable_gateway_requests_delete BEFORE DELETE ON gateway_requests BEGIN SELECT RAISE(ABORT,'immutable gateway receipt'); END;
CREATE TRIGGER immutable_gateway_observations_update BEFORE UPDATE ON gateway_observations BEGIN SELECT RAISE(ABORT,'immutable gateway receipt'); END;
CREATE TRIGGER immutable_gateway_observations_delete BEFORE DELETE ON gateway_observations BEGIN SELECT RAISE(ABORT,'immutable gateway receipt'); END;
CREATE TRIGGER immutable_gateway_verifications_update BEFORE UPDATE ON gateway_verifications BEGIN SELECT RAISE(ABORT,'immutable gateway receipt'); END;
CREATE TRIGGER immutable_gateway_verifications_delete BEFORE DELETE ON gateway_verifications BEGIN SELECT RAISE(ABORT,'immutable gateway receipt'); END;
