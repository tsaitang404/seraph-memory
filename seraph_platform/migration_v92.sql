-- Native approval discovery only; full immutable statements remain authority.
CREATE INDEX coalescence_extension_approval_receipts ON operations(
 workspace_id,json_extract(result_json,'$.scope_id'),json_extract(result_json,'$.request.extension_id'),principal_id,operation_id)
 WHERE CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.schema') END='seraph.coalescence-extension-approval/1';
