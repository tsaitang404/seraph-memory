-- Preserve all history; admit linked reopening only with exact native withdrawal proof.
DROP TRIGGER extraction_review_event_transition;
CREATE TRIGGER extraction_review_event_transition BEFORE INSERT ON extraction_review_events
WHEN NEW.revision!=coalesce((SELECT max(revision) FROM extraction_review_events e
 WHERE e.scope_id=NEW.scope_id AND e.job_id=NEW.job_id AND e.ordinal=NEW.ordinal),1)+1
 OR CASE WHEN NEW.action='reopen' THEN
 coalesce((SELECT action FROM extraction_review_events e WHERE e.scope_id=NEW.scope_id AND e.job_id=NEW.job_id AND e.ordinal=NEW.ordinal ORDER BY revision DESC LIMIT 1),
 (SELECT action FROM extraction_review_resolutions r WHERE r.scope_id=NEW.scope_id AND r.job_id=NEW.job_id AND r.ordinal=NEW.ordinal))!='dismiss'
 AND seraph_linked_reopen_proven(NEW.scope_id,NEW.job_id,NEW.ordinal)!=1
 ELSE coalesce((SELECT action FROM extraction_review_events e WHERE e.scope_id=NEW.scope_id AND e.job_id=NEW.job_id AND e.ordinal=NEW.ordinal ORDER BY revision DESC LIMIT 1),'')!='reopen' END
BEGIN SELECT RAISE(ABORT,'invalid extraction review transition'); END;
