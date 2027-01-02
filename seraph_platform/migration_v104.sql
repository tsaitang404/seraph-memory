CREATE TABLE agent_skills (
 scope_id TEXT NOT NULL REFERENCES scopes(id), name TEXT NOT NULL,
 document_id TEXT NOT NULL UNIQUE REFERENCES plugin_documents(id),
 PRIMARY KEY(scope_id,name)
);
CREATE TABLE agent_skill_versions (
 scope_id TEXT NOT NULL, name TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 attachments_json TEXT NOT NULL, bundle_digest TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,name,revision),
 FOREIGN KEY(scope_id,name) REFERENCES agent_skills(scope_id,name),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE TABLE agent_skill_proposals (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, name TEXT NOT NULL,
 base_revision INTEGER NOT NULL, document_revision INTEGER NOT NULL, source_revision INTEGER NOT NULL,
 target_revision INTEGER, content TEXT NOT NULL, attachments_json TEXT NOT NULL,
 plan_digest TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL,
 FOREIGN KEY(scope_id,name,base_revision) REFERENCES agent_skill_versions(scope_id,name,revision),
 FOREIGN KEY(scope_id,name,target_revision) REFERENCES agent_skill_versions(scope_id,name,revision)
);
CREATE INDEX agent_skill_proposals_catalog ON agent_skill_proposals(scope_id,name,id);
CREATE INDEX agent_skill_proposals_owner ON agent_skill_proposals(scope_id,name,principal_id,id);
CREATE TABLE agent_skill_decisions (
 proposal_id TEXT PRIMARY KEY REFERENCES agent_skill_proposals(id),
 decision TEXT NOT NULL CHECK(decision IN ('approve','reject')),
 principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL
);
CREATE TABLE agent_skill_feedback (
 scope_id TEXT NOT NULL, name TEXT NOT NULL, revision INTEGER NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id),
 kind TEXT NOT NULL CHECK(kind IN ('helpful','needs_revision','unsafe')), created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,name,revision,principal_id),
 FOREIGN KEY(scope_id,name,revision) REFERENCES agent_skill_versions(scope_id,name,revision)
);
CREATE TRIGGER agent_skills_no_update BEFORE UPDATE ON agent_skills BEGIN SELECT RAISE(ABORT,'immutable Agent skill binding'); END;
CREATE TRIGGER agent_skills_no_delete BEFORE DELETE ON agent_skills BEGIN SELECT RAISE(ABORT,'immutable Agent skill binding'); END;
CREATE TRIGGER agent_skill_versions_no_update BEFORE UPDATE ON agent_skill_versions BEGIN SELECT RAISE(ABORT,'immutable Agent skill version'); END;
CREATE TRIGGER agent_skill_versions_no_delete BEFORE DELETE ON agent_skill_versions BEGIN SELECT RAISE(ABORT,'immutable Agent skill version'); END;
CREATE TRIGGER agent_skill_proposals_no_update BEFORE UPDATE ON agent_skill_proposals BEGIN SELECT RAISE(ABORT,'immutable Agent skill proposal'); END;
CREATE TRIGGER agent_skill_proposals_no_delete BEFORE DELETE ON agent_skill_proposals BEGIN SELECT RAISE(ABORT,'immutable Agent skill proposal'); END;
CREATE TRIGGER agent_skill_decisions_no_update BEFORE UPDATE ON agent_skill_decisions BEGIN SELECT RAISE(ABORT,'immutable Agent skill decision'); END;
CREATE TRIGGER agent_skill_decisions_no_delete BEFORE DELETE ON agent_skill_decisions BEGIN SELECT RAISE(ABORT,'immutable Agent skill decision'); END;
CREATE TRIGGER agent_skill_feedback_no_update BEFORE UPDATE ON agent_skill_feedback BEGIN SELECT RAISE(ABORT,'immutable Agent skill feedback'); END;
CREATE TRIGGER agent_skill_feedback_no_delete BEFORE DELETE ON agent_skill_feedback BEGIN SELECT RAISE(ABORT,'immutable Agent skill feedback'); END;

CREATE TRIGGER "read_mutation_track_agent_skills_insert" AFTER INSERT ON "agent_skills" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skills','INSERT'); END;
CREATE TRIGGER "read_mutation_track_agent_skills_update" AFTER UPDATE ON "agent_skills" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skills','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_agent_skills_delete" AFTER DELETE ON "agent_skills" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skills','DELETE'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_versions_insert" AFTER INSERT ON "agent_skill_versions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_versions','INSERT'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_versions_update" AFTER UPDATE ON "agent_skill_versions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_versions','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_versions_delete" AFTER DELETE ON "agent_skill_versions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_versions','DELETE'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_proposals_insert" AFTER INSERT ON "agent_skill_proposals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_proposals','INSERT'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_proposals_update" AFTER UPDATE ON "agent_skill_proposals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_proposals','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_proposals_delete" AFTER DELETE ON "agent_skill_proposals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_proposals','DELETE'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_decisions_insert" AFTER INSERT ON "agent_skill_decisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_decisions','INSERT'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_decisions_update" AFTER UPDATE ON "agent_skill_decisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_decisions','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_decisions_delete" AFTER DELETE ON "agent_skill_decisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_decisions','DELETE'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_feedback_insert" AFTER INSERT ON "agent_skill_feedback" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_feedback','INSERT'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_feedback_update" AFTER UPDATE ON "agent_skill_feedback" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_feedback','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_agent_skill_feedback_delete" AFTER DELETE ON "agent_skill_feedback" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('agent_skill_feedback','DELETE'); END;
