-- Storage only: immutable flattened evidence ancestry for future identity edits.
-- No active-evidence view or public command consumes these rows in this stage.
CREATE TABLE evidence_identity_derivations (
 contribution_id TEXT PRIMARY KEY REFERENCES evidence_contributions(id),
 scope_id TEXT NOT NULL REFERENCES scopes(id), from_revision INTEGER NOT NULL CHECK(from_revision>0),
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL CHECK(length(operation_id) BETWEEN 1 AND 1000),
 reason TEXT NOT NULL CHECK(length(reason) BETWEEN 1 AND 2000), created_at REAL NOT NULL,
 UNIQUE(contribution_id,scope_id)
);
CREATE TABLE evidence_identity_roots (
 contribution_id TEXT NOT NULL, scope_id TEXT NOT NULL,
 root_id TEXT NOT NULL REFERENCES evidence_contributions(id),
 PRIMARY KEY(contribution_id,root_id),
 FOREIGN KEY(contribution_id,scope_id) REFERENCES evidence_identity_derivations(contribution_id,scope_id)
);
CREATE INDEX evidence_identity_root_lookup ON evidence_identity_roots(scope_id,root_id,contribution_id);
CREATE TABLE evidence_identity_seals (
 contribution_id TEXT PRIMARY KEY, scope_id TEXT NOT NULL,
 root_count INTEGER NOT NULL CHECK(root_count BETWEEN 1 AND 1000),
 roots_digest TEXT NOT NULL CHECK(length(roots_digest)=64 AND roots_digest NOT GLOB '*[^0-9a-f]*'),
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL,
 created_at REAL NOT NULL,
 FOREIGN KEY(contribution_id,scope_id) REFERENCES evidence_identity_derivations(contribution_id,scope_id)
);
CREATE TRIGGER evidence_identity_derivation_insert BEFORE INSERT ON evidence_identity_derivations BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_identity_derivations WHERE contribution_id=NEW.contribution_id) THEN RAISE(ABORT,'immutable evidence derivation') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_identity_roots WHERE root_id=NEW.contribution_id) THEN RAISE(ABORT,'an evidence root cannot become derived') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM evidence_contributions c JOIN assertion_revisions p ON p.assertion_id=c.assertion_id AND p.scope_id=c.scope_id AND p.revision=NEW.from_revision
  WHERE c.id=NEW.contribution_id AND c.scope_id=NEW.scope_id AND c.principal_id=NEW.principal_id
  AND c.origin_kind IN ('assertion.create','assertion.revise') AND c.assertion_revision>NEW.from_revision)
 THEN RAISE(ABORT,'invalid evidence derivation context') END;
END;
CREATE TRIGGER evidence_identity_root_insert BEFORE INSERT ON evidence_identity_roots BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_identity_roots WHERE contribution_id=NEW.contribution_id AND root_id=NEW.root_id) THEN RAISE(ABORT,'immutable evidence root') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_identity_seals WHERE contribution_id=NEW.contribution_id) THEN RAISE(ABORT,'sealed evidence roots') END;
 SELECT CASE WHEN (SELECT count(*) FROM evidence_identity_roots WHERE contribution_id=NEW.contribution_id)>=1000 THEN RAISE(ABORT,'evidence root budget') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_identity_derivations WHERE contribution_id=NEW.root_id) THEN RAISE(ABORT,'flatten evidence ancestry to roots') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM evidence_identity_derivations h JOIN evidence_contributions c ON c.id=h.contribution_id
  JOIN evidence_contributions r ON r.id=NEW.root_id WHERE h.contribution_id=NEW.contribution_id AND h.scope_id=NEW.scope_id
  AND r.scope_id=h.scope_id AND r.assertion_id=c.assertion_id AND r.assertion_revision<=h.from_revision
  AND r.source_id=c.source_id AND r.source_revision=c.source_revision AND r.sequence<c.sequence)
 THEN RAISE(ABORT,'evidence root differs from original support') END;
END;
CREATE TRIGGER evidence_identity_seal_insert BEFORE INSERT ON evidence_identity_seals BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM evidence_identity_seals WHERE contribution_id=NEW.contribution_id) THEN RAISE(ABORT,'immutable evidence seal') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM evidence_identity_derivations h WHERE h.contribution_id=NEW.contribution_id AND h.scope_id=NEW.scope_id AND h.principal_id=NEW.principal_id AND h.operation_id=NEW.operation_id)
 THEN RAISE(ABORT,'evidence seal context changed') END;
 SELECT CASE WHEN NEW.root_count<>(SELECT count(*) FROM evidence_identity_roots WHERE contribution_id=NEW.contribution_id AND scope_id=NEW.scope_id)
 THEN RAISE(ABORT,'incomplete evidence root inventory') END;
END;
CREATE TRIGGER evidence_identity_derivations_no_update BEFORE UPDATE ON evidence_identity_derivations BEGIN SELECT RAISE(ABORT,'immutable evidence derivation'); END;
CREATE TRIGGER evidence_identity_derivations_no_delete BEFORE DELETE ON evidence_identity_derivations BEGIN SELECT RAISE(ABORT,'immutable evidence derivation'); END;
CREATE TRIGGER evidence_identity_roots_no_update BEFORE UPDATE ON evidence_identity_roots BEGIN SELECT RAISE(ABORT,'immutable evidence derivation'); END;
CREATE TRIGGER evidence_identity_roots_no_delete BEFORE DELETE ON evidence_identity_roots BEGIN SELECT RAISE(ABORT,'immutable evidence derivation'); END;
CREATE TRIGGER evidence_identity_seals_no_update BEFORE UPDATE ON evidence_identity_seals BEGIN SELECT RAISE(ABORT,'immutable evidence derivation'); END;
CREATE TRIGGER evidence_identity_seals_no_delete BEFORE DELETE ON evidence_identity_seals BEGIN SELECT RAISE(ABORT,'immutable evidence derivation'); END;
CREATE TRIGGER "read_mutation_track_evidence_identity_derivations_insert" AFTER INSERT ON "evidence_identity_derivations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_identity_derivations','INSERT'); END;
CREATE TRIGGER "read_mutation_track_evidence_identity_derivations_update" AFTER UPDATE ON "evidence_identity_derivations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_identity_derivations','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_evidence_identity_derivations_delete" AFTER DELETE ON "evidence_identity_derivations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_identity_derivations','DELETE'); END;
CREATE TRIGGER "read_mutation_track_evidence_identity_roots_insert" AFTER INSERT ON "evidence_identity_roots" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_identity_roots','INSERT'); END;
CREATE TRIGGER "read_mutation_track_evidence_identity_roots_update" AFTER UPDATE ON "evidence_identity_roots" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_identity_roots','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_evidence_identity_roots_delete" AFTER DELETE ON "evidence_identity_roots" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_identity_roots','DELETE'); END;
CREATE TRIGGER "read_mutation_track_evidence_identity_seals_insert" AFTER INSERT ON "evidence_identity_seals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_identity_seals','INSERT'); END;
CREATE TRIGGER "read_mutation_track_evidence_identity_seals_update" AFTER UPDATE ON "evidence_identity_seals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_identity_seals','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_evidence_identity_seals_delete" AFTER DELETE ON "evidence_identity_seals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_identity_seals','DELETE'); END;
