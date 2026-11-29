CREATE TABLE trilium_sync_sources (
 source_id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, mapping_id TEXT NOT NULL,
 plan_id TEXT NOT NULL REFERENCES trilium_sync_plans(id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id),
 FOREIGN KEY(mapping_id,scope_id) REFERENCES trilium_sync_maps(id,scope_id)
);
