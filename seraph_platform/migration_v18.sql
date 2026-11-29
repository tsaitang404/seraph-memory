CREATE TABLE trilium_connection_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), instance_id TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>0), config_json TEXT NOT NULL, config_digest TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL,
 reason TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,instance_id,revision)
);
CREATE TABLE trilium_connection_heads (
 scope_id TEXT NOT NULL, instance_id TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(scope_id,instance_id),
 FOREIGN KEY(scope_id,instance_id,revision) REFERENCES trilium_connection_revisions(scope_id,instance_id,revision)
);
CREATE TRIGGER trilium_connection_no_update BEFORE UPDATE ON trilium_connection_revisions BEGIN SELECT RAISE(ABORT,'immutable connection revision'); END;
CREATE TRIGGER trilium_connection_no_delete BEFORE DELETE ON trilium_connection_revisions BEGIN SELECT RAISE(ABORT,'immutable connection revision'); END;
