CREATE TABLE upstream_grants_metadata (key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE upstream_grant_revisions (
 generation TEXT PRIMARY KEY,reference TEXT NOT NULL REFERENCES upstream_credentials(reference),
 credential_revision INTEGER NOT NULL,created_at REAL NOT NULL,
 UNIQUE(reference,generation),UNIQUE(reference,credential_revision)
);
CREATE TABLE upstream_grant_heads (
 reference TEXT PRIMARY KEY REFERENCES upstream_credentials(reference),generation TEXT NOT NULL,
 FOREIGN KEY(reference,generation) REFERENCES upstream_grant_revisions(reference,generation)
);
CREATE TRIGGER upstream_grants_no_update BEFORE UPDATE ON upstream_grant_revisions BEGIN SELECT RAISE(ABORT,'Grant identities are immutable'); END;
CREATE TRIGGER upstream_grants_no_delete BEFORE DELETE ON upstream_grant_revisions BEGIN SELECT RAISE(ABORT,'Grant identities are immutable'); END;
CREATE TRIGGER upstream_credentials_grant_writer_insert BEFORE INSERT ON upstream_credentials BEGIN SELECT CASE WHEN seraph_upstream_grants_writer()!=1 THEN RAISE(ABORT,'Grant-aware writer required') END; END;
CREATE TRIGGER upstream_credentials_grant_writer_update BEFORE UPDATE ON upstream_credentials BEGIN SELECT CASE WHEN seraph_upstream_grants_writer()!=1 THEN RAISE(ABORT,'Grant-aware writer required') END; END;
CREATE TRIGGER upstream_credentials_grant_writer_delete BEFORE DELETE ON upstream_credentials BEGIN SELECT CASE WHEN seraph_upstream_grants_writer()!=1 THEN RAISE(ABORT,'Grant-aware writer required') END; END;
