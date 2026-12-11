-- Fast exact-assertion lookup of immutable endpoint approval bindings.
-- CASE preserves malformed unrelated legacy receipts without parsing their JSON.
CREATE INDEX endpoint_review_bindings ON operations(
 workspace_id,
 CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.scope_id') END,
 CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.request.assertion_id') END,
 CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.request.to_revision') END
) WHERE operation_id GLOB 'endpoint-review-binding:*';
