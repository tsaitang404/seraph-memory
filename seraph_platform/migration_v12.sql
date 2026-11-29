CREATE TABLE memory_caches (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), name TEXT NOT NULL,
 source_id TEXT NOT NULL UNIQUE, current_revision INTEGER NOT NULL CHECK(current_revision>0),
 UNIQUE(scope_id,name), UNIQUE(id,scope_id,source_id),
 FOREIGN KEY(source_id,scope_id) REFERENCES sources(id,scope_id),
 FOREIGN KEY(id,current_revision) REFERENCES cache_revisions(cache_id,revision) DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE cache_revisions (
 cache_id TEXT NOT NULL, scope_id TEXT NOT NULL, source_id TEXT NOT NULL, revision INTEGER NOT NULL,
 source_revision INTEGER NOT NULL, capacity_chars INTEGER NOT NULL CHECK(capacity_chars BETWEEN 64 AND 100000),
 auto_compress INTEGER NOT NULL CHECK(auto_compress IN (0,1)), compress_at REAL NOT NULL CHECK(compress_at BETWEEN .1 AND 1),
 compression_mode TEXT NOT NULL CHECK(compression_mode IN ('extractive','abstractive')),
 reason TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(cache_id,revision),
 FOREIGN KEY(cache_id,scope_id,source_id) REFERENCES memory_caches(id,scope_id,source_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE TABLE cache_compressions (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), scope_id TEXT NOT NULL, cache_id TEXT NOT NULL,
 from_revision INTEGER NOT NULL, to_revision INTEGER NOT NULL, to_source_revision INTEGER NOT NULL,
 archived_source_id TEXT NOT NULL, report_json TEXT NOT NULL,
 FOREIGN KEY(cache_id,from_revision) REFERENCES cache_revisions(cache_id,revision),
 FOREIGN KEY(cache_id,to_revision) REFERENCES cache_revisions(cache_id,revision),
 FOREIGN KEY(archived_source_id,scope_id) REFERENCES sources(id,scope_id)
);
CREATE TRIGGER cache_revision_no_update BEFORE UPDATE ON cache_revisions BEGIN SELECT RAISE(ABORT,'immutable cache revision'); END;
CREATE TRIGGER cache_revision_no_delete BEFORE DELETE ON cache_revisions BEGIN SELECT RAISE(ABORT,'immutable cache revision'); END;
CREATE TRIGGER cache_compression_no_update BEFORE UPDATE ON cache_compressions BEGIN SELECT RAISE(ABORT,'immutable compression'); END;
CREATE TRIGGER cache_compression_no_delete BEFORE DELETE ON cache_compressions BEGIN SELECT RAISE(ABORT,'immutable compression'); END;
