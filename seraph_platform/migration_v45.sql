-- Local source/evidence suppression only. Original content remains pending purge.
CREATE TABLE forgetting_local_stops (
 request_id TEXT PRIMARY KEY,scope_id TEXT NOT NULL,request_revision INTEGER NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id),reason TEXT NOT NULL,operation_id TEXT NOT NULL,
 created_at REAL NOT NULL,receipt_json TEXT NOT NULL,UNIQUE(request_id,scope_id),
 FOREIGN KEY(request_id,request_revision,scope_id) REFERENCES forgetting_request_revisions(request_id,revision,scope_id)
);
CREATE TABLE forgetting_source_blocks (
 scope_id TEXT NOT NULL,source_id TEXT NOT NULL,source_revision INTEGER NOT NULL,request_id TEXT NOT NULL,
 PRIMARY KEY(scope_id,source_id,source_revision),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id),
 FOREIGN KEY(request_id,scope_id) REFERENCES forgetting_local_stops(request_id,scope_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE TRIGGER forgetting_local_stop_no_update BEFORE UPDATE ON forgetting_local_stops BEGIN SELECT RAISE(ABORT,'immutable local stop'); END;
CREATE TRIGGER forgetting_local_stop_no_delete BEFORE DELETE ON forgetting_local_stops BEGIN SELECT RAISE(ABORT,'immutable local stop'); END;
CREATE TRIGGER forgetting_source_block_no_update BEFORE UPDATE ON forgetting_source_blocks BEGIN SELECT RAISE(ABORT,'immutable source block'); END;
CREATE TRIGGER forgetting_source_block_no_delete BEFORE DELETE ON forgetting_source_blocks BEGIN SELECT RAISE(ABORT,'immutable source block'); END;
