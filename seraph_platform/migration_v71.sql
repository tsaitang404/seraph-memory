-- Rebuild only in the controlled startup transaction; mappings and notes remain unchanged.
-- See https://sqlite.org/lang_altertable.html#making_other_kinds_of_table_schema_changes
DROP TRIGGER "read_mutation_track_trilium_sync_maps_insert";
DROP TRIGGER "read_mutation_track_trilium_sync_maps_update";
DROP TRIGGER "read_mutation_track_trilium_sync_maps_delete";
DROP TRIGGER "trilium_identity_review_insert";
DROP TRIGGER "trilium_identity_review_attempt_insert";
DROP TRIGGER "trilium_identity_review_confirmation_insert";
DROP TRIGGER "trilium_note_selection_context";
CREATE TABLE trilium_sync_maps_candidate (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, batch_id TEXT NOT NULL, instance_id TEXT NOT NULL,
 entity_id TEXT NOT NULL, note_id TEXT NOT NULL, revision INTEGER NOT NULL,
 UNIQUE(scope_id,instance_id,note_id), UNIQUE(id,scope_id),
 FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(batch_id,note_id,scope_id) REFERENCES trilium_notes(batch_id,note_id,scope_id)
);
INSERT INTO trilium_sync_maps_candidate (id,scope_id,batch_id,instance_id,entity_id,note_id,revision) SELECT id,scope_id,batch_id,instance_id,entity_id,note_id,revision FROM trilium_sync_maps;
DROP TABLE trilium_sync_maps;
ALTER TABLE trilium_sync_maps_candidate RENAME TO trilium_sync_maps;
CREATE INDEX trilium_sync_map_entities ON trilium_sync_maps(scope_id,instance_id,entity_id);
CREATE TRIGGER "read_mutation_track_trilium_sync_maps_insert" AFTER INSERT ON "trilium_sync_maps" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_maps','INSERT'); END;
CREATE TRIGGER "read_mutation_track_trilium_sync_maps_update" AFTER UPDATE ON "trilium_sync_maps" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_maps','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_trilium_sync_maps_delete" AFTER DELETE ON "trilium_sync_maps" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_maps','DELETE'); END;
CREATE TRIGGER trilium_identity_review_insert BEFORE INSERT ON trilium_identity_reviews BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_reviews WHERE id=NEW.id OR (scope_id=NEW.scope_id AND principal_id=NEW.principal_id AND operation_id=NEW.operation_id)) THEN RAISE(ABORT,'immutable identity review') END;
 SELECT CASE WHEN NEW.binding_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM migration_decision_events WHERE id=NEW.binding_event_id AND scope_id=NEW.scope_id) THEN RAISE(ABORT,'identity review binding scope changed') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM trilium_sync_maps WHERE id=NEW.mapping_id AND scope_id=NEW.scope_id AND revision=NEW.mapping_revision AND entity_id=NEW.original_entity_id AND instance_id=NEW.instance_id AND note_id=NEW.note_id) THEN RAISE(ABORT,'identity review mapping changed') END;
END;
CREATE TRIGGER trilium_identity_review_attempt_insert BEFORE INSERT ON trilium_identity_review_attempts BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_attempts WHERE id=NEW.id OR review_id=NEW.review_id) THEN RAISE(ABORT,'immutable identity attempt') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_cancellations WHERE review_id=NEW.review_id) OR EXISTS(SELECT 1 FROM trilium_identity_review_confirmations WHERE review_id=NEW.review_id) THEN RAISE(ABORT,'identity review already settled') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM trilium_identity_reviews r JOIN trilium_sync_maps m ON m.id=r.mapping_id AND m.scope_id=r.scope_id WHERE r.id=NEW.review_id AND r.scope_id=NEW.scope_id AND m.revision=r.mapping_revision AND m.entity_id=r.original_entity_id AND m.instance_id=r.instance_id AND m.note_id=r.note_id) THEN RAISE(ABORT,'identity review mapping changed') END;
END;
CREATE TRIGGER trilium_identity_review_confirmation_insert BEFORE INSERT ON trilium_identity_review_confirmations BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_confirmations WHERE review_id=NEW.review_id) THEN RAISE(ABORT,'immutable identity confirmation') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_cancellations WHERE review_id=NEW.review_id) THEN RAISE(ABORT,'identity review cancelled') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM trilium_identity_reviews r JOIN trilium_sync_maps m ON m.id=r.mapping_id AND m.scope_id=r.scope_id JOIN trilium_sync_baselines b ON b.mapping_id=m.id AND b.scope_id=m.scope_id AND b.revision=NEW.mapping_revision WHERE r.id=NEW.review_id AND r.scope_id=NEW.scope_id AND r.mapping_id=NEW.mapping_id AND NEW.mapping_revision=r.mapping_revision+1 AND m.revision=NEW.mapping_revision AND m.entity_id=r.canonical_entity_id AND m.instance_id=r.instance_id AND m.note_id=r.note_id AND b.document_json=r.document_json AND b.manual_hash=r.manual_hash AND b.remote_revision=NEW.remote_blob_id) THEN RAISE(ABORT,'identity confirmation baseline changed') END;
END;
CREATE TRIGGER trilium_note_selection_context BEFORE INSERT ON trilium_note_selection_revisions
WHEN NOT EXISTS(SELECT 1 FROM trilium_sync_maps m WHERE m.id=NEW.mapping_id AND m.scope_id=NEW.scope_id AND m.instance_id=NEW.instance_id)
 OR (NEW.preferred_mapping_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM trilium_sync_maps m WHERE m.id=NEW.preferred_mapping_id AND m.scope_id=NEW.scope_id AND m.instance_id=NEW.instance_id))
 OR NOT EXISTS(SELECT 1 FROM principals p JOIN scopes s ON s.workspace_id=p.workspace_id WHERE p.id=NEW.principal_id AND s.id=NEW.scope_id)
 OR EXISTS(SELECT 1 FROM trilium_note_selection_revisions r WHERE r.scope_id=NEW.scope_id AND r.principal_id=NEW.principal_id AND r.operation_id=NEW.operation_id)
BEGIN SELECT RAISE(ABORT,'invalid note selection context'); END;
