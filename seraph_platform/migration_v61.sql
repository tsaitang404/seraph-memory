-- Rebuildable canonical read-body metadata. Never a knowledge or authority table.
CREATE TABLE read_payload_meta (
 id INTEGER PRIMARY KEY CHECK(id=1), format INTEGER NOT NULL CHECK(format=1),
 state TEXT NOT NULL CHECK(state IN ('building','ready')),
 generation INTEGER NOT NULL CHECK(generation>=0), normalization TEXT NOT NULL
);
INSERT INTO read_payload_meta VALUES(1,1,'building',0,'');
CREATE TABLE read_body_payloads (
 scope_id TEXT NOT NULL, assertion_id TEXT NOT NULL, assertion_revision INTEGER NOT NULL CHECK(typeof(assertion_revision)='integer' AND assertion_revision>0),
 format TEXT NOT NULL CHECK(format='seraph.read-body/1'), normalization TEXT NOT NULL,
 input_sha256 TEXT NOT NULL CHECK(length(input_sha256)=64),
 credential_content INTEGER NOT NULL CHECK(credential_content IN (0,1)),
 canonical_json TEXT, canonical_sha256 TEXT, text TEXT, predicate TEXT, body_lexical_text TEXT,
 subject_id TEXT, object_entity_id TEXT, valid_from TEXT, valid_until TEXT,
 PRIMARY KEY(scope_id,assertion_id,assertion_revision),
 CHECK((credential_content=1 AND canonical_json IS NULL AND canonical_sha256 IS NULL AND text IS NULL AND predicate IS NULL AND body_lexical_text IS NULL AND subject_id IS NULL AND object_entity_id IS NULL AND valid_from IS NULL AND valid_until IS NULL)
 OR (credential_content=0 AND canonical_json IS NOT NULL AND canonical_sha256 IS NOT NULL AND length(canonical_sha256)=64 AND text IS NOT NULL AND predicate IS NOT NULL AND body_lexical_text IS NOT NULL))
);
CREATE TRIGGER read_payload_canonical_dirty AFTER UPDATE OF generation ON lexical_canonical_generation WHEN new.generation!=old.generation BEGIN
 UPDATE read_payload_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_payload_insert_dirty AFTER INSERT ON read_body_payloads BEGIN
 UPDATE read_payload_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_payload_update_dirty AFTER UPDATE ON read_body_payloads BEGIN
 UPDATE read_payload_meta SET state='building' WHERE id=1;
END;
CREATE TRIGGER read_payload_delete_dirty AFTER DELETE ON read_body_payloads BEGIN
 UPDATE read_payload_meta SET state='building' WHERE id=1;
END;
