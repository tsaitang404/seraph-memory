-- Lookup aids only: exact native receipts remain the append authority.
CREATE INDEX coalescence_extension_application_events ON outbox(scope_id,aggregate_id,aggregate_revision,sequence,operation_id)
 WHERE aggregate_type='coalescence_extension_application' AND event_type='assertion.coalescence_extension_registered';
CREATE INDEX coalescence_extension_application_receipts ON operations(workspace_id,operation_id,principal_id)
 WHERE CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.schema') END='seraph.coalescence-extension-registration/1';
