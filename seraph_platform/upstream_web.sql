CREATE TABLE upstream_web_metadata (key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE upstream_web_flows (
 pending_id TEXT PRIMARY KEY REFERENCES upstream_authorizations(id),
 session_digest TEXT NOT NULL,username TEXT NOT NULL,account_revision INTEGER NOT NULL,
 scope_id TEXT NOT NULL,upstream_id TEXT NOT NULL,snapshot_json TEXT NOT NULL
);
