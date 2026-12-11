-- Immutable flattened cross-assertion evidence ancestry. No public writer.
CREATE TABLE evidence_coalescence_derivations (
 contribution_id TEXT PRIMARY KEY REFERENCES evidence_contributions(id),scope_id TEXT NOT NULL REFERENCES scopes(id),
 workspace_id TEXT NOT NULL REFERENCES workspaces(id),principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL CHECK(length(operation_id) BETWEEN 1 AND 200),
 from_revision INTEGER NOT NULL CHECK(typeof(from_revision)='integer' AND from_revision>0),
 reason TEXT NOT NULL CHECK(length(reason) BETWEEN 1 AND 2000),created_at REAL NOT NULL,
 UNIQUE(contribution_id,scope_id),
 FOREIGN KEY(workspace_id,principal_id,operation_id) REFERENCES operations(workspace_id,principal_id,operation_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE evidence_coalescence_roots (
 contribution_id TEXT NOT NULL,scope_id TEXT NOT NULL,root_id TEXT NOT NULL REFERENCES evidence_contributions(id),
 PRIMARY KEY(contribution_id,root_id),
 FOREIGN KEY(contribution_id,scope_id) REFERENCES evidence_coalescence_derivations(contribution_id,scope_id)
);
CREATE INDEX evidence_coalescence_root_lookup ON evidence_coalescence_roots(scope_id,root_id,contribution_id);
CREATE TABLE evidence_coalescence_seals (
 contribution_id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,
 root_count INTEGER NOT NULL CHECK(typeof(root_count)='integer' AND root_count BETWEEN 1 AND 1000),
 roots_digest TEXT NOT NULL CHECK(length(roots_digest)=64 AND roots_digest NOT GLOB '*[^0-9a-f]*'),
 principal_id TEXT NOT NULL REFERENCES principals(id),operation_id TEXT NOT NULL,created_at REAL NOT NULL,
 FOREIGN KEY(contribution_id,scope_id) REFERENCES evidence_coalescence_derivations(contribution_id,scope_id)
);
CREATE TRIGGER evidence_coalescence_header_insert BEFORE INSERT ON evidence_coalescence_derivations BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_coalescence_derivations WHERE contribution_id=NEW.contribution_id)
 OR EXISTS(SELECT 1 FROM evidence_identity_derivations WHERE contribution_id=NEW.contribution_id)
 OR EXISTS(SELECT 1 FROM evidence_identity_roots WHERE root_id=NEW.contribution_id)
 OR EXISTS(SELECT 1 FROM evidence_coalescence_roots WHERE root_id=NEW.contribution_id)
 THEN RAISE(ABORT,'retain original or singly derived evidence') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM evidence_contributions c JOIN scopes s ON s.id=c.scope_id JOIN principals p ON p.id=NEW.principal_id
 WHERE c.id=NEW.contribution_id AND c.scope_id=NEW.scope_id AND c.workspace_id=NEW.workspace_id
 AND s.workspace_id=NEW.workspace_id AND p.workspace_id=NEW.workspace_id AND c.principal_id=NEW.principal_id
 AND c.origin_kind IN ('assertion.create','assertion.revise') AND c.assertion_revision=NEW.from_revision+1)
 THEN RAISE(ABORT,'invalid coalesced contribution context') END;
