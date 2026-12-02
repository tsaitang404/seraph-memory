-- Withdraw a known producer contribution, never delete retained evidence.
CREATE TABLE evidence_contribution_withdrawals (
 contribution_id TEXT NOT NULL PRIMARY KEY REFERENCES evidence_producer_bindings(contribution_id),
 workspace_id TEXT NOT NULL REFERENCES workspaces(id),
 scope_id TEXT NOT NULL REFERENCES scopes(id),
 principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL,
 preview_digest TEXT NOT NULL,
 reason TEXT NOT NULL,
 created_at REAL NOT NULL,
 UNIQUE(workspace_id,principal_id,operation_id),
 FOREIGN KEY(workspace_id,principal_id,operation_id) REFERENCES operations(workspace_id,principal_id,operation_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE TRIGGER evidence_withdrawals_valid_context BEFORE INSERT ON evidence_contribution_withdrawals
WHEN NOT EXISTS(SELECT 1 FROM evidence_contributions c JOIN principals p ON p.id=NEW.principal_id
 WHERE c.id=NEW.contribution_id AND c.scope_id=NEW.scope_id AND c.workspace_id=NEW.workspace_id AND p.workspace_id=NEW.workspace_id)
BEGIN SELECT RAISE(ABORT,'invalid evidence withdrawal context'); END;
CREATE TRIGGER evidence_withdrawals_no_update BEFORE UPDATE ON evidence_contribution_withdrawals
BEGIN SELECT RAISE(ABORT,'immutable evidence withdrawal'); END;
CREATE TRIGGER evidence_withdrawals_no_delete BEFORE DELETE ON evidence_contribution_withdrawals
BEGIN SELECT RAISE(ABORT,'immutable evidence withdrawal'); END;
CREATE VIEW active_assertion_evidence AS
 SELECT e.* FROM assertion_evidence e
 WHERE NOT EXISTS(SELECT 1 FROM evidence_contributions c WHERE c.scope_id=e.scope_id
  AND c.assertion_id=e.assertion_id AND c.assertion_revision=e.assertion_revision
  AND c.source_id=e.source_id AND c.source_revision=e.source_revision)
 OR EXISTS(SELECT 1 FROM evidence_contributions c WHERE c.scope_id=e.scope_id
  AND c.assertion_id=e.assertion_id AND c.assertion_revision=e.assertion_revision
  AND c.source_id=e.source_id AND c.source_revision=e.source_revision
  AND NOT EXISTS(SELECT 1 FROM evidence_contribution_withdrawals w WHERE w.contribution_id=c.id));
