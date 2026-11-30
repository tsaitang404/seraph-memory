-- Human adjudication is separate from immutable native transport receipts.
CREATE TABLE gateway_call_reconciliations (
 call_id TEXT NOT NULL REFERENCES gateway_calls(id), revision INTEGER NOT NULL CHECK(revision>0),
 scope_id TEXT NOT NULL REFERENCES scopes(id), decision TEXT NOT NULL CHECK(decision IN ('effect_confirmed','effect_absent','unresolved')),
 source_id TEXT NOT NULL, source_revision INTEGER NOT NULL, evidence_digest TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), reason TEXT NOT NULL, operation_id TEXT NOT NULL, recorded_at REAL NOT NULL,
 PRIMARY KEY(call_id,revision), FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE TABLE gateway_approval_reconciliations (
 approval_id TEXT NOT NULL REFERENCES gateway_call_approvals(id), call_id TEXT NOT NULL, reconciliation_revision INTEGER NOT NULL,
 PRIMARY KEY(approval_id,call_id), FOREIGN KEY(call_id,reconciliation_revision) REFERENCES gateway_call_reconciliations(call_id,revision)
);
CREATE TRIGGER immutable_gateway_call_reconciliations_update BEFORE UPDATE ON gateway_call_reconciliations BEGIN SELECT RAISE(ABORT,'immutable manual gateway adjudication'); END;
CREATE TRIGGER immutable_gateway_call_reconciliations_delete BEFORE DELETE ON gateway_call_reconciliations BEGIN SELECT RAISE(ABORT,'immutable manual gateway adjudication'); END;
CREATE TRIGGER immutable_gateway_approval_reconciliations_update BEFORE UPDATE ON gateway_approval_reconciliations BEGIN SELECT RAISE(ABORT,'immutable approval evidence'); END;
CREATE TRIGGER immutable_gateway_approval_reconciliations_delete BEFORE DELETE ON gateway_approval_reconciliations BEGIN SELECT RAISE(ABORT,'immutable approval evidence'); END;
