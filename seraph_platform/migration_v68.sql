-- Identity inheritance uses the same canonical view for every reader.
-- The host callback verifies native receipts and flattened roots in this snapshot.
DROP VIEW active_assertion_evidence;
CREATE VIEW active_assertion_evidence AS
 SELECT e.* FROM assertion_evidence e
 WHERE NOT EXISTS(SELECT 1 FROM evidence_contributions c WHERE c.scope_id=e.scope_id
  AND c.assertion_id=e.assertion_id AND c.assertion_revision=e.assertion_revision
  AND c.source_id=e.source_id AND c.source_revision=e.source_revision)
 OR EXISTS(SELECT 1 FROM evidence_contributions c WHERE c.scope_id=e.scope_id
  AND c.assertion_id=e.assertion_id AND c.assertion_revision=e.assertion_revision
  AND c.source_id=e.source_id AND c.source_revision=e.source_revision
  AND NOT EXISTS(SELECT 1 FROM evidence_contribution_withdrawals w WHERE w.contribution_id=c.id)
  AND CASE WHEN EXISTS(SELECT 1 FROM evidence_identity_derivations h WHERE h.contribution_id=c.id)
   THEN seraph_identity_evidence_active(c.scope_id,c.id) ELSE 1 END=1);
CREATE TRIGGER read_evidence_track_evidence_identity_derivations_insert AFTER INSERT ON evidence_identity_derivations BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_identity_derivations_update AFTER UPDATE ON evidence_identity_derivations BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_identity_derivations_delete AFTER DELETE ON evidence_identity_derivations BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_identity_roots_insert AFTER INSERT ON evidence_identity_roots BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_identity_roots_update AFTER UPDATE ON evidence_identity_roots BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_identity_roots_delete AFTER DELETE ON evidence_identity_roots BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_identity_seals_insert AFTER INSERT ON evidence_identity_seals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_identity_seals_update AFTER UPDATE ON evidence_identity_seals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_identity_seals_delete AFTER DELETE ON evidence_identity_seals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_operations_insert AFTER INSERT ON operations WHEN (json_valid(NEW.result_json) AND json_extract(NEW.result_json,'$.schema')='seraph.evidence-identity-registration/1') BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_operations_update AFTER UPDATE ON operations WHEN (json_valid(OLD.result_json) AND json_extract(OLD.result_json,'$.schema')='seraph.evidence-identity-registration/1') OR (json_valid(NEW.result_json) AND json_extract(NEW.result_json,'$.schema')='seraph.evidence-identity-registration/1') BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_operations_delete AFTER DELETE ON operations WHEN (json_valid(OLD.result_json) AND json_extract(OLD.result_json,'$.schema')='seraph.evidence-identity-registration/1') BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
UPDATE read_evidence_meta SET state='building' WHERE id=1;
