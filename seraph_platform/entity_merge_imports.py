"""Bounded immutable import-provenance retention contract, never remote rebinding."""
import hashlib,json
from .core import fail,PlatformError
from .entity_reference_inventory import quoted

IMPORT_COLUMNS={
 'plugin_revisions':'scope_id plugin_id revision manifest_digest enabled grants_json config_json reason principal_id operation_id created_at',
 'plugin_heads':'scope_id plugin_id revision',
 'plugin_runtime_state':'scope_id plugin_id key value_json',
 'import_batches':'id workspace_id scope_id instance_id input_digest state principal_id created_at rolled_back_at metadata_json data_digest report_json',
 'import_items':'batch_id ordinal kind legacy_id record_digest record_json status reason_code',
 'legacy_refs':'batch_id scope_id kind legacy_id part entity_id assertion_id source_id',
 'trilium_notes':'batch_id note_id scope_id source_id metadata_json',
 'trilium_bindings':'batch_id note_id scope_id target_kind target_id entity_id assertion_id',
 'legacy_fact_entity_links':'batch_id scope_id assertion_id entity_id',
 'legacy_tool_facts':'scope_id instance_id fact_id source_id metadata_json content_hash principal_id operation_id created_at',
 'legacy_tool_fact_parts':'scope_id instance_id fact_id part assertion_id',
 'legacy_fact_withdrawals':'scope_id instance_id fact_id source_id reason principal_id operation_id created_at',
 'legacy_fact_withdrawal_sources':'scope_id instance_id fact_id source_id',
 'legacy_fact_edits':'scope_id instance_id fact_id revision source_id metadata_json historical principal_id operation_id created_at',
 'legacy_fact_edit_parts':'scope_id instance_id fact_id revision part assertion_id',
 'legacy_fact_superseded_sources':'scope_id source_id instance_id fact_id edit_revision',
 'trilium_adoptions':'id scope_id instance_id entity_id note_id configuration_revision configuration_json platform_version_json document_json expected_blob_id expected_content target_content content_digest reason principal_id operation_id created_at',
 'trilium_adoption_attempts':'id adoption_id scope_id principal_id operation_id created_at',
 'trilium_adoption_confirmations':'adoption_id scope_id mapping_id remote_blob_id principal_id operation_id created_at',
 'trilium_adoption_cancellations':'adoption_id scope_id reason principal_id operation_id created_at',
 'trilium_connection_revisions':'scope_id instance_id revision config_json config_digest principal_id operation_id reason created_at',
 'trilium_connection_heads':'scope_id instance_id revision',
 'trilium_sync_sources':'source_id scope_id mapping_id plan_id',
 'trilium_sync_html_observations':'plan_id scope_id content content_hash codec_schema',
 'trilium_write_intents':'id scope_id plan_id mapping_id mapping_revision instance_id configuration_revision binding_id platform_version_json note_id expected_blob_id expected_content target_content content_digest principal_id operation_id reason created_at',
 'trilium_push_attempts':'id scope_id intent_id principal_id operation_id created_at',
 'trilium_push_observations':'attempt_id revision scope_id state observation_json error_code principal_id created_at',
 'trilium_sync_maps':'id scope_id batch_id instance_id entity_id note_id revision',
 'trilium_sync_baselines':'mapping_id revision scope_id document_json remote_revision manual_hash principal_id operation_id created_at',
 'trilium_sync_plans':'id mapping_id mapping_revision scope_id platform_version_json note_document_json manual_html remote_revision plan_json principal_id operation_id created_at',
 'legacy_http_revisions':'scope_id instance_id note_id revision source_id source_revision payload_digest title tags parent_source_id parent_source_revision principal_id operation_id created_at',
 'legacy_http_heads':'scope_id instance_id note_id revision',
 'knowledge_feedback':'id scope_id assertion_id assertion_revision kind reason principal_id operation_id created_at',
 'migration_decision_events':'id batch_id scope_id review_id revision action target_entity_id previous_event_id document_digest decision_json principal_id created_at',
 'migration_decision_heads':'batch_id review_id event_id',
 'migration_review_holds':'batch_id scope_id review_id ledger_kind legacy_id ledger_ordinal record_digest source_id report_digest reviewer reason evidence_ref operation_id principal_id created_at',
 'migration_review_resolutions':'batch_id scope_id review_id disposition record_digest source_id source_revision document_digest reviewer reason evidence_json operation_id principal_id created_at',
}
IMPORT_COLUMNS.update({
 'trilium_note_selection_revisions':'scope_id canonical_entity_id instance_id revision action mapping_id preferred_mapping_id request_json plan_json principal_id operation_id created_at',
 # Passive transition metadata has no entity endpoints. Retain exact schema
 # and all rows in the bounded merge/compensation fingerprint, like reports.
 'extraction_job_events':'sequence scope_id job_id event attempt at error_code',
 'extraction_claims':'job_id ordinal scope_id assertion_id assertion_revision source_id source_revision span_start span_end quote_digest',
 'extraction_review_resolutions':'scope_id job_id ordinal action preview_digest principal_id reason source_id source_revision target_assertion_id target_revision result_json operation_id created_at',
 'extraction_review_events':'scope_id job_id ordinal revision action preview_digest principal_id reason source_id source_revision target_assertion_id target_revision result_json operation_id created_at',
 'trilium_identity_reviews':'id scope_id mapping_id mapping_revision instance_id note_id original_entity_id canonical_entity_id binding_event_id component_digest plan_digest platform_version_json configuration_revision expected_blob_id expected_content target_content content_digest document_json manual_hash decision_source_id decision_source_revision reason principal_id operation_id created_at',
 'trilium_identity_review_attempts':'id review_id scope_id principal_id operation_id created_at',
 'trilium_identity_review_observations':'attempt_id revision scope_id state observation_json error_code principal_id created_at',
 'trilium_identity_review_confirmations':'review_id scope_id mapping_id mapping_revision remote_blob_id principal_id operation_id created_at',
 'trilium_identity_review_cancellations':'review_id scope_id reason principal_id operation_id created_at',
})
IMPORT_TABLES=frozenset(IMPORT_COLUMNS)


