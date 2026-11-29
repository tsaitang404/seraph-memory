-- Integer fact identity is stable; each correction has immutable source/parts.
CREATE TABLE legacy_fact_edits (
 scope_id TEXT NOT NULL, instance_id TEXT NOT NULL, fact_id INTEGER NOT NULL CHECK(fact_id>=0),
 revision INTEGER NOT NULL CHECK(revision>=2), source_id TEXT NOT NULL, metadata_json TEXT NOT NULL,
 historical INTEGER NOT NULL CHECK(historical IN (0,1)), principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,instance_id,fact_id,revision),
 FOREIGN KEY(scope_id,instance_id) REFERENCES import_batches(scope_id,instance_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE TABLE legacy_fact_edit_parts (
 scope_id TEXT NOT NULL, instance_id TEXT NOT NULL, fact_id INTEGER NOT NULL, revision INTEGER NOT NULL,
 part INTEGER NOT NULL CHECK(part>=0), assertion_id TEXT NOT NULL,
 PRIMARY KEY(scope_id,instance_id,fact_id,revision,part),
 FOREIGN KEY(scope_id,instance_id,fact_id,revision) REFERENCES legacy_fact_edits(scope_id,instance_id,fact_id,revision),
 FOREIGN KEY(assertion_id,scope_id) REFERENCES assertions(id,scope_id)
);
CREATE TABLE legacy_fact_superseded_sources (
 scope_id TEXT NOT NULL, source_id TEXT NOT NULL, instance_id TEXT NOT NULL, fact_id INTEGER NOT NULL, edit_revision INTEGER NOT NULL,
 PRIMARY KEY(scope_id,source_id),
 FOREIGN KEY(scope_id,instance_id,fact_id,edit_revision) REFERENCES legacy_fact_edits(scope_id,instance_id,fact_id,revision),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE TRIGGER legacy_edit_no_update BEFORE UPDATE ON legacy_fact_edits BEGIN SELECT RAISE(ABORT,'immutable fact edit'); END;
CREATE TRIGGER legacy_edit_no_delete BEFORE DELETE ON legacy_fact_edits BEGIN SELECT RAISE(ABORT,'immutable fact edit'); END;
CREATE TRIGGER legacy_edit_part_no_update BEFORE UPDATE ON legacy_fact_edit_parts BEGIN SELECT RAISE(ABORT,'immutable fact edit part'); END;
CREATE TRIGGER legacy_edit_part_no_delete BEFORE DELETE ON legacy_fact_edit_parts BEGIN SELECT RAISE(ABORT,'immutable fact edit part'); END;
CREATE TRIGGER legacy_superseded_no_update BEFORE UPDATE ON legacy_fact_superseded_sources BEGIN SELECT RAISE(ABORT,'immutable supersession'); END;
CREATE TRIGGER legacy_superseded_no_delete BEFORE DELETE ON legacy_fact_superseded_sources BEGIN SELECT RAISE(ABORT,'immutable supersession'); END;
