-- Explicit metadata-only query observations. Ordinary retrieval remains read-only.
-- No old queries are backfilled; no query text or knowledge bodies are stored.
CREATE TABLE recall_observation_runs (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id),
 principal_id TEXT NOT NULL REFERENCES principals(id), instance_id TEXT,
 kind TEXT NOT NULL CHECK(kind IN ('evaluation','online')),
 dataset_version TEXT, manifest_digest TEXT, k INTEGER NOT NULL CHECK(k BETWEEN 1 AND 100),
 layer TEXT NOT NULL CHECK(layer IN ('L2','L3')), created_at REAL NOT NULL,
 operation_id TEXT NOT NULL,
 origin TEXT NOT NULL DEFAULT 'workbench' CHECK(origin IN ('workbench','tool')),
 UNIQUE(id,scope_id), UNIQUE(scope_id,principal_id,operation_id),
 FOREIGN KEY(instance_id,scope_id) REFERENCES hermes_instances(id,scope_id),
 CHECK((kind='evaluation' AND dataset_version IS NOT NULL AND manifest_digest IS NOT NULL)
       OR (kind='online' AND dataset_version IS NULL AND manifest_digest IS NULL))
);
CREATE INDEX recall_observation_runs_scope ON recall_observation_runs(scope_id,created_at,id);
CREATE TABLE recall_observation_samples (
 run_id TEXT NOT NULL, scope_id TEXT NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal>=0),
 expected_ids_json TEXT, ranked_ids_json TEXT NOT NULL,
 PRIMARY KEY(run_id,ordinal),
 FOREIGN KEY(run_id,scope_id) REFERENCES recall_observation_runs(id,scope_id)
);
CREATE TABLE recall_observation_feedback (
 run_id TEXT NOT NULL, scope_id TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 useful INTEGER NOT NULL CHECK(useful IN (0,1)), created_at REAL NOT NULL, operation_id TEXT NOT NULL,
 PRIMARY KEY(run_id), FOREIGN KEY(run_id,scope_id) REFERENCES recall_observation_runs(id,scope_id)
);
CREATE TRIGGER recall_runs_no_update BEFORE UPDATE ON recall_observation_runs BEGIN SELECT RAISE(ABORT,'immutable record'); END;
CREATE TRIGGER recall_runs_no_delete BEFORE DELETE ON recall_observation_runs BEGIN SELECT RAISE(ABORT,'immutable record'); END;
CREATE TRIGGER recall_samples_no_update BEFORE UPDATE ON recall_observation_samples BEGIN SELECT RAISE(ABORT,'immutable record'); END;
CREATE TRIGGER recall_samples_no_delete BEFORE DELETE ON recall_observation_samples BEGIN SELECT RAISE(ABORT,'immutable record'); END;
CREATE TRIGGER recall_feedback_no_update BEFORE UPDATE ON recall_observation_feedback BEGIN SELECT RAISE(ABORT,'immutable record'); END;
CREATE TRIGGER recall_feedback_no_delete BEFORE DELETE ON recall_observation_feedback BEGIN SELECT RAISE(ABORT,'immutable record'); END;
CREATE TRIGGER "read_mutation_track_recall_observation_runs_insert" AFTER INSERT ON "recall_observation_runs" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('recall_observation_runs','INSERT'); END;
CREATE TRIGGER "read_mutation_track_recall_observation_runs_update" AFTER UPDATE ON "recall_observation_runs" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('recall_observation_runs','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_recall_observation_runs_delete" AFTER DELETE ON "recall_observation_runs" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('recall_observation_runs','DELETE'); END;
CREATE TRIGGER "read_mutation_track_recall_observation_samples_insert" AFTER INSERT ON "recall_observation_samples" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('recall_observation_samples','INSERT'); END;
CREATE TRIGGER "read_mutation_track_recall_observation_samples_update" AFTER UPDATE ON "recall_observation_samples" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('recall_observation_samples','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_recall_observation_samples_delete" AFTER DELETE ON "recall_observation_samples" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('recall_observation_samples','DELETE'); END;
CREATE TRIGGER "read_mutation_track_recall_observation_feedback_insert" AFTER INSERT ON "recall_observation_feedback" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('recall_observation_feedback','INSERT'); END;
CREATE TRIGGER "read_mutation_track_recall_observation_feedback_update" AFTER UPDATE ON "recall_observation_feedback" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('recall_observation_feedback','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_recall_observation_feedback_delete" AFTER DELETE ON "recall_observation_feedback" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('recall_observation_feedback','DELETE'); END;
