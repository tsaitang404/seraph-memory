-- Bind configuration documents and delivery attempts to one registered Hermes instance.
ALTER TABLE plugin_documents ADD COLUMN instance_id TEXT;
ALTER TABLE plugin_sync_attempts ADD COLUMN instance_id TEXT;
UPDATE plugin_documents
SET instance_id=(SELECT i.id FROM hermes_instances i
                 WHERE i.scope_id=plugin_documents.scope_id
                   AND i.profile_id=plugin_documents.profile_id)
WHERE instance_id IS NULL;
UPDATE plugin_sync_attempts
SET instance_id=(SELECT d.instance_id FROM plugin_documents d WHERE d.id=plugin_sync_attempts.document_id)
WHERE instance_id IS NULL;
CREATE INDEX plugin_documents_instance ON plugin_documents(scope_id,instance_id,id);
CREATE INDEX plugin_attempts_instance ON plugin_sync_attempts(scope_id,instance_id,created_at);
