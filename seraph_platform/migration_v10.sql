-- Mutable L1 cache versions become immutable evidence snapshots before extraction.
CREATE TABLE l1_archives (
 scope_id TEXT NOT NULL, source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 archived_source_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,source_id,source_revision),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id),
 FOREIGN KEY(archived_source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE TRIGGER l1_archive_no_update BEFORE UPDATE ON l1_archives BEGIN SELECT RAISE(ABORT,'immutable L1 archive'); END;
CREATE TRIGGER l1_archive_no_delete BEFORE DELETE ON l1_archives BEGIN SELECT RAISE(ABORT,'immutable L1 archive'); END;
