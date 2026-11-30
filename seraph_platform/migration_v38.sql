-- Gateway routing ACLs and exact-call approvals. No arguments/results or secrets.
CREATE TABLE gateway_route_revisions (
 scope_id TEXT NOT NULL, upstream_id TEXT NOT NULL, tool_name TEXT NOT NULL, revision INTEGER NOT NULL,
 upstream_revision INTEGER NOT NULL, plugin_revision INTEGER NOT NULL, discovery_job_id TEXT NOT NULL REFERENCES gateway_observations(job_id),
 tool_digest TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('read','write')), enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
 principals_json TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), reason TEXT NOT NULL, operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,upstream_id,tool_name,revision), FOREIGN KEY(scope_id,upstream_id,upstream_revision) REFERENCES gateway_upstream_revisions(scope_id,upstream_id,revision)
);
CREATE TABLE gateway_route_heads (
 scope_id TEXT NOT NULL, upstream_id TEXT NOT NULL, tool_name TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(scope_id,upstream_id,tool_name), FOREIGN KEY(scope_id,upstream_id,tool_name,revision) REFERENCES gateway_route_revisions(scope_id,upstream_id,tool_name,revision)
);
CREATE TABLE gateway_call_approvals (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, caller_principal_id TEXT NOT NULL REFERENCES principals(id), upstream_id TEXT NOT NULL, tool_name TEXT NOT NULL,
 policy_revision INTEGER NOT NULL, upstream_revision INTEGER NOT NULL, plugin_revision INTEGER NOT NULL, discovery_job_id TEXT NOT NULL REFERENCES gateway_observations(job_id),
 args_digest TEXT NOT NULL, call_operation_id TEXT NOT NULL, expires_at REAL NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 reason TEXT NOT NULL, operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 UNIQUE(scope_id,caller_principal_id,call_operation_id), FOREIGN KEY(scope_id,upstream_id,tool_name,policy_revision) REFERENCES gateway_route_revisions(scope_id,upstream_id,tool_name,revision)
);
CREATE TABLE gateway_calls (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), upstream_id TEXT NOT NULL,
 upstream_revision INTEGER NOT NULL, plugin_revision INTEGER NOT NULL, tool_name TEXT NOT NULL, policy_revision INTEGER NOT NULL,
 discovery_job_id TEXT NOT NULL REFERENCES gateway_observations(job_id), args_digest TEXT NOT NULL, operation_id TEXT NOT NULL,
 approval_id TEXT REFERENCES gateway_call_approvals(id), created_at REAL NOT NULL,
 UNIQUE(scope_id,principal_id,operation_id), FOREIGN KEY(scope_id,upstream_id,tool_name,policy_revision) REFERENCES gateway_route_revisions(scope_id,upstream_id,tool_name,revision)
);
CREATE TABLE gateway_call_attempts (call_id TEXT PRIMARY KEY REFERENCES gateway_calls(id), issued_at REAL NOT NULL);
CREATE TABLE gateway_approval_uses (approval_id TEXT PRIMARY KEY REFERENCES gateway_call_approvals(id), call_id TEXT NOT NULL UNIQUE REFERENCES gateway_calls(id));
CREATE TABLE gateway_call_results (
 call_id TEXT PRIMARY KEY REFERENCES gateway_calls(id), outcome TEXT NOT NULL CHECK(outcome IN ('success','tool_error','not_sent','unknown','cancelled')),
 error_code TEXT, result_digest TEXT, recorded_at REAL NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), reason TEXT
);
CREATE TRIGGER immutable_gateway_route_revisions_update BEFORE UPDATE ON gateway_route_revisions BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_route_revisions_delete BEFORE DELETE ON gateway_route_revisions BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_call_approvals_update BEFORE UPDATE ON gateway_call_approvals BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_call_approvals_delete BEFORE DELETE ON gateway_call_approvals BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_calls_update BEFORE UPDATE ON gateway_calls BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_calls_delete BEFORE DELETE ON gateway_calls BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_call_attempts_update BEFORE UPDATE ON gateway_call_attempts BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_call_attempts_delete BEFORE DELETE ON gateway_call_attempts BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_approval_uses_update BEFORE UPDATE ON gateway_approval_uses BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_approval_uses_delete BEFORE DELETE ON gateway_approval_uses BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_call_results_update BEFORE UPDATE ON gateway_call_results BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE TRIGGER immutable_gateway_call_results_delete BEFORE DELETE ON gateway_call_results BEGIN SELECT RAISE(ABORT,'immutable gateway call receipt'); END;
CREATE INDEX gateway_call_fingerprint ON gateway_calls(scope_id,principal_id,upstream_id,tool_name,args_digest);
