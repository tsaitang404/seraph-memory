-- Bound latest-review lookup to the selected assertion revision, including
-- unreviewed current L2 revisions with long historical L3 review streams.
CREATE INDEX review_assertion_revision ON review_revisions(assertion_id,assertion_revision,revision);
