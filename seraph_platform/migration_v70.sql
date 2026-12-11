-- Explicit local routing decisions only; original mappings and notes stay intact.
CREATE TABLE trilium_note_selection_revisions (
 scope_id TEXT NOT NULL, canonical_entity_id TEXT NOT NULL, instance_id TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>=1), action TEXT NOT NULL CHECK(action IN ('select','cancel')),
 mapping_id TEXT NOT NULL, preferred_mapping_id TEXT,
 request_json TEXT NOT NULL CHECK(json_valid(request_json)), plan_json TEXT NOT NULL CHECK(json_valid(plan_json)),
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,canonical_entity_id,instance_id,revision), UNIQUE(scope_id,principal_id,operation_id),
 FOREIGN KEY(canonical_entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(mapping_id,scope_id) REFERENCES trilium_sync_maps(id,scope_id),
 FOREIGN KEY(preferred_mapping_id,scope_id) REFERENCES trilium_sync_maps(id,scope_id),
 CHECK((action='select' AND preferred_mapping_id IS NOT NULL) OR (action='cancel' AND preferred_mapping_id IS NULL))
);
CREATE TRIGGER trilium_note_selection_context BEFORE INSERT ON trilium_note_selection_revisions
WHEN NOT EXISTS(SELECT 1 FROM trilium_sync_maps m WHERE m.id=NEW.mapping_id AND m.scope_id=NEW.scope_id AND m.instance_id=NEW.instance_id)
 OR (NEW.preferred_mapping_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM trilium_sync_maps m WHERE m.id=NEW.preferred_mapping_id AND m.scope_id=NEW.scope_id AND m.instance_id=NEW.instance_id))
 OR NOT EXISTS(SELECT 1 FROM principals p JOIN scopes s ON s.workspace_id=p.workspace_id WHERE p.id=NEW.principal_id AND s.id=NEW.scope_id)
 OR EXISTS(SELECT 1 FROM trilium_note_selection_revisions r WHERE r.scope_id=NEW.scope_id AND r.principal_id=NEW.principal_id AND r.operation_id=NEW.operation_id)
BEGIN SELECT RAISE(ABORT,'invalid note selection context'); END;
CREATE TRIGGER trilium_note_selection_sequence BEFORE INSERT ON trilium_note_selection_revisions
WHEN NEW.revision!=coalesce((SELECT max(revision) FROM trilium_note_selection_revisions r WHERE r.scope_id=NEW.scope_id AND r.canonical_entity_id=NEW.canonical_entity_id AND r.instance_id=NEW.instance_id),0)+1
 OR (NEW.action='cancel' AND coalesce((SELECT action FROM trilium_note_selection_revisions r WHERE r.scope_id=NEW.scope_id AND r.canonical_entity_id=NEW.canonical_entity_id AND r.instance_id=NEW.instance_id ORDER BY revision DESC LIMIT 1),'')!='select')
BEGIN SELECT RAISE(ABORT,'invalid note selection sequence'); END;
CREATE TRIGGER trilium_note_selection_no_update BEFORE UPDATE ON trilium_note_selection_revisions
BEGIN SELECT RAISE(ABORT,'immutable note selection history'); END;
CREATE TRIGGER trilium_note_selection_no_delete BEFORE DELETE ON trilium_note_selection_revisions
BEGIN SELECT RAISE(ABORT,'immutable note selection history'); END;
CREATE TRIGGER "read_mutation_track_trilium_note_selection_revisions_insert" AFTER INSERT ON "trilium_note_selection_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_note_selection_revisions','INSERT'); END;
CREATE TRIGGER "read_mutation_track_trilium_note_selection_revisions_update" AFTER UPDATE ON "trilium_note_selection_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_note_selection_revisions','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_trilium_note_selection_revisions_delete" AFTER DELETE ON "trilium_note_selection_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_note_selection_revisions','DELETE'); END;
