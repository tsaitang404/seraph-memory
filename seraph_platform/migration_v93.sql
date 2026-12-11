-- Scope and exact pending-source request history; native task proof is still required.
CREATE INDEX evidence_source_review_history_events ON outbox(scope_id,aggregate_id,sequence,operation_id)
 WHERE aggregate_type='coalescence_extension'
 AND event_type IN ('assertion.evidence_source_review_requested','assertion.evidence_source_reevaluation_requested');
