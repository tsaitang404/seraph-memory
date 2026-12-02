-- Exact revision evidence-event epochs without a scope-wide event scan.
CREATE INDEX evidence_task_epoch ON outbox(scope_id,aggregate_id,aggregate_revision,sequence) WHERE aggregate_type='assertion' AND event_type IN ('evidence.attached','evidence.contribution_withdrawn');
CREATE INDEX evidence_task_targets ON jobs(scope_id,json_extract(payload_json,'$.assertion_id'),kind,state) WHERE state IN ('queued','running','retry_wait') AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate');
