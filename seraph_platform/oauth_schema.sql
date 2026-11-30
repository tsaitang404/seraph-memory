CREATE TABLE oauth_metadata (key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE oauth_clients (
 id TEXT PRIMARY KEY,name TEXT NOT NULL,redirects_json TEXT NOT NULL,redirect_digest TEXT NOT NULL UNIQUE,
 auth_method TEXT NOT NULL CHECK(auth_method IN ('none','client_secret_post','client_secret_basic')),secret_hash TEXT,
 revision INTEGER NOT NULL,enabled INTEGER NOT NULL CHECK(enabled IN(0,1)),created_at REAL NOT NULL
);
CREATE TABLE oauth_requests (
 digest TEXT PRIMARY KEY,client_id TEXT NOT NULL REFERENCES oauth_clients(id),client_revision INTEGER NOT NULL,
 redirect_uri TEXT NOT NULL,challenge TEXT NOT NULL,state TEXT NOT NULL,resource TEXT NOT NULL,scopes_json TEXT NOT NULL,
 created_at REAL NOT NULL,expires_at REAL NOT NULL,completed INTEGER NOT NULL CHECK(completed IN(0,1))
);
CREATE TABLE oauth_codes (
 digest TEXT PRIMARY KEY,request_digest TEXT NOT NULL UNIQUE REFERENCES oauth_requests(digest),client_id TEXT NOT NULL REFERENCES oauth_clients(id),client_revision INTEGER NOT NULL,
 redirect_uri TEXT NOT NULL,challenge TEXT NOT NULL,resource TEXT NOT NULL,username TEXT NOT NULL REFERENCES accounts(username),account_revision INTEGER NOT NULL,
 principal_id TEXT NOT NULL,scopes_json TEXT NOT NULL,spaces_json TEXT NOT NULL,created_at REAL NOT NULL,expires_at REAL NOT NULL,consumed INTEGER NOT NULL CHECK(consumed IN(0,1))
);
CREATE TABLE oauth_families (
 id TEXT PRIMARY KEY,code_digest TEXT NOT NULL UNIQUE REFERENCES oauth_codes(digest),client_id TEXT NOT NULL REFERENCES oauth_clients(id),client_revision INTEGER NOT NULL,
 username TEXT NOT NULL REFERENCES accounts(username),account_revision INTEGER NOT NULL,principal_id TEXT NOT NULL,resource TEXT NOT NULL,
 scopes_json TEXT NOT NULL,spaces_json TEXT NOT NULL,created_at REAL NOT NULL,expires_at REAL NOT NULL,revoked INTEGER NOT NULL CHECK(revoked IN(0,1))
);
CREATE TABLE oauth_access (
 digest TEXT PRIMARY KEY,family_id TEXT NOT NULL REFERENCES oauth_families(id),scopes_json TEXT NOT NULL,created_at REAL NOT NULL,expires_at REAL NOT NULL
);
CREATE TABLE oauth_refresh (
 digest TEXT PRIMARY KEY,family_id TEXT NOT NULL REFERENCES oauth_families(id),scopes_json TEXT NOT NULL,created_at REAL NOT NULL,expires_at REAL NOT NULL,consumed INTEGER NOT NULL CHECK(consumed IN(0,1))
);
CREATE TABLE oauth_audit (
 id TEXT PRIMARY KEY,kind TEXT NOT NULL,client_id TEXT,username TEXT,family_id TEXT,created_at REAL NOT NULL
);

CREATE INDEX oauth_pending_expiry ON oauth_requests(expires_at,completed);
CREATE INDEX oauth_families_username_id ON oauth_families(username,id);
CREATE INDEX oauth_access_family ON oauth_access(family_id);
CREATE INDEX oauth_refresh_family ON oauth_refresh(family_id);
CREATE TRIGGER oauth_audit_no_update BEFORE UPDATE ON oauth_audit BEGIN SELECT RAISE(ABORT,'OAuth audit is append-only'); END;
CREATE TRIGGER oauth_audit_no_delete BEFORE DELETE ON oauth_audit BEGIN SELECT RAISE(ABORT,'OAuth audit is append-only'); END;