def import_reference_guard(store,scope,*,max_rows=20000,max_bytes=8*1024*1024):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect import references in the authorized transaction.')
 from .importer import checksum,dump
 fingerprint=hashlib.sha256();tables=[];total=0;size=0;records=[];batch_row=None;runtime_hash=hashlib.sha256();runtime_rows=0
 batches=store.db.execute('SELECT id,state FROM import_batches WHERE scope_id=?',(scope,)).fetchall()
 if len(batches)>1:fail('MAPPING_INTEGRITY','Import scope contains multiple batches.')
 if any(row['state']!='committed' for row in batches):fail('MERGE_SCOPE_UNSUPPORTED','Withdrawn imports cannot authorize identity migration.')
 for table,columns in sorted(IMPORT_COLUMNS.items()):
  info=store.db.execute('PRAGMA table_info('+quoted(table)+')').fetchall()
  if [row[1] for row in info]!=columns.split():fail('MERGE_SCOPE_UNSUPPORTED','Import schema requires a reviewed retention contract.')
  primary=[row[1] for row in sorted(info,key=lambda row:row[5]) if row[5]]
  if not primary:fail('MAPPING_INTEGRITY','Import retention requires stable row identities.')
  where='batch_id IN (SELECT id FROM import_batches WHERE scope_id=?)' if table in ('import_items','migration_decision_heads') else 'scope_id=?'
  rows=store.db.execute('SELECT * FROM '+quoted(table)+' WHERE '+where+' ORDER BY '+','.join(quoted(key) for key in primary)+' LIMIT ?',(scope,max_rows-total+1))
  count=0
  for row in rows:
   total+=1;count+=1
   if total>max_rows:fail('MERGE_PREVIEW_LIMIT','Import retention census exceeds its complete row budget.')
   try:
    if sum(len(value.encode()) for value in row if isinstance(value,str))>max_bytes-size:
     fail('MERGE_PREVIEW_LIMIT','Import retention census exceeds its complete byte budget.')
    data=json.dumps([table,list(row)],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
   except (UnicodeError,ValueError,TypeError):fail('MAPPING_INTEGRITY','Retained reference metadata cannot be encoded.')
   size+=len(data)
   if size>max_bytes:fail('MERGE_PREVIEW_LIMIT','Import retention census exceeds its complete byte budget.')
   try:
    if table=='import_batches':batch_row=dict(row)
    if table=='import_items':
     original=json.loads(row['record_json'])
     if checksum(original)!=row['record_digest']:fail('MAPPING_INTEGRITY','Retained import ledger content differs from its digest.')
     records.append((row['kind'],row['legacy_id'],original))
   except (ValueError,TypeError,PlatformError):fail('MAPPING_INTEGRITY','Import ledger cannot be authenticated.')
   target=runtime_hash if table=='plugin_runtime_state' else fingerprint
   if table=='plugin_runtime_state':runtime_rows+=1
   target.update(len(data).to_bytes(8,'big'));target.update(data)
  tables.append({'table':table,'rows':count})
 if batch_row is not None:
  try:accounted=checksum({'metadata':json.loads(batch_row['metadata_json']),'records':sorted(records,key=dump)})==batch_row['input_digest']
  except (ValueError,TypeError,PlatformError):fail('MAPPING_INTEGRITY','Import ledger input cannot be authenticated.')
  if not accounted:fail('MAPPING_INTEGRITY','Retained import ledger differs from its original input.')
 from .plugin_identity_retention import plugin_reference_contract
 from .trilium_review_retention import review_reference_contract
 from .extraction_identity_retention import extraction_reference_contract
 from .note_selection_retention import note_selection_contract
 return {'schema':'seraph.import-reference-guard/11','batches':len(batches),'tables':tables,'rows':total,'fingerprint':fingerprint.hexdigest(),
         'runtime_fingerprint':runtime_hash.hexdigest(),'runtime_rows':runtime_rows,'plugin_reference_contract':plugin_reference_contract(store,scope),
         'review_reference_contract':review_reference_contract(store,scope),'extraction_reference_contract':extraction_reference_contract(store,scope),
         'note_selection_contract':note_selection_contract(store,scope),
         'original_targets_retained':True,'remote_rebind_performed':False}
