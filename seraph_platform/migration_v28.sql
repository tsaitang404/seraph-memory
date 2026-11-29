-- Durable compatibility ingress. Old note IDs are transport identities, never
-- implicitly fact/entity IDs or approval to create graph objects.
CREATE TABLE legacy_http_revisions (
 scope_id TEXT NOT NULL, instance_id TEXT NOT NULL, note_id TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>0), source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 payload_digest TEXT NOT NULL, title TEXT NOT NULL, tags TEXT NOT NULL,
 parent_source_id TEXT, parent_source_revision INTEGER,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,instance_id,note_id,revision),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id),
 FOREIGN KEY(parent_source_id,parent_source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE INDEX legacy_http_source ON legacy_http_revisions(scope_id,source_id,source_revision);
CREATE TABLE legacy_http_heads (
 scope_id TEXT NOT NULL, instance_id TEXT NOT NULL, note_id TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(scope_id,instance_id,note_id),
 FOREIGN KEY(scope_id,instance_id,note_id,revision) REFERENCES legacy_http_revisions(scope_id,instance_id,note_id,revision)
);
CREATE TRIGGER immutable_legacy_http_revisions_update BEFORE UPDATE ON legacy_http_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable legacy HTTP ingress');
END;
CREATE TRIGGER immutable_legacy_http_revisions_delete BEFORE DELETE ON legacy_http_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable legacy HTTP ingress');
END;
