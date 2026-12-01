CREATE TABLE vault_metadata (key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE upstream_credentials (
 reference TEXT PRIMARY KEY,guard_id TEXT NOT NULL UNIQUE,binding_json TEXT NOT NULL,guard_json TEXT NOT NULL,
 revision INTEGER NOT NULL,state TEXT NOT NULL CHECK(state IN ('ready','refreshing','authorizing','uncertain','reauth_required','revoked')),
 access_value TEXT,refresh_value TEXT,expires_at REAL NOT NULL,scopes_json TEXT NOT NULL
);
CREATE TABLE upstream_refresh_attempts (
 id TEXT PRIMARY KEY,reference TEXT NOT NULL REFERENCES upstream_credentials(reference),credential_revision INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('pending','succeeded','uncertain','reauth_required')),created_at REAL NOT NULL,finished_at REAL
);
CREATE UNIQUE INDEX one_pending_refresh ON upstream_refresh_attempts(reference) WHERE state='pending';
CREATE TABLE upstream_vault_events (id TEXT PRIMARY KEY,reference TEXT NOT NULL,kind TEXT NOT NULL,created_at REAL NOT NULL);
CREATE TRIGGER upstream_vault_events_no_update BEFORE UPDATE ON upstream_vault_events BEGIN SELECT RAISE(ABORT,'Vault audit is append-only'); END;
CREATE TRIGGER upstream_vault_events_no_delete BEFORE DELETE ON upstream_vault_events BEGIN SELECT RAISE(ABORT,'Vault audit is append-only'); END;

CREATE TABLE upstream_authorizations (
 id TEXT PRIMARY KEY,reference TEXT NOT NULL REFERENCES upstream_credentials(reference),credential_revision INTEGER NOT NULL,
 binding_json TEXT NOT NULL,metadata_digest TEXT NOT NULL,callback TEXT NOT NULL,scopes_json TEXT NOT NULL,
 verifier TEXT NOT NULL,state_value TEXT NOT NULL,expires_at REAL NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('pending','exchanging','succeeded','denied','cancelled','expired','uncertain')),finished_at REAL
);
CREATE UNIQUE INDEX one_pending_authorization ON upstream_authorizations(reference) WHERE state IN ('pending','exchanging');
