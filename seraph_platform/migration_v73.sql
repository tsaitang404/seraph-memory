-- Include historical reconciliation in the existing exact-assertion task fence.
-- No job payload, state, identity or receipt is rewritten.
DROP INDEX evidence_task_targets;
CREATE INDEX evidence_task_targets ON jobs(scope_id,json_extract(payload_json,'$.assertion_id'),kind,state) WHERE state IN ('queued','running','retry_wait') AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile');
