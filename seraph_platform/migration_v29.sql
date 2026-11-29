-- First adoption retains exact old rich text before any remote CAS request.
CREATE TABLE trilium_adoptions (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id),
 instance_id TEXT NOT NULL, entity_id TEXT NOT NULL REFERENCES entities(id), note_id TEXT NOT NULL,
 configuration_revision INTEGER NOT NULL, configuration_json TEXT NOT NULL,
 platform_version_json TEXT NOT NULL, document_json TEXT NOT NULL,
 expected_blob_id TEXT NOT NULL, expected_content TEXT NOT NULL, target_content TEXT NOT NULL,
 content_digest TEXT NOT NULL, reason TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE INDEX trilium_adoption_note ON trilium_adoptions(scope_id,instance_id,note_id);
CREATE TABLE trilium_adoption_attempts (
 id TEXT PRIMARY KEY, adoption_id TEXT NOT NULL REFERENCES trilium_adoptions(id),
 scope_id TEXT NOT NULL REFERENCES scopes(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE trilium_adoption_confirmations (
 adoption_id TEXT PRIMARY KEY REFERENCES trilium_adoptions(id), scope_id TEXT NOT NULL REFERENCES scopes(id),
 mapping_id TEXT NOT NULL REFERENCES trilium_sync_maps(id), remote_blob_id TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TRIGGER immutable_trilium_adoptions_update BEFORE UPDATE ON trilium_adoptions BEGIN SELECT RAISE(ABORT,'immutable adoption'); END;
CREATE TRIGGER immutable_trilium_adoptions_delete BEFORE DELETE ON trilium_adoptions BEGIN SELECT RAISE(ABORT,'immutable adoption'); END;
CREATE TRIGGER immutable_trilium_adoption_attempts_update BEFORE UPDATE ON trilium_adoption_attempts BEGIN SELECT RAISE(ABORT,'immutable adoption attempt'); END;
CREATE TRIGGER immutable_trilium_adoption_attempts_delete BEFORE DELETE ON trilium_adoption_attempts BEGIN SELECT RAISE(ABORT,'immutable adoption attempt'); END;
CREATE TRIGGER immutable_trilium_adoption_confirmations_update BEFORE UPDATE ON trilium_adoption_confirmations BEGIN SELECT RAISE(ABORT,'immutable adoption confirmation'); END;
CREATE TRIGGER immutable_trilium_adoption_confirmations_delete BEFORE DELETE ON trilium_adoption_confirmations BEGIN SELECT RAISE(ABORT,'immutable adoption confirmation'); END;
-- Only an intent with no remote attempt may be abandoned locally.
CREATE TABLE trilium_adoption_cancellations (
 adoption_id TEXT PRIMARY KEY REFERENCES trilium_adoptions(id), scope_id TEXT NOT NULL REFERENCES scopes(id),
 reason TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TRIGGER immutable_trilium_adoption_cancellations_update BEFORE UPDATE ON trilium_adoption_cancellations BEGIN SELECT RAISE(ABORT,'immutable adoption cancellation'); END;
CREATE TRIGGER immutable_trilium_adoption_cancellations_delete BEFORE DELETE ON trilium_adoption_cancellations BEGIN SELECT RAISE(ABORT,'immutable adoption cancellation'); END;
