CREATE TABLE trilium_write_intents (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), plan_id TEXT NOT NULL REFERENCES trilium_sync_plans(id),
 mapping_id TEXT NOT NULL REFERENCES trilium_sync_maps(id), mapping_revision INTEGER NOT NULL,
 instance_id TEXT NOT NULL, configuration_revision INTEGER NOT NULL,
 binding_id TEXT NOT NULL, platform_version_json TEXT NOT NULL,
 note_id TEXT NOT NULL, expected_blob_id TEXT NOT NULL,
 expected_content TEXT NOT NULL, target_content TEXT NOT NULL, content_digest TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL,
 reason TEXT NOT NULL, created_at REAL NOT NULL,
 UNIQUE(scope_id,plan_id,configuration_revision),
 FOREIGN KEY(scope_id,instance_id,configuration_revision) REFERENCES trilium_connection_revisions(scope_id,instance_id,revision)
);
CREATE TRIGGER trilium_intent_no_update BEFORE UPDATE ON trilium_write_intents BEGIN SELECT RAISE(ABORT,'immutable write intent'); END;
CREATE TRIGGER trilium_intent_no_delete BEFORE DELETE ON trilium_write_intents BEGIN SELECT RAISE(ABORT,'immutable write intent'); END;
