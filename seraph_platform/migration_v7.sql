-- Immutable vectors; generation separates incompatible embedding spaces.
CREATE TABLE assertion_vectors (
 scope_id TEXT NOT NULL, assertion_id TEXT NOT NULL, assertion_revision INTEGER NOT NULL,
 embedding_generation INTEGER NOT NULL CHECK(embedding_generation>0), model_revision INTEGER NOT NULL,
 input_digest TEXT NOT NULL, dimensions INTEGER NOT NULL CHECK(dimensions>0), vector_json TEXT NOT NULL,
 created_at REAL NOT NULL, operation_id TEXT NOT NULL,
 PRIMARY KEY(scope_id,assertion_id,assertion_revision,embedding_generation),
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(scope_id,model_revision) REFERENCES model_configurations(scope_id,revision)
);
CREATE TRIGGER vector_no_update BEFORE UPDATE ON assertion_vectors BEGIN SELECT RAISE(ABORT,'immutable vector'); END;
CREATE TRIGGER vector_no_delete BEFORE DELETE ON assertion_vectors BEGIN SELECT RAISE(ABORT,'immutable vector'); END;
