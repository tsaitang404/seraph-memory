-- New legacy-tool aliases do not modify the immutable offline import ledger.
CREATE UNIQUE INDEX import_batch_scope_instance ON import_batches(scope_id,instance_id);
CREATE TABLE legacy_tool_facts (
 scope_id TEXT NOT NULL REFERENCES scopes(id), instance_id TEXT NOT NULL, fact_id INTEGER NOT NULL CHECK(fact_id>=0),
 source_id TEXT NOT NULL, metadata_json TEXT NOT NULL, content_hash TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,instance_id,fact_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id),
 FOREIGN KEY(scope_id,instance_id) REFERENCES import_batches(scope_id,instance_id)
);
CREATE TABLE legacy_tool_fact_parts (
 scope_id TEXT NOT NULL, instance_id TEXT NOT NULL, fact_id INTEGER NOT NULL, part INTEGER NOT NULL CHECK(part>=0), assertion_id TEXT NOT NULL,
 PRIMARY KEY(scope_id,instance_id,fact_id,part),
 FOREIGN KEY(scope_id,instance_id,fact_id) REFERENCES legacy_tool_facts(scope_id,instance_id,fact_id),
 FOREIGN KEY(assertion_id,scope_id) REFERENCES assertions(id,scope_id)
);
CREATE TRIGGER legacy_tool_fact_no_update BEFORE UPDATE ON legacy_tool_facts BEGIN SELECT RAISE(ABORT,'immutable legacy alias'); END;
CREATE TRIGGER legacy_tool_fact_no_delete BEFORE DELETE ON legacy_tool_facts BEGIN SELECT RAISE(ABORT,'immutable legacy alias'); END;
CREATE TRIGGER legacy_tool_part_no_update BEFORE UPDATE ON legacy_tool_fact_parts BEGIN SELECT RAISE(ABORT,'immutable legacy part'); END;
CREATE TRIGGER legacy_tool_part_no_delete BEFORE DELETE ON legacy_tool_fact_parts BEGIN SELECT RAISE(ABORT,'immutable legacy part'); END;
