CREATE TABLE trilium_sync_maps (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, batch_id TEXT NOT NULL, instance_id TEXT NOT NULL,
 entity_id TEXT NOT NULL, note_id TEXT NOT NULL, revision INTEGER NOT NULL,
 UNIQUE(scope_id,instance_id,entity_id), UNIQUE(scope_id,instance_id,note_id), UNIQUE(id,scope_id),
 FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(batch_id,note_id,scope_id) REFERENCES trilium_notes(batch_id,note_id,scope_id)
);
CREATE TABLE trilium_sync_baselines (
 mapping_id TEXT NOT NULL, revision INTEGER NOT NULL, scope_id TEXT NOT NULL,
 document_json TEXT NOT NULL, remote_revision TEXT NOT NULL, manual_hash TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(mapping_id,revision), UNIQUE(mapping_id,revision,scope_id),
 FOREIGN KEY(mapping_id,scope_id) REFERENCES trilium_sync_maps(id,scope_id)
);
CREATE TABLE trilium_sync_plans (
 id TEXT PRIMARY KEY, mapping_id TEXT NOT NULL, mapping_revision INTEGER NOT NULL, scope_id TEXT NOT NULL,
 platform_version_json TEXT NOT NULL, note_document_json TEXT NOT NULL, manual_html TEXT NOT NULL,
 remote_revision TEXT NOT NULL, plan_json TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 FOREIGN KEY(mapping_id,mapping_revision,scope_id) REFERENCES trilium_sync_baselines(mapping_id,revision,scope_id)
);
