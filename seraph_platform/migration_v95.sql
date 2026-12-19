-- Multi-instance Hermes registration and fenced runtime state.
-- Existing single-instance rows remain valid and are read through the legacy path.
CREATE TABLE hermes_instances (
  id TEXT PRIMARY KEY,
  scope_id TEXT NOT NULL REFERENCES scopes(id),
  profile_id TEXT NOT NULL,
  home TEXT NOT NULL,
  principal_id TEXT NOT NULL REFERENCES principals(id),
  namespace TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('active','paused','revoked')),
  revision INTEGER NOT NULL CHECK(revision>0),
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  UNIQUE(id,scope_id),
  UNIQUE(scope_id,profile_id),
  UNIQUE(scope_id,namespace)
);
CREATE INDEX hermes_instances_principal ON hermes_instances(scope_id,principal_id,status);
CREATE TABLE hermes_instance_runtime_state (
  scope_id TEXT NOT NULL REFERENCES scopes(id),
  instance_id TEXT NOT NULL,
  plugin_id TEXT NOT NULL,
  key TEXT NOT NULL,
  value_json TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
  updated_at REAL NOT NULL,
  PRIMARY KEY(scope_id,instance_id,plugin_id,key),
  FOREIGN KEY(instance_id,scope_id) REFERENCES hermes_instances(id,scope_id)
);
CREATE TABLE hermes_instance_events (
  id TEXT PRIMARY KEY,
  scope_id TEXT NOT NULL REFERENCES scopes(id),
  instance_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  operation_id TEXT NOT NULL,
  created_at REAL NOT NULL,
  FOREIGN KEY(instance_id,scope_id) REFERENCES hermes_instances(id,scope_id)
);
CREATE INDEX hermes_instance_events_cursor ON hermes_instance_events(scope_id,instance_id,id);
