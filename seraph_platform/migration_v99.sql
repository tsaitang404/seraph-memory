-- Durable single-Hermes to Hermes-instance migration ledger.
CREATE TABLE hermes_instance_migrations (
  id TEXT PRIMARY KEY,
  scope_id TEXT NOT NULL REFERENCES scopes(id),
  profile_id TEXT NOT NULL,
  home TEXT NOT NULL,
  namespace TEXT NOT NULL,
  instance_id TEXT NOT NULL,
  plan_digest TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('applied','rolled_back')),
  document_snapshot_json TEXT NOT NULL,
  attempt_ids_json TEXT NOT NULL,
  runtime_snapshot_json TEXT NOT NULL,
  principal_id TEXT NOT NULL REFERENCES principals(id),
  operation_id TEXT NOT NULL,
  reason TEXT NOT NULL,
  created_at REAL NOT NULL,
  rolled_back_at REAL,
  UNIQUE(scope_id,instance_id),
  UNIQUE(scope_id,operation_id)
);
CREATE INDEX hermes_instance_migrations_scope ON hermes_instance_migrations(scope_id,created_at,id);