END;
CREATE TRIGGER evidence_coalescence_root_insert BEFORE INSERT ON evidence_coalescence_roots BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_coalescence_roots WHERE contribution_id=NEW.contribution_id AND root_id=NEW.root_id)
 OR EXISTS(SELECT 1 FROM evidence_coalescence_seals WHERE contribution_id=NEW.contribution_id)
 OR (SELECT count(*) FROM evidence_coalescence_roots WHERE contribution_id=NEW.contribution_id)>=1000
 THEN RAISE(ABORT,'sealed or over-budget coalescence roots') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_identity_derivations WHERE contribution_id=NEW.root_id)
 OR EXISTS(SELECT 1 FROM evidence_coalescence_derivations WHERE contribution_id=NEW.root_id)
 THEN RAISE(ABORT,'flatten cross-assertion ancestry to original roots') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM evidence_coalescence_derivations h JOIN evidence_contributions c ON c.id=h.contribution_id JOIN evidence_contributions r ON r.id=NEW.root_id
 WHERE h.contribution_id=NEW.contribution_id AND h.scope_id=NEW.scope_id AND r.scope_id=h.scope_id AND r.workspace_id=c.workspace_id
 AND r.source_id=c.source_id AND r.source_revision=c.source_revision AND r.sequence<c.sequence)
 THEN RAISE(ABORT,'cross-assertion root is not original matching source evidence') END;
END;
CREATE TRIGGER evidence_coalescence_seal_insert BEFORE INSERT ON evidence_coalescence_seals BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_coalescence_seals WHERE contribution_id=NEW.contribution_id) THEN RAISE(ABORT,'immutable cross-assertion seal') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM evidence_coalescence_derivations h WHERE h.contribution_id=NEW.contribution_id AND h.scope_id=NEW.scope_id AND h.principal_id=NEW.principal_id AND h.operation_id=NEW.operation_id)
 OR NEW.root_count<>(SELECT count(*) FROM evidence_coalescence_roots WHERE contribution_id=NEW.contribution_id AND scope_id=NEW.scope_id)
 THEN RAISE(ABORT,'incomplete cross-assertion seal') END;
