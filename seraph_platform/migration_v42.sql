-- Non-secret, immutable authorization identity per existing upstream revision.
CREATE TABLE gateway_authorization_bindings (
 scope_id TEXT NOT NULL,upstream_id TEXT NOT NULL,upstream_revision INTEGER NOT NULL,
 reference TEXT NOT NULL,resource TEXT NOT NULL,grant_id TEXT NOT NULL,
 client_binding_digest TEXT NOT NULL,guard_digest TEXT NOT NULL,
 owner_principal_id TEXT NOT NULL REFERENCES principals(id),operation_id TEXT NOT NULL,created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,upstream_id,upstream_revision),
 FOREIGN KEY(scope_id,upstream_id,upstream_revision) REFERENCES gateway_upstream_revisions(scope_id,upstream_id,revision)
);
CREATE INDEX gateway_authorization_reference ON gateway_authorization_bindings(reference);
CREATE TRIGGER gateway_authorization_bindings_no_update BEFORE UPDATE ON gateway_authorization_bindings BEGIN SELECT RAISE(ABORT,'Authorization bindings are immutable'); END;
CREATE TRIGGER gateway_authorization_bindings_no_delete BEFORE DELETE ON gateway_authorization_bindings BEGIN SELECT RAISE(ABORT,'Authorization bindings are immutable'); END;
