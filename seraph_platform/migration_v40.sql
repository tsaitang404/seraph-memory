-- Only new executions carry original kernel-lock identity; legacy rows stay unprotected.
CREATE TABLE gateway_call_executors (
 call_id TEXT PRIMARY KEY REFERENCES gateway_calls(id), guard_json TEXT NOT NULL, recorded_at REAL NOT NULL
);
CREATE TRIGGER immutable_gateway_call_executors_update BEFORE UPDATE ON gateway_call_executors BEGIN SELECT RAISE(ABORT,'immutable execution guard'); END;
CREATE TRIGGER immutable_gateway_call_executors_delete BEFORE DELETE ON gateway_call_executors BEGIN SELECT RAISE(ABORT,'immutable execution guard'); END;
