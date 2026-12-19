-- Versioned per-instance Hermes configuration history.
CREATE TABLE hermes_instance_revisions (
  instance_id TEXT NOT NULL REFERENCES hermes_instances(id),
  revision INTEGER NOT NULL CHECK(revision>0),
  config_json TEXT NOT NULL,
  reason TEXT NOT NULL,
  principal_id TEXT NOT NULL REFERENCES principals(id),
  operation_id TEXT NOT NULL,
  created_at REAL NOT NULL,
  PRIMARY KEY(instance_id, revision)
);
CREATE INDEX hermes_instance_revision_scope ON hermes_instance_revisions(instance_id, revision);

INSERT INTO hermes_instance_revisions
  (instance_id, revision, config_json, reason, principal_id, operation_id, created_at)
SELECT id, revision,
       json_object('profile_id', profile_id, 'home', home, 'namespace', namespace,
                   'soul_path', 'SOUL.md', 'skills_path', 'skills',
                   'tool_grants', json('[]'), 'model_config', json('{}')),
       'Backfill existing Hermes instance configuration',
       principal_id, 'migration-v98', updated_at
FROM hermes_instances;
