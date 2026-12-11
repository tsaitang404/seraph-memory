-- Scoped metadata-only entity-execution parent lookup; no task rewriting.
CREATE INDEX adjustment_entity_parent ON jobs(scope_id,CASE WHEN length(CAST(payload_json AS BLOB))<=262144 THEN CASE WHEN json_valid(payload_json) THEN CASE WHEN json_type(payload_json,'$.assessment_job_id')='text' THEN json_extract(payload_json,'$.assessment_job_id') END END END,id) WHERE kind='knowledge.adjust-entity';
