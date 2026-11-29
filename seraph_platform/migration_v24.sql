-- A durable scoped write barrier; ordinary reads remain authorized as before.
CREATE TABLE scope_maintenance_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), revision INTEGER NOT NULL CHECK(revision>0),
 frozen INTEGER NOT NULL CHECK(frozen IN (0,1)), reason TEXT NOT NULL,
 interrupted_jobs_json TEXT NOT NULL, outbox_watermark INTEGER NOT NULL CHECK(outbox_watermark>=0),
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,revision)
);
CREATE TABLE scope_maintenance_heads (
 scope_id TEXT PRIMARY KEY REFERENCES scopes(id), revision INTEGER NOT NULL,
 FOREIGN KEY(scope_id,revision) REFERENCES scope_maintenance_revisions(scope_id,revision)
);
CREATE TRIGGER scope_maintenance_no_update BEFORE UPDATE ON scope_maintenance_revisions BEGIN SELECT RAISE(ABORT,'immutable maintenance record'); END;
CREATE TRIGGER scope_maintenance_no_delete BEFORE DELETE ON scope_maintenance_revisions BEGIN SELECT RAISE(ABORT,'immutable maintenance record'); END;
