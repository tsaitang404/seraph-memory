-- Logical withdrawal preserves original IDs, source text and all native history.
CREATE TABLE legacy_fact_withdrawals (
 scope_id TEXT NOT NULL, instance_id TEXT NOT NULL, fact_id INTEGER NOT NULL CHECK(fact_id>=0),
 source_id TEXT NOT NULL, reason TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,instance_id,fact_id), UNIQUE(scope_id,source_id),
 FOREIGN KEY(scope_id,instance_id) REFERENCES import_batches(scope_id,instance_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE TRIGGER legacy_withdrawal_no_update BEFORE UPDATE ON legacy_fact_withdrawals BEGIN SELECT RAISE(ABORT,'immutable withdrawal'); END;
CREATE TRIGGER legacy_withdrawal_no_delete BEFORE DELETE ON legacy_fact_withdrawals BEGIN SELECT RAISE(ABORT,'immutable withdrawal'); END;
-- Imported relation rows explicitly tied to fact_id are dependent origins,
-- not independent evidence that may survive withdrawal of that fact.
CREATE TABLE legacy_fact_withdrawal_sources (
 scope_id TEXT NOT NULL, instance_id TEXT NOT NULL, fact_id INTEGER NOT NULL, source_id TEXT NOT NULL,
 PRIMARY KEY(scope_id,source_id),
 FOREIGN KEY(scope_id,instance_id,fact_id) REFERENCES legacy_fact_withdrawals(scope_id,instance_id,fact_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE TRIGGER legacy_withdrawal_source_no_update BEFORE UPDATE ON legacy_fact_withdrawal_sources BEGIN SELECT RAISE(ABORT,'immutable withdrawal origin'); END;
CREATE TRIGGER legacy_withdrawal_source_no_delete BEFORE DELETE ON legacy_fact_withdrawal_sources BEGIN SELECT RAISE(ABORT,'immutable withdrawal origin'); END;
