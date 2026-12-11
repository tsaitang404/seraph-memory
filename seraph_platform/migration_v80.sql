-- Ordered cursor pages and insertion frontier for bounded extraction refresh.
CREATE INDEX extraction_refresh_candidates ON jobs(scope_id,id) WHERE kind='knowledge.extract' AND state IN ('queued','retry_wait','running','superseded');
CREATE INDEX extraction_refresh_frontier ON jobs(scope_id) WHERE kind='knowledge.extract';
