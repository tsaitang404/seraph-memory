CREATE TABLE operations_mcp_events (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id),
 principal_id TEXT NOT NULL REFERENCES principals(id), instance_id TEXT,
 tool TEXT NOT NULL, failure_class TEXT, elapsed_ms INTEGER NOT NULL CHECK(elapsed_ms>=0),
 at REAL NOT NULL, skill_name TEXT, skill_revision INTEGER, skill_file_kind TEXT,
 FOREIGN KEY(scope_id,skill_name,skill_revision) REFERENCES agent_skill_versions(scope_id,name,revision),
 CHECK ((skill_name IS NULL AND skill_revision IS NULL AND skill_file_kind IS NULL) OR
        (skill_name IS NOT NULL AND skill_revision IS NOT NULL AND skill_file_kind IS NOT NULL AND
         skill_file_kind IN ('instructions','attachment') AND failure_class IS NULL))
);
CREATE INDEX operations_mcp_period ON operations_mcp_events(scope_id,at,id);
CREATE INDEX operations_mcp_owner ON operations_mcp_events(scope_id,principal_id,at,id);
CREATE INDEX operations_mcp_instance ON operations_mcp_events(scope_id,instance_id,at,id);
CREATE TRIGGER operations_mcp_events_no_update BEFORE UPDATE ON operations_mcp_events BEGIN SELECT RAISE(ABORT,'immutable MCP observation'); END;
CREATE TRIGGER operations_mcp_events_no_delete BEFORE DELETE ON operations_mcp_events BEGIN SELECT RAISE(ABORT,'immutable MCP observation'); END;

CREATE TABLE operations_skill_outcomes (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id),
 principal_id TEXT NOT NULL REFERENCES principals(id), name TEXT NOT NULL, revision INTEGER NOT NULL,
 outcome TEXT NOT NULL CHECK(outcome IN ('succeeded','failed','unknown')), at REAL NOT NULL,
 FOREIGN KEY(scope_id,name,revision) REFERENCES agent_skill_versions(scope_id,name,revision)
);
CREATE INDEX operations_skill_outcomes_period ON operations_skill_outcomes(scope_id,at,id);
CREATE INDEX operations_skill_outcomes_owner ON operations_skill_outcomes(scope_id,principal_id,at,id);
CREATE TRIGGER operations_skill_outcomes_no_update BEFORE UPDATE ON operations_skill_outcomes BEGIN SELECT RAISE(ABORT,'immutable skill outcome'); END;
CREATE TRIGGER operations_skill_outcomes_no_delete BEFORE DELETE ON operations_skill_outcomes BEGIN SELECT RAISE(ABORT,'immutable skill outcome'); END;

CREATE TABLE operations_memory_contributions (
 scope_id TEXT NOT NULL, source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), kind TEXT NOT NULL CHECK(kind IN ('save','update')),
 at REAL NOT NULL, PRIMARY KEY(scope_id,source_id,source_revision),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE INDEX operations_memory_period ON operations_memory_contributions(scope_id,at);
CREATE INDEX operations_memory_owner ON operations_memory_contributions(scope_id,principal_id,at);
CREATE TRIGGER operations_memory_contributions_no_update BEFORE UPDATE ON operations_memory_contributions BEGIN SELECT RAISE(ABORT,'immutable memory contribution'); END;
CREATE TRIGGER operations_memory_contributions_no_delete BEFORE DELETE ON operations_memory_contributions BEGIN SELECT RAISE(ABORT,'immutable memory contribution'); END;

CREATE TRIGGER "read_mutation_track_operations_mcp_events_insert" AFTER INSERT ON "operations_mcp_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations_mcp_events','INSERT'); END;
CREATE TRIGGER "read_mutation_track_operations_mcp_events_update" AFTER UPDATE ON "operations_mcp_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations_mcp_events','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_operations_mcp_events_delete" AFTER DELETE ON "operations_mcp_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations_mcp_events','DELETE'); END;
CREATE TRIGGER "read_mutation_track_operations_skill_outcomes_insert" AFTER INSERT ON "operations_skill_outcomes" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations_skill_outcomes','INSERT'); END;
CREATE TRIGGER "read_mutation_track_operations_skill_outcomes_update" AFTER UPDATE ON "operations_skill_outcomes" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations_skill_outcomes','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_operations_skill_outcomes_delete" AFTER DELETE ON "operations_skill_outcomes" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations_skill_outcomes','DELETE'); END;
CREATE TRIGGER "read_mutation_track_operations_memory_contributions_insert" AFTER INSERT ON "operations_memory_contributions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations_memory_contributions','INSERT'); END;
CREATE TRIGGER "read_mutation_track_operations_memory_contributions_update" AFTER UPDATE ON "operations_memory_contributions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations_memory_contributions','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_operations_memory_contributions_delete" AFTER DELETE ON "operations_memory_contributions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations_memory_contributions','DELETE'); END;
