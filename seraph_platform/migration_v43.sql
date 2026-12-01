-- Existing bindings remain active. Suspension is explicit, immutable per revision.
ALTER TABLE gateway_authorization_bindings ADD COLUMN state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','suspended'));
