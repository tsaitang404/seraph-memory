CREATE TABLE source_attestations (
 source_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL,
 source_revision INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('verified','disputed','retracted')),
 origin_family TEXT NOT NULL, origin_ref TEXT NOT NULL, parents_json TEXT NOT NULL,
 reason TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(source_id,revision), UNIQUE(source_id,revision,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE TABLE source_attestation_heads (
 source_id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, revision INTEGER NOT NULL,
 FOREIGN KEY(source_id,revision,scope_id) REFERENCES source_attestations(source_id,revision,scope_id)
);
CREATE TABLE identity_attestations (
 entity_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL,
 entity_revision INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('verified','disputed','retracted')),
 namespace TEXT NOT NULL, external_key TEXT NOT NULL, reason TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(entity_id,revision), UNIQUE(entity_id,revision,scope_id),
 FOREIGN KEY(entity_id,entity_revision) REFERENCES entity_revisions(entity_id,revision),
 FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id)
);
CREATE TABLE identity_attestation_heads (
 entity_id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, revision INTEGER NOT NULL,
 FOREIGN KEY(entity_id,revision,scope_id) REFERENCES identity_attestations(entity_id,revision,scope_id)
);
CREATE TABLE promotion_policy_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), revision INTEGER NOT NULL, policy_json TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, reason TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,revision)
);
CREATE TABLE promotion_policy_heads (
 scope_id TEXT PRIMARY KEY REFERENCES scopes(id), revision INTEGER NOT NULL,
 FOREIGN KEY(scope_id,revision) REFERENCES promotion_policy_revisions(scope_id,revision)
);
CREATE TABLE promotion_records (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, assertion_id TEXT NOT NULL, assertion_revision INTEGER NOT NULL,
 acceptance_revision INTEGER NOT NULL, action TEXT NOT NULL CHECK(action IN ('accepted','disputed')),
 policy_revision INTEGER NOT NULL, report_json TEXT NOT NULL, created_at REAL NOT NULL,
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(assertion_id,acceptance_revision) REFERENCES acceptance_history(assertion_id,revision)
);
CREATE INDEX source_evidence_lookup ON assertion_evidence(scope_id,source_id,assertion_id);
CREATE INDEX auto_acceptance_lookup ON promotion_records(scope_id,assertion_id,acceptance_revision);
CREATE TRIGGER source_attestation_no_update BEFORE UPDATE ON source_attestations BEGIN SELECT RAISE(ABORT,'immutable attestation'); END;
CREATE TRIGGER source_attestation_no_delete BEFORE DELETE ON source_attestations BEGIN SELECT RAISE(ABORT,'immutable attestation'); END;
CREATE TRIGGER identity_attestation_no_update BEFORE UPDATE ON identity_attestations BEGIN SELECT RAISE(ABORT,'immutable identity attestation'); END;
CREATE TRIGGER identity_attestation_no_delete BEFORE DELETE ON identity_attestations BEGIN SELECT RAISE(ABORT,'immutable identity attestation'); END;
CREATE TRIGGER promotion_policy_no_update BEFORE UPDATE ON promotion_policy_revisions BEGIN SELECT RAISE(ABORT,'immutable promotion policy'); END;
CREATE TRIGGER promotion_policy_no_delete BEFORE DELETE ON promotion_policy_revisions BEGIN SELECT RAISE(ABORT,'immutable promotion policy'); END;
CREATE TRIGGER promotion_record_no_update BEFORE UPDATE ON promotion_records BEGIN SELECT RAISE(ABORT,'immutable promotion record'); END;
CREATE TRIGGER promotion_record_no_delete BEFORE DELETE ON promotion_records BEGIN SELECT RAISE(ABORT,'immutable promotion record'); END;
