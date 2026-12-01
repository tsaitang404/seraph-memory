-- Durable forgetting intent only: no tombstone, deletion task or data purge.
CREATE TABLE forgetting_requests (
 id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,source_id TEXT NOT NULL,
 snapshot_digest TEXT NOT NULL,snapshot_json TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id),operation_id TEXT NOT NULL,created_at REAL NOT NULL,
 UNIQUE(id,scope_id),FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE TABLE forgetting_request_revisions (
 request_id TEXT NOT NULL,scope_id TEXT NOT NULL,revision INTEGER NOT NULL CHECK(revision>0),
 state TEXT NOT NULL CHECK(state IN ('recorded','cancelled')),reason TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id),operation_id TEXT NOT NULL,created_at REAL NOT NULL,
 PRIMARY KEY(request_id,revision),UNIQUE(request_id,revision,scope_id),
 FOREIGN KEY(request_id,scope_id) REFERENCES forgetting_requests(id,scope_id)
);
CREATE TABLE forgetting_request_heads (
 request_id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,revision INTEGER NOT NULL,
 FOREIGN KEY(request_id,revision,scope_id) REFERENCES forgetting_request_revisions(request_id,revision,scope_id)
);
CREATE TABLE forgetting_request_targets (
 request_id TEXT NOT NULL,scope_id TEXT NOT NULL,source_id TEXT NOT NULL,source_revision INTEGER NOT NULL,
 PRIMARY KEY(request_id,source_id,source_revision),
 FOREIGN KEY(request_id,scope_id) REFERENCES forgetting_requests(id,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE INDEX forgetting_target_source ON forgetting_request_targets(scope_id,source_id,source_revision);
CREATE TRIGGER forgetting_request_no_update BEFORE UPDATE ON forgetting_requests BEGIN SELECT RAISE(ABORT,'immutable forgetting request'); END;
CREATE TRIGGER forgetting_request_no_delete BEFORE DELETE ON forgetting_requests BEGIN SELECT RAISE(ABORT,'immutable forgetting request'); END;
CREATE TRIGGER forgetting_revision_no_update BEFORE UPDATE ON forgetting_request_revisions BEGIN SELECT RAISE(ABORT,'immutable forgetting revision'); END;
CREATE TRIGGER forgetting_revision_no_delete BEFORE DELETE ON forgetting_request_revisions BEGIN SELECT RAISE(ABORT,'immutable forgetting revision'); END;
CREATE TRIGGER forgetting_target_no_update BEFORE UPDATE ON forgetting_request_targets BEGIN SELECT RAISE(ABORT,'immutable forgetting target'); END;
CREATE TRIGGER forgetting_target_no_delete BEFORE DELETE ON forgetting_request_targets BEGIN SELECT RAISE(ABORT,'immutable forgetting target'); END;
