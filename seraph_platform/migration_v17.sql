CREATE TABLE trilium_sync_html_observations (
 plan_id TEXT PRIMARY KEY REFERENCES trilium_sync_plans(id), scope_id TEXT NOT NULL REFERENCES scopes(id),
 content TEXT NOT NULL, content_hash TEXT NOT NULL, codec_schema TEXT NOT NULL
);
