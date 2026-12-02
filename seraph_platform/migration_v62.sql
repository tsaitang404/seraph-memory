-- Rebuildable evidence identities; never authorization or source eligibility.
CREATE TABLE read_evidence_generation (id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL CHECK(typeof(generation)='integer' AND generation>=0));
INSERT INTO read_evidence_generation VALUES(1,0);
CREATE TABLE read_evidence_meta (id INTEGER PRIMARY KEY CHECK(id=1),format INTEGER NOT NULL CHECK(format=1),state TEXT NOT NULL CHECK(state IN ('building','ready')),generation INTEGER NOT NULL CHECK(typeof(generation)='integer' AND generation>=0));
INSERT INTO read_evidence_meta VALUES(1,1,'building',0);
CREATE TABLE read_evidence_payloads (
 scope_id TEXT NOT NULL CHECK(typeof(scope_id)='text' AND length(CAST(scope_id AS BLOB))>0),assertion_id TEXT NOT NULL CHECK(typeof(assertion_id)='text' AND length(CAST(assertion_id AS BLOB))>0),
 assertion_revision INTEGER NOT NULL CHECK(typeof(assertion_revision)='integer' AND assertion_revision>0),
 edge_count INTEGER NOT NULL CHECK(typeof(edge_count)='integer' AND edge_count>=0),source_id TEXT,source_revision INTEGER,
 PRIMARY KEY(scope_id,assertion_id,assertion_revision),
 CHECK((edge_count=1 AND source_id IS NOT NULL AND typeof(source_id)='text' AND length(CAST(source_id AS BLOB))>0 AND source_revision IS NOT NULL AND typeof(source_revision)='integer' AND source_revision>0)
 OR (edge_count!=1 AND source_id IS NULL AND source_revision IS NULL))
);
CREATE TRIGGER read_evidence_track_assertion_revisions_insert AFTER INSERT ON assertion_revisions BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_assertion_revisions_update AFTER UPDATE ON assertion_revisions BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_assertion_revisions_delete AFTER DELETE ON assertion_revisions BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_assertion_evidence_insert AFTER INSERT ON assertion_evidence BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_assertion_evidence_update AFTER UPDATE ON assertion_evidence BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_assertion_evidence_delete AFTER DELETE ON assertion_evidence BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_contributions_insert AFTER INSERT ON evidence_contributions BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_contributions_update AFTER UPDATE ON evidence_contributions BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_track_evidence_contributions_delete AFTER DELETE ON evidence_contributions BEGIN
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
CREATE TRIGGER read_evidence_track_evidence_contribution_withdrawals_delete AFTER DELETE ON evidence_contribution_withdrawals BEGIN
 UPDATE read_evidence_generation SET generation=generation+1 WHERE id=1;
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_payload_insert_dirty AFTER INSERT ON read_evidence_payloads BEGIN
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_payload_update_dirty AFTER UPDATE ON read_evidence_payloads BEGIN
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_payload_delete_dirty AFTER DELETE ON read_evidence_payloads BEGIN
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_generation_insert_dirty AFTER INSERT ON read_evidence_generation BEGIN
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_generation_update_dirty AFTER UPDATE ON read_evidence_generation BEGIN
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_evidence_generation_delete_dirty AFTER DELETE ON read_evidence_generation BEGIN
 UPDATE read_evidence_meta SET state='building' WHERE id=1;
END;
