-- Durable canonical L1 memory projection state for each Hermes instance.
CREATE TABLE hermes_memory_projections (
  id TEXT PRIMARY KEY,
  scope_id TEXT NOT NULL REFERENCES scopes(id),
  instance_id TEXT NOT NULL,
  cache_id TEXT NOT NULL REFERENCES memory_caches(id),
  relative_path TEXT NOT NULL,
  cache_revision INTEGER NOT NULL CHECK(cache_revision>0),
  file_hash TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('bound','unchanged','projected','local_changed','conflict','failed')),
  failure_code TEXT,
  revision INTEGER NOT NULL CHECK(revision>0),
  updated_at REAL NOT NULL,
  UNIQUE(scope_id,instance_id),
  FOREIGN KEY(instance_id,scope_id) REFERENCES hermes_instances(id,scope_id)
);
CREATE INDEX hermes_memory_projection_cache ON hermes_memory_projections(scope_id,cache_id,cache_revision);
