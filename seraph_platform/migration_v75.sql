-- Controlled leaf rebuild: preserve all withdrawal rows without disabling foreign keys.
CREATE TABLE evidence_withdrawal_candidate AS SELECT * FROM evidence_contribution_withdrawals;
DROP TABLE evidence_contribution_withdrawals;
CREATE TABLE evidence_contribution_withdrawals (
 contribution_id TEXT NOT NULL PRIMARY KEY REFERENCES evidence_contributions(id),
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
INSERT INTO evidence_contribution_withdrawals SELECT * FROM evidence_withdrawal_candidate;
DROP TABLE evidence_withdrawal_candidate;
CREATE TRIGGER read_evidence_track_evidence_contribution_withdrawals_delete AFTER DELETE ON evidence_contribution_withdrawals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_contribution_withdrawals_insert AFTER INSERT ON evidence_contribution_withdrawals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_contribution_withdrawals_update AFTER UPDATE ON evidence_contribution_withdrawals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER "read_mutation_track_evidence_contribution_withdrawals_delete" AFTER DELETE ON "evidence_contribution_withdrawals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_contribution_withdrawals','DELETE'); END;
CREATE TRIGGER "read_mutation_track_evidence_contribution_withdrawals_insert" AFTER INSERT ON "evidence_contribution_withdrawals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_contribution_withdrawals','INSERT'); END;
CREATE TRIGGER "read_mutation_track_evidence_contribution_withdrawals_update" AFTER UPDATE ON "evidence_contribution_withdrawals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_contribution_withdrawals','UPDATE'); END;
CREATE TRIGGER evidence_withdrawals_valid_context BEFORE INSERT ON evidence_contribution_withdrawals
WHEN NOT EXISTS(SELECT 1 FROM evidence_contributions c JOIN principals p ON p.id=NEW.principal_id
 WHERE c.id=NEW.contribution_id AND c.scope_id=NEW.scope_id AND c.workspace_id=NEW.workspace_id AND p.workspace_id=NEW.workspace_id
 AND (EXISTS(SELECT 1 FROM evidence_producer_bindings b WHERE b.contribution_id=c.id)
 OR (p.admin=1 AND c.origin_kind IN ('assertion.create','assertion.revise')
 AND NOT EXISTS(SELECT 1 FROM evidence_identity_derivations d WHERE d.contribution_id=c.id)
 AND length(c.id)=67 AND substr(c.id,1,3)='ec:'
 AND EXISTS(SELECT 1 FROM operations o JOIN principals a ON a.id=c.principal_id
 WHERE o.workspace_id=c.workspace_id AND o.principal_id=c.principal_id AND o.operation_id=c.operation_id
 AND a.workspace_id=c.workspace_id AND length(CAST(o.result_json AS BLOB))<=16384
 AND CASE WHEN json_valid(o.result_json) THEN
 json_type(o.result_json)='object' AND (SELECT count(*) FROM json_each(o.result_json))=2
 AND json_extract(o.result_json,'$.assertion_id')=c.assertion_id
 AND json_type(o.result_json,'$.revision')='integer'
 AND json_extract(o.result_json,'$.revision')=c.assertion_revision ELSE 0 END))))
BEGIN SELECT RAISE(ABORT,'invalid evidence withdrawal context'); END;
CREATE TRIGGER evidence_withdrawals_no_update BEFORE UPDATE ON evidence_contribution_withdrawals
BEGIN SELECT RAISE(ABORT,'immutable evidence withdrawal'); END;
CREATE TRIGGER evidence_withdrawals_no_delete BEFORE DELETE ON evidence_contribution_withdrawals
BEGIN SELECT RAISE(ABORT,'immutable evidence withdrawal'); END;
