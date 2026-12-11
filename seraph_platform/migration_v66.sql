-- Durable identity review intent only. No remote write or automatic unfreeze.
CREATE TABLE trilium_identity_reviews (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, mapping_id TEXT NOT NULL, mapping_revision INTEGER NOT NULL CHECK(mapping_revision>0),
 instance_id TEXT NOT NULL, note_id TEXT NOT NULL, original_entity_id TEXT NOT NULL, canonical_entity_id TEXT NOT NULL,
 binding_event_id TEXT REFERENCES migration_decision_events(id), component_digest TEXT NOT NULL CHECK(length(component_digest)=64), plan_digest TEXT NOT NULL CHECK(length(plan_digest)=64),
 platform_version_json TEXT NOT NULL CHECK(json_valid(platform_version_json)), configuration_revision INTEGER NOT NULL,
 expected_blob_id TEXT NOT NULL, expected_content TEXT NOT NULL, target_content TEXT NOT NULL,
 content_digest TEXT NOT NULL CHECK(length(content_digest)=64), document_json TEXT NOT NULL CHECK(json_valid(document_json)), manual_hash TEXT NOT NULL,
 decision_source_id TEXT NOT NULL, decision_source_revision INTEGER NOT NULL, reason TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 UNIQUE(id,scope_id), UNIQUE(scope_id,principal_id,operation_id),
 CHECK(json_extract(CASE WHEN json_valid(document_json) THEN document_json ELSE '{}' END,'$.entity_id') IS canonical_entity_id),
 CHECK(json_extract(CASE WHEN json_valid(document_json) THEN document_json ELSE '{}' END,'$.schema') IS 'seraph.trilium/1'),
 FOREIGN KEY(mapping_id,mapping_revision,scope_id) REFERENCES trilium_sync_baselines(mapping_id,revision,scope_id),
 FOREIGN KEY(original_entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(canonical_entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(scope_id,instance_id,configuration_revision) REFERENCES trilium_connection_revisions(scope_id,instance_id,revision),
 FOREIGN KEY(decision_source_id,decision_source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE INDEX trilium_identity_review_mapping ON trilium_identity_reviews(scope_id,mapping_id,created_at,id);
CREATE TABLE trilium_identity_review_attempts (
 id TEXT PRIMARY KEY, review_id TEXT NOT NULL UNIQUE, scope_id TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 UNIQUE(id,scope_id), FOREIGN KEY(review_id,scope_id) REFERENCES trilium_identity_reviews(id,scope_id)
);
CREATE TABLE trilium_identity_review_observations (
 attempt_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0), scope_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('expected_present','target_present','conflict','unavailable')),
 observation_json TEXT NOT NULL CHECK(json_valid(observation_json)), error_code TEXT,
 principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL,
 PRIMARY KEY(attempt_id,revision), FOREIGN KEY(attempt_id,scope_id) REFERENCES trilium_identity_review_attempts(id,scope_id)
);
CREATE TABLE trilium_identity_review_confirmations (
 review_id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, mapping_id TEXT NOT NULL, mapping_revision INTEGER NOT NULL,
 remote_blob_id TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 FOREIGN KEY(review_id,scope_id) REFERENCES trilium_identity_reviews(id,scope_id),
 FOREIGN KEY(mapping_id,mapping_revision,scope_id) REFERENCES trilium_sync_baselines(mapping_id,revision,scope_id)
);
CREATE TABLE trilium_identity_review_cancellations (
 review_id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, reason TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 FOREIGN KEY(review_id,scope_id) REFERENCES trilium_identity_reviews(id,scope_id)
);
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
CREATE TRIGGER trilium_identity_review_observation_insert BEFORE INSERT ON trilium_identity_review_observations BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_observations WHERE attempt_id=NEW.attempt_id AND revision=NEW.revision) THEN RAISE(ABORT,'immutable identity observation') END;
 SELECT CASE WHEN NEW.revision<>(SELECT COALESCE(MAX(revision),0)+1 FROM trilium_identity_review_observations WHERE attempt_id=NEW.attempt_id) THEN RAISE(ABORT,'identity observation revision changed') END;
END;
CREATE TRIGGER trilium_identity_review_confirmation_insert BEFORE INSERT ON trilium_identity_review_confirmations BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_confirmations WHERE review_id=NEW.review_id) THEN RAISE(ABORT,'immutable identity confirmation') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_cancellations WHERE review_id=NEW.review_id) THEN RAISE(ABORT,'identity review cancelled') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM trilium_identity_reviews r JOIN trilium_sync_maps m ON m.id=r.mapping_id AND m.scope_id=r.scope_id JOIN trilium_sync_baselines b ON b.mapping_id=m.id AND b.scope_id=m.scope_id AND b.revision=NEW.mapping_revision WHERE r.id=NEW.review_id AND r.scope_id=NEW.scope_id AND r.mapping_id=NEW.mapping_id AND NEW.mapping_revision=r.mapping_revision+1 AND m.revision=NEW.mapping_revision AND m.entity_id=r.canonical_entity_id AND m.instance_id=r.instance_id AND m.note_id=r.note_id AND b.document_json=r.document_json AND b.manual_hash=r.manual_hash AND b.remote_revision=NEW.remote_blob_id) THEN RAISE(ABORT,'identity confirmation baseline changed') END;
END;
CREATE TRIGGER trilium_identity_review_cancellation_insert BEFORE INSERT ON trilium_identity_review_cancellations BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_cancellations WHERE review_id=NEW.review_id) THEN RAISE(ABORT,'immutable identity cancellation') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_attempts WHERE review_id=NEW.review_id) OR EXISTS(SELECT 1 FROM trilium_identity_review_confirmations WHERE review_id=NEW.review_id) THEN RAISE(ABORT,'attempted identity review cannot cancel') END;
END;
CREATE TRIGGER trilium_identity_reviews_no_update BEFORE UPDATE ON trilium_identity_reviews BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER trilium_identity_reviews_no_delete BEFORE DELETE ON trilium_identity_reviews BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER trilium_identity_review_attempts_no_update BEFORE UPDATE ON trilium_identity_review_attempts BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER trilium_identity_review_attempts_no_delete BEFORE DELETE ON trilium_identity_review_attempts BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER trilium_identity_review_observations_no_update BEFORE UPDATE ON trilium_identity_review_observations BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER trilium_identity_review_observations_no_delete BEFORE DELETE ON trilium_identity_review_observations BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER trilium_identity_review_confirmations_no_update BEFORE UPDATE ON trilium_identity_review_confirmations BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER trilium_identity_review_confirmations_no_delete BEFORE DELETE ON trilium_identity_review_confirmations BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER trilium_identity_review_cancellations_no_update BEFORE UPDATE ON trilium_identity_review_cancellations BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER trilium_identity_review_cancellations_no_delete BEFORE DELETE ON trilium_identity_review_cancellations BEGIN SELECT RAISE(ABORT,'immutable identity review history'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_reviews_insert" AFTER INSERT ON "trilium_identity_reviews" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_reviews','INSERT'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_reviews_update" AFTER UPDATE ON "trilium_identity_reviews" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_reviews','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_reviews_delete" AFTER DELETE ON "trilium_identity_reviews" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_reviews','DELETE'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_attempts_insert" AFTER INSERT ON "trilium_identity_review_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_attempts','INSERT'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_attempts_update" AFTER UPDATE ON "trilium_identity_review_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_attempts','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_attempts_delete" AFTER DELETE ON "trilium_identity_review_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_attempts','DELETE'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_observations_insert" AFTER INSERT ON "trilium_identity_review_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_observations','INSERT'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_observations_update" AFTER UPDATE ON "trilium_identity_review_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_observations','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_observations_delete" AFTER DELETE ON "trilium_identity_review_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_observations','DELETE'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_confirmations_insert" AFTER INSERT ON "trilium_identity_review_confirmations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_confirmations','INSERT'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_confirmations_update" AFTER UPDATE ON "trilium_identity_review_confirmations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_confirmations','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_confirmations_delete" AFTER DELETE ON "trilium_identity_review_confirmations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_confirmations','DELETE'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_cancellations_insert" AFTER INSERT ON "trilium_identity_review_cancellations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_cancellations','INSERT'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_cancellations_update" AFTER UPDATE ON "trilium_identity_review_cancellations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_cancellations','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_trilium_identity_review_cancellations_delete" AFTER DELETE ON "trilium_identity_review_cancellations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_identity_review_cancellations','DELETE'); END;
