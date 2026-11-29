-- Evidence spans for successfully ingested extraction claims; rejected proposals stay in job reports.
CREATE TABLE extraction_claims (
 job_id TEXT NOT NULL REFERENCES jobs(id), ordinal INTEGER NOT NULL, scope_id TEXT NOT NULL,
 assertion_id TEXT NOT NULL, assertion_revision INTEGER NOT NULL, source_id TEXT NOT NULL,
 source_revision INTEGER NOT NULL, span_start INTEGER NOT NULL CHECK(span_start>=0),
 span_end INTEGER NOT NULL CHECK(span_end>span_start), quote_digest TEXT NOT NULL,
 PRIMARY KEY(job_id,ordinal),
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE INDEX extraction_assertion_provenance ON extraction_claims(assertion_id,assertion_revision);
CREATE TRIGGER extraction_claim_no_update BEFORE UPDATE ON extraction_claims BEGIN SELECT RAISE(ABORT,'immutable extraction evidence'); END;
CREATE TRIGGER extraction_claim_no_delete BEFORE DELETE ON extraction_claims BEGIN SELECT RAISE(ABORT,'immutable extraction evidence'); END;
