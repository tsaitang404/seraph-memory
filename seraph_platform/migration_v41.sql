-- Cleanup is independent from business execution confirmation; no session IDs or secrets.
CREATE TABLE gateway_session_cleanups (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), call_id TEXT UNIQUE REFERENCES gateway_calls(id), job_id TEXT UNIQUE REFERENCES gateway_requests(job_id),
 outcome TEXT NOT NULL CHECK(outcome IN ('closed','expired','not_supported','not_required','deadline','failed','blocked')),
 attempted INTEGER NOT NULL CHECK(attempted IN (0,1)), recorded_at REAL NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 CHECK((call_id IS NULL)!=(job_id IS NULL))
);
CREATE TRIGGER immutable_gateway_session_cleanups_update BEFORE UPDATE ON gateway_session_cleanups BEGIN SELECT RAISE(ABORT,'immutable session cleanup receipt'); END;
CREATE TRIGGER immutable_gateway_session_cleanups_delete BEFORE DELETE ON gateway_session_cleanups BEGIN SELECT RAISE(ABORT,'immutable session cleanup receipt'); END;