END;
CREATE TRIGGER evidence_coalescence_protect_identity_derivations BEFORE INSERT ON evidence_identity_derivations
WHEN EXISTS(SELECT 1 FROM evidence_coalescence_derivations WHERE contribution_id=NEW.contribution_id) OR EXISTS(SELECT 1 FROM evidence_coalescence_roots WHERE root_id=NEW.contribution_id)
BEGIN SELECT RAISE(ABORT,'retain cross-assertion original roots'); END;
CREATE TRIGGER evidence_coalescence_protect_identity_roots BEFORE INSERT ON evidence_identity_roots
WHEN EXISTS(SELECT 1 FROM evidence_coalescence_derivations WHERE contribution_id=NEW.root_id)
BEGIN SELECT RAISE(ABORT,'cross-assertion derived evidence is not original'); END;
CREATE TRIGGER evidence_coalescence_derivations_no_update BEFORE UPDATE ON evidence_coalescence_derivations BEGIN SELECT RAISE(ABORT,'immutable cross-assertion evidence'); END;
CREATE TRIGGER evidence_coalescence_derivations_no_delete BEFORE DELETE ON evidence_coalescence_derivations BEGIN SELECT RAISE(ABORT,'immutable cross-assertion evidence'); END;
CREATE TRIGGER evidence_coalescence_roots_no_update BEFORE UPDATE ON evidence_coalescence_roots BEGIN SELECT RAISE(ABORT,'immutable cross-assertion evidence'); END;
CREATE TRIGGER evidence_coalescence_roots_no_delete BEFORE DELETE ON evidence_coalescence_roots BEGIN SELECT RAISE(ABORT,'immutable cross-assertion evidence'); END;
CREATE TRIGGER evidence_coalescence_seals_no_update BEFORE UPDATE ON evidence_coalescence_seals BEGIN SELECT RAISE(ABORT,'immutable cross-assertion evidence'); END;
CREATE TRIGGER evidence_coalescence_seals_no_delete BEFORE DELETE ON evidence_coalescence_seals BEGIN SELECT RAISE(ABORT,'immutable cross-assertion evidence'); END;
CREATE TRIGGER "read_mutation_track_evidence_coalescence_derivations_insert" AFTER INSERT ON "evidence_coalescence_derivations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_coalescence_derivations','INSERT'); END;
CREATE TRIGGER "read_mutation_track_evidence_coalescence_derivations_update" AFTER UPDATE ON "evidence_coalescence_derivations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_coalescence_derivations','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_evidence_coalescence_derivations_delete" AFTER DELETE ON "evidence_coalescence_derivations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_coalescence_derivations','DELETE'); END;
CREATE TRIGGER "read_mutation_track_evidence_coalescence_roots_insert" AFTER INSERT ON "evidence_coalescence_roots" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_coalescence_roots','INSERT'); END;
CREATE TRIGGER "read_mutation_track_evidence_coalescence_roots_update" AFTER UPDATE ON "evidence_coalescence_roots" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_coalescence_roots','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_evidence_coalescence_roots_delete" AFTER DELETE ON "evidence_coalescence_roots" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_coalescence_roots','DELETE'); END;
CREATE TRIGGER "read_mutation_track_evidence_coalescence_seals_insert" AFTER INSERT ON "evidence_coalescence_seals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_coalescence_seals','INSERT'); END;
CREATE TRIGGER "read_mutation_track_evidence_coalescence_seals_update" AFTER UPDATE ON "evidence_coalescence_seals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_coalescence_seals','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_evidence_coalescence_seals_delete" AFTER DELETE ON "evidence_coalescence_seals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_coalescence_seals','DELETE'); END;
CREATE TRIGGER "scope_mutation_track_evidence_coalescence_derivations_insert" AFTER INSERT ON "evidence_coalescence_derivations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
CREATE TRIGGER "scope_mutation_track_evidence_coalescence_derivations_update" BEFORE UPDATE ON "evidence_coalescence_derivations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
CREATE TRIGGER "scope_mutation_track_evidence_coalescence_derivations_delete" BEFORE DELETE ON "evidence_coalescence_derivations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
CREATE TRIGGER "scope_mutation_track_evidence_coalescence_roots_insert" AFTER INSERT ON "evidence_coalescence_roots" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."root_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."root_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
CREATE TRIGGER "scope_mutation_track_evidence_coalescence_roots_update" BEFORE UPDATE ON "evidence_coalescence_roots" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."root_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."root_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."root_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."root_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
CREATE TRIGGER "scope_mutation_track_evidence_coalescence_roots_delete" BEFORE DELETE ON "evidence_coalescence_roots" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."root_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."root_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
CREATE TRIGGER "scope_mutation_track_evidence_coalescence_seals_insert" AFTER INSERT ON "evidence_coalescence_seals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
CREATE TRIGGER "scope_mutation_track_evidence_coalescence_seals_update" BEFORE UPDATE ON "evidence_coalescence_seals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
CREATE TRIGGER "scope_mutation_track_evidence_coalescence_seals_delete" BEFORE DELETE ON "evidence_coalescence_seals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
CREATE TRIGGER read_evidence_track_evidence_coalescence_derivations_insert AFTER INSERT ON evidence_coalescence_derivations BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_coalescence_derivations_update AFTER UPDATE ON evidence_coalescence_derivations BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_coalescence_derivations_delete AFTER DELETE ON evidence_coalescence_derivations BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_coalescence_roots_insert AFTER INSERT ON evidence_coalescence_roots BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_coalescence_roots_update AFTER UPDATE ON evidence_coalescence_roots BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_coalescence_roots_delete AFTER DELETE ON evidence_coalescence_roots BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_coalescence_seals_insert AFTER INSERT ON evidence_coalescence_seals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_coalescence_seals_update AFTER UPDATE ON evidence_coalescence_seals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_coalescence_seals_delete AFTER DELETE ON evidence_coalescence_seals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
-- Install runtime coalescence projection
DROP VIEW active_assertion_evidence;
CREATE VIEW active_assertion_evidence AS
 SELECT e.* FROM assertion_evidence e
 WHERE NOT EXISTS(SELECT 1 FROM evidence_contributions c WHERE c.scope_id=e.scope_id
  AND c.assertion_id=e.assertion_id AND c.assertion_revision=e.assertion_revision
  AND c.source_id=e.source_id AND c.source_revision=e.source_revision)
 OR EXISTS(SELECT 1 FROM evidence_contributions c WHERE c.scope_id=e.scope_id
  AND c.assertion_id=e.assertion_id AND c.assertion_revision=e.assertion_revision
  AND c.source_id=e.source_id AND c.source_revision=e.source_revision
  AND NOT EXISTS(SELECT 1 FROM evidence_contribution_withdrawals w WHERE w.contribution_id=c.id)
  AND CASE WHEN (EXISTS(SELECT 1 FROM evidence_identity_derivations h WHERE h.contribution_id=c.id) OR EXISTS(SELECT 1 FROM evidence_coalescence_derivations h WHERE h.contribution_id=c.id))
   THEN seraph_identity_evidence_active(c.scope_id,c.id) ELSE 1 END=1);
