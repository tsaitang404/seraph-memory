-- Additive platform migration. Base schema v1 and immutable core tables are preserved.
CREATE TABLE import_batches (
 id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
 scope_id TEXT NOT NULL UNIQUE REFERENCES scopes(id), instance_id TEXT NOT NULL,
 input_digest TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('committed','rolled_back')),
 principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL,
 rolled_back_at REAL, metadata_json TEXT NOT NULL DEFAULT '{}', data_digest TEXT NOT NULL DEFAULT '', report_json TEXT NOT NULL DEFAULT '{}',
 UNIQUE(workspace_id,instance_id), UNIQUE(id,scope_id)
);
CREATE TABLE import_items (
 batch_id TEXT NOT NULL REFERENCES import_batches(id), ordinal INTEGER NOT NULL,
 kind TEXT NOT NULL, legacy_id TEXT NOT NULL, record_digest TEXT NOT NULL, record_json TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('imported','review','excluded')), reason_code TEXT,
 PRIMARY KEY(batch_id,ordinal)
);
CREATE TABLE legacy_refs (
 batch_id TEXT NOT NULL REFERENCES import_batches(id), scope_id TEXT NOT NULL,
 kind TEXT NOT NULL, legacy_id TEXT NOT NULL, part INTEGER NOT NULL DEFAULT 0,
 entity_id TEXT, assertion_id TEXT, source_id TEXT,
 PRIMARY KEY(batch_id,kind,legacy_id,part),
 CHECK((entity_id IS NOT NULL)+(assertion_id IS NOT NULL)+(source_id IS NOT NULL)=1),
 FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(assertion_id,scope_id) REFERENCES assertions(id,scope_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id),
 FOREIGN KEY(batch_id,scope_id) REFERENCES import_batches(id,scope_id)
);
CREATE TABLE trilium_notes (
 batch_id TEXT NOT NULL REFERENCES import_batches(id), note_id TEXT NOT NULL,
 scope_id TEXT NOT NULL, source_id TEXT, metadata_json TEXT NOT NULL,
 PRIMARY KEY(batch_id,note_id), UNIQUE(batch_id,note_id,scope_id),
 FOREIGN KEY(batch_id,scope_id) REFERENCES import_batches(id,scope_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE TABLE trilium_bindings (
 batch_id TEXT NOT NULL, note_id TEXT NOT NULL, scope_id TEXT NOT NULL,
 target_kind TEXT NOT NULL CHECK(target_kind IN ('entity','assertion')),
 target_id TEXT NOT NULL, entity_id TEXT, assertion_id TEXT,
 PRIMARY KEY(batch_id,note_id,target_kind,target_id),
 CHECK((target_kind='entity' AND entity_id IS NOT NULL AND entity_id=target_id AND assertion_id IS NULL) OR
       (target_kind='assertion' AND assertion_id IS NOT NULL AND assertion_id=target_id AND entity_id IS NULL)),
 FOREIGN KEY(batch_id,note_id,scope_id) REFERENCES trilium_notes(batch_id,note_id,scope_id),
 FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(assertion_id,scope_id) REFERENCES assertions(id,scope_id)
);
CREATE TABLE legacy_fact_entity_links (
 batch_id TEXT NOT NULL REFERENCES import_batches(id), scope_id TEXT NOT NULL,
 assertion_id TEXT NOT NULL, entity_id TEXT NOT NULL,
 PRIMARY KEY(batch_id,assertion_id,entity_id),
 FOREIGN KEY(batch_id,scope_id) REFERENCES import_batches(id,scope_id),
 FOREIGN KEY(assertion_id,scope_id) REFERENCES assertions(id,scope_id),
 FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id)
);
