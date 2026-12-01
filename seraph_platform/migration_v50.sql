-- Append-only revisions after Core49's immutable first decision.
CREATE TABLE extraction_review_events (
 scope_id TEXT NOT NULL, job_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>=2),
 action TEXT NOT NULL CHECK(action IN ('dismiss','link_existing','reopen')),
 preview_digest TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 reason TEXT NOT NULL, source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 target_assertion_id TEXT, target_revision INTEGER, result_json TEXT NOT NULL,
 operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,job_id,ordinal,revision),
 FOREIGN KEY(scope_id,job_id,ordinal) REFERENCES extraction_review_resolutions(scope_id,job_id,ordinal),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id),
 FOREIGN KEY(target_assertion_id,target_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 CHECK((action IN ('dismiss','reopen') AND target_assertion_id IS NULL AND target_revision IS NULL) OR
       (action='link_existing' AND target_assertion_id IS NOT NULL AND target_revision IS NOT NULL))
);
CREATE TRIGGER extraction_review_event_transition BEFORE INSERT ON extraction_review_events
WHEN NEW.revision!=coalesce((SELECT max(revision) FROM extraction_review_events e
 WHERE e.scope_id=NEW.scope_id AND e.job_id=NEW.job_id AND e.ordinal=NEW.ordinal),1)+1
 OR CASE WHEN NEW.action='reopen' THEN
 coalesce((SELECT action FROM extraction_review_events e WHERE e.scope_id=NEW.scope_id AND e.job_id=NEW.job_id AND e.ordinal=NEW.ordinal ORDER BY revision DESC LIMIT 1),
 (SELECT action FROM extraction_review_resolutions r WHERE r.scope_id=NEW.scope_id AND r.job_id=NEW.job_id AND r.ordinal=NEW.ordinal))!='dismiss'
 ELSE coalesce((SELECT action FROM extraction_review_events e WHERE e.scope_id=NEW.scope_id AND e.job_id=NEW.job_id AND e.ordinal=NEW.ordinal ORDER BY revision DESC LIMIT 1),'')!='reopen' END
BEGIN SELECT RAISE(ABORT,'invalid extraction review transition'); END;
CREATE TRIGGER extraction_review_event_no_update BEFORE UPDATE ON extraction_review_events
BEGIN SELECT RAISE(ABORT,'immutable extraction review event'); END;
CREATE TRIGGER extraction_review_event_no_delete BEFORE DELETE ON extraction_review_events
BEGIN SELECT RAISE(ABORT,'immutable extraction review event'); END;
