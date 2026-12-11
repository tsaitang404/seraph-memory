-- Lookup aids only; native immutable receipts remain the authority.
CREATE INDEX verification_resumption_events ON outbox(scope_id,aggregate_id,aggregate_revision)
 WHERE aggregate_type='verification' AND event_type='verification.resumed';
CREATE INDEX verification_resumption_receipts ON operations(workspace_id,operation_id,
 CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.job_id') END,
 CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.fencing_token') END)
 WHERE CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.schema') END='seraph.verification-resume/1';