DROP TRIGGER read_evidence_track_operations_insert;
CREATE TRIGGER read_evidence_track_operations_insert AFTER INSERT ON operations WHEN (json_valid(NEW.result_json) AND json_extract(NEW.result_json,'$.schema') IN ('seraph.evidence-identity-registration/1','seraph.evidence-coalescence-registration/1')) BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
DROP TRIGGER read_evidence_track_operations_update;
CREATE TRIGGER read_evidence_track_operations_update AFTER UPDATE ON operations WHEN (json_valid(OLD.result_json) AND json_extract(OLD.result_json,'$.schema') IN ('seraph.evidence-identity-registration/1','seraph.evidence-coalescence-registration/1')) OR (json_valid(NEW.result_json) AND json_extract(NEW.result_json,'$.schema') IN ('seraph.evidence-identity-registration/1','seraph.evidence-coalescence-registration/1')) BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
DROP TRIGGER read_evidence_track_operations_delete;
CREATE TRIGGER read_evidence_track_operations_delete AFTER DELETE ON operations WHEN (json_valid(OLD.result_json) AND json_extract(OLD.result_json,'$.schema') IN ('seraph.evidence-identity-registration/1','seraph.evidence-coalescence-registration/1')) BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
UPDATE read_evidence_meta SET state='building' WHERE id=1;
DROP TRIGGER evidence_withdrawals_valid_context;
CREATE TRIGGER evidence_withdrawals_valid_context BEFORE INSERT ON evidence_contribution_withdrawals
WHEN NOT EXISTS(SELECT 1 FROM evidence_contributions c JOIN principals p ON p.id=NEW.principal_id
 WHERE c.id=NEW.contribution_id AND c.scope_id=NEW.scope_id AND c.workspace_id=NEW.workspace_id AND p.workspace_id=NEW.workspace_id
 AND (EXISTS(SELECT 1 FROM evidence_producer_bindings b WHERE b.contribution_id=c.id)
 OR (p.admin=1 AND c.origin_kind IN ('assertion.create','assertion.revise')
 AND NOT EXISTS(SELECT 1 FROM evidence_identity_derivations d WHERE d.contribution_id=c.id)
 AND NOT EXISTS(SELECT 1 FROM evidence_coalescence_derivations d WHERE d.contribution_id=c.id)
 AND length(c.id)=67 AND substr(c.id,1,3)='ec:'
 AND EXISTS(SELECT 1 FROM operations o JOIN principals a ON a.id=c.principal_id
 WHERE o.workspace_id=c.workspace_id AND o.principal_id=c.principal_id AND o.operation_id=c.operation_id
 AND a.workspace_id=c.workspace_id AND length(CAST(o.result_json AS BLOB))<=16384
 AND CASE WHEN json_valid(o.result_json) THEN
 json_type(o.result_json)='object' AND (SELECT count(*) FROM json_each(o.result_json))=2
 AND json_extract(o.result_json,'$.assertion_id')=c.assertion_id
 AND json_type(o.result_json,'$.revision')='integer'
 AND json_extract(o.result_json,'$.revision')=c.assertion_revision ELSE 0 END))))
BEGIN SELECT RAISE(ABORT,'invalid evidence withdrawal context'); END;
