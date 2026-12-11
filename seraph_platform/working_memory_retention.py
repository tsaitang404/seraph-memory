"""Retain native L1 snapshots and model metadata; never rewrite evidence text."""
from .core import fail,digest
from .entity_reference_inventory import quoted

WORKING_COLUMNS={
 'l1_archives':'scope_id source_id source_revision archived_source_id created_at',
 'memory_caches':'id scope_id name source_id current_revision',
 'cache_revisions':'cache_id scope_id source_id revision source_revision capacity_chars auto_compress compress_at compression_mode reason principal_id operation_id created_at',
 'cache_compressions':'job_id scope_id cache_id from_revision to_revision to_source_revision archived_source_id report_json',
 'model_configurations':'scope_id revision embedding_generation config_json principal_id operation_id reason created_at',
 'model_configuration_heads':'scope_id revision',
}
WORKING_TABLES=frozenset(WORKING_COLUMNS)
WORKING_FKS={
 'l1_archives':{('source_revisions','source_id','source_id'),('source_revisions','source_revision','revision'),('source_revisions','scope_id','scope_id'),('sources','archived_source_id','id'),('sources','scope_id','scope_id')},
 'memory_caches':{('scopes','scope_id','id'),('sources','source_id','id'),('sources','scope_id','scope_id'),('cache_revisions','id','cache_id'),('cache_revisions','current_revision','revision')},
 'cache_revisions':{('principals','principal_id','id'),('memory_caches','cache_id','id'),('memory_caches','scope_id','scope_id'),('memory_caches','source_id','source_id'),('source_revisions','source_id','source_id'),('source_revisions','source_revision','revision'),('source_revisions','scope_id','scope_id')},
 'cache_compressions':{('jobs','job_id','id'),('cache_revisions','cache_id','cache_id'),('cache_revisions','from_revision','revision'),('cache_revisions','to_revision','revision'),('sources','archived_source_id','id'),('sources','scope_id','scope_id')},
 'model_configurations':{('scopes','scope_id','id'),('principals','principal_id','id')},
 'model_configuration_heads':{('scopes','scope_id','id'),('model_configurations','scope_id','scope_id'),('model_configurations','revision','revision')},
}


def working_reference_contract(store):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect working-memory schema in an authorized snapshot.')
 reasons=[]
 for table,columns in sorted(WORKING_COLUMNS.items()):
  info=store.db.execute('PRAGMA table_info('+quoted(table)+')').fetchall()
  foreign=store.db.execute('PRAGMA foreign_key_list('+quoted(table)+')').fetchall()
  edges={(r['table'],r['from'],r['to']) for r in foreign}
  # cache_compressions has two composite references sharing cache_id.
  expected_count=len(WORKING_FKS[table])+(1 if table=='cache_compressions' else 0)
  if [row[1] for row in info]!=columns.split() or edges!=WORKING_FKS[table] or len(foreign)!=expected_count:reasons.append('WORKING_REFERENCE_SCHEMA_UNREVIEWED')
 return dict(schema='seraph.working-reference-contract/1',supported=not reasons,complete=True,
  policy_fingerprint=digest(dict(columns=WORKING_COLUMNS,foreign_keys={k:sorted(v) for k,v in WORKING_FKS.items()})),
  reason_codes=sorted(set(reasons)),cache_content_read=False,source_text_rewritten=False,
  model_configuration_rewritten=False,model_called=False,pending_tasks_ignored=False)
