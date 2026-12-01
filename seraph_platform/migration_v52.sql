-- Private, grounded resident-summary projections; never independent knowledge sources.
CREATE TABLE resident_summary_requests (
 job_id TEXT PRIMARY KEY REFERENCES jobs(id), request_key TEXT NOT NULL UNIQUE, scope_id TEXT NOT NULL REFERENCES scopes(id),
 principal_id TEXT NOT NULL REFERENCES principals(id), generation INTEGER NOT NULL CHECK(generation>0),
 pin_revision INTEGER NOT NULL CHECK(pin_revision>0), snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
 snapshot_digest TEXT NOT NULL, target_chars INTEGER NOT NULL CHECK(target_chars BETWEEN 64 AND 100000),
 mode TEXT NOT NULL CHECK(mode IN ('extractive','abstractive')), model_revision INTEGER NOT NULL CHECK(model_revision>0),
 skill_json TEXT NOT NULL CHECK(json_valid(skill_json)), created_at REAL NOT NULL,
 UNIQUE(scope_id,principal_id,generation), UNIQUE(job_id,scope_id,principal_id), UNIQUE(job_id,scope_id),
 FOREIGN KEY(scope_id,principal_id,pin_revision) REFERENCES context_pin_revisions(scope_id,principal_id,revision),
 FOREIGN KEY(scope_id,model_revision) REFERENCES model_configurations(scope_id,revision)
);
CREATE TABLE resident_summary_evidence (
 job_id TEXT NOT NULL REFERENCES resident_summary_requests(job_id), scope_id TEXT NOT NULL,
 source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 PRIMARY KEY(job_id,source_id,source_revision),
 FOREIGN KEY(job_id,scope_id) REFERENCES resident_summary_requests(job_id,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE INDEX resident_evidence_source ON resident_summary_evidence(scope_id,source_id,source_revision);
CREATE TABLE resident_summaries (
 job_id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, principal_id TEXT NOT NULL,
 content TEXT NOT NULL, report_json TEXT NOT NULL CHECK(json_valid(report_json)), created_at REAL NOT NULL,
 UNIQUE(job_id,scope_id,principal_id),
 FOREIGN KEY(job_id,scope_id,principal_id) REFERENCES resident_summary_requests(job_id,scope_id,principal_id)
);
CREATE TABLE resident_summary_heads (
 scope_id TEXT NOT NULL REFERENCES scopes(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 job_id TEXT NOT NULL, PRIMARY KEY(scope_id,principal_id),
 FOREIGN KEY(job_id,scope_id,principal_id) REFERENCES resident_summaries(job_id,scope_id,principal_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE TRIGGER resident_request_no_update BEFORE UPDATE ON resident_summary_requests
BEGIN SELECT RAISE(ABORT,'immutable resident request'); END;
CREATE TRIGGER resident_request_no_delete BEFORE DELETE ON resident_summary_requests
BEGIN SELECT RAISE(ABORT,'immutable resident request'); END;
CREATE TRIGGER resident_evidence_no_update BEFORE UPDATE ON resident_summary_evidence
BEGIN SELECT RAISE(ABORT,'immutable resident evidence'); END;
CREATE TRIGGER resident_evidence_no_delete BEFORE DELETE ON resident_summary_evidence
BEGIN SELECT RAISE(ABORT,'immutable resident evidence'); END;
CREATE TRIGGER resident_result_no_update BEFORE UPDATE ON resident_summaries
BEGIN SELECT RAISE(ABORT,'immutable resident summary'); END;
CREATE TRIGGER resident_result_no_delete BEFORE DELETE ON resident_summaries
BEGIN SELECT RAISE(ABORT,'immutable resident summary'); END;

CREATE TRIGGER resident_request_binding BEFORE INSERT ON resident_summary_requests
WHEN NOT EXISTS (SELECT 1 FROM jobs j WHERE j.id=NEW.job_id AND j.scope_id=NEW.scope_id
 AND j.kind='memory.resident_summary' AND json_extract(j.payload_json,'$.resident_summary_request')=NEW.request_key)
 OR NEW.generation!=coalesce((SELECT max(generation) FROM resident_summary_requests r
 WHERE r.scope_id=NEW.scope_id AND r.principal_id=NEW.principal_id),0)+1
BEGIN SELECT RAISE(ABORT,'invalid resident request binding'); END;
