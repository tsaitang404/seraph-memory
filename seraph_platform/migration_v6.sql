-- Only validated non-secret model metadata is stored here.
CREATE TABLE model_configurations (
 scope_id TEXT NOT NULL REFERENCES scopes(id), revision INTEGER NOT NULL CHECK(revision>0),
 embedding_generation INTEGER NOT NULL CHECK(embedding_generation>0), config_json TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL,
 reason TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY(scope_id,revision)
);
CREATE TABLE model_configuration_heads (
 scope_id TEXT PRIMARY KEY REFERENCES scopes(id), revision INTEGER NOT NULL,
 FOREIGN KEY(scope_id,revision) REFERENCES model_configurations(scope_id,revision)
);
CREATE TRIGGER model_config_no_update BEFORE UPDATE ON model_configurations BEGIN SELECT RAISE(ABORT,'immutable model config'); END;
CREATE TRIGGER model_config_no_delete BEFORE DELETE ON model_configurations BEGIN SELECT RAISE(ABORT,'immutable model config'); END;
