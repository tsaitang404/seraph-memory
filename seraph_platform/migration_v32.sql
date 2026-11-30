-- Trusted profile delivery requests and append-only active binding receipts.
CREATE TABLE profile_delivery_requests (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), scope_id TEXT NOT NULL REFERENCES scopes(id),
 principal_id TEXT NOT NULL REFERENCES principals(id), preset_id TEXT NOT NULL REFERENCES profile_presets(id),
 payload_digest TEXT NOT NULL, reason TEXT NOT NULL, operation_id TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE profile_binding_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), document_id TEXT NOT NULL REFERENCES plugin_documents(id),
 revision INTEGER NOT NULL, delivery_job_id TEXT NOT NULL REFERENCES profile_delivery_requests(job_id),
 file_id TEXT NOT NULL, file_revision INTEGER NOT NULL,
 source_id TEXT NOT NULL, source_revision INTEGER NOT NULL, document_revision INTEGER NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), reason TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,document_id,revision),
 FOREIGN KEY(file_id,file_revision) REFERENCES profile_file_revisions(file_id,revision),
 FOREIGN KEY(source_id,source_revision) REFERENCES source_revisions(source_id,revision)
);
CREATE TABLE profile_binding_heads (
 scope_id TEXT NOT NULL, document_id TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(scope_id,document_id),
 FOREIGN KEY(scope_id,document_id,revision) REFERENCES profile_binding_revisions(scope_id,document_id,revision)
);
CREATE TRIGGER immutable_profile_request_update BEFORE UPDATE ON profile_delivery_requests BEGIN SELECT RAISE(ABORT,'immutable profile delivery request'); END;
CREATE TRIGGER immutable_profile_request_delete BEFORE DELETE ON profile_delivery_requests BEGIN SELECT RAISE(ABORT,'immutable profile delivery request'); END;
CREATE TRIGGER immutable_profile_binding_update BEFORE UPDATE ON profile_binding_revisions BEGIN SELECT RAISE(ABORT,'immutable profile binding receipt'); END;
CREATE TRIGGER immutable_profile_binding_delete BEFORE DELETE ON profile_binding_revisions BEGIN SELECT RAISE(ABORT,'immutable profile binding receipt'); END;
