-- Explicit final decisions over preserved extraction proposals; original reports stay intact.
CREATE TABLE extraction_review_resolutions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), job_id TEXT NOT NULL REFERENCES jobs(id),
 ordinal INTEGER NOT NULL CHECK(ordinal BETWEEN 0 AND 99),
 action TEXT NOT NULL CHECK(action IN ('dismiss','link_existing')),
 preview_digest TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 reason TEXT NOT NULL, source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 target_assertion_id TEXT, target_revision INTEGER, result_json TEXT NOT NULL,
 operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,job_id,ordinal),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id),
 FOREIGN KEY(target_assertion_id,target_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 CHECK((action='dismiss' AND target_assertion_id IS NULL AND target_revision IS NULL) OR
       (action='link_existing' AND target_assertion_id IS NOT NULL AND target_revision IS NOT NULL))
);
CREATE TRIGGER extraction_review_resolution_insert_guard BEFORE INSERT ON extraction_review_resolutions
WHEN NOT EXISTS (SELECT 1 FROM jobs j,json_each(j.result_json,'$.review') r
 WHERE j.id=NEW.job_id AND j.scope_id=NEW.scope_id AND j.kind='knowledge.extract'
 AND j.state='succeeded' AND json_extract(r.value,'$.ordinal')=NEW.ordinal)
BEGIN SELECT RAISE(ABORT,'preserved extraction proposal required'); END;
CREATE TRIGGER extraction_review_resolution_no_update BEFORE UPDATE ON extraction_review_resolutions
BEGIN SELECT RAISE(ABORT,'immutable extraction review resolution'); END;
CREATE TRIGGER extraction_review_resolution_no_delete BEFORE DELETE ON extraction_review_resolutions
BEGIN SELECT RAISE(ABORT,'immutable extraction review resolution'); END;
