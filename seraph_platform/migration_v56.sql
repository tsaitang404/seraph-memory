-- Canonical subject lookup for structural checks, including index-off fallback.
CREATE INDEX assertion_subject_revisions ON assertion_revisions(scope_id,json_extract(body_json,'$.subject_id'),assertion_id,revision);
