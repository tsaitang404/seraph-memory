"""Audited graph-only Trilium plugin retention; opaque plugin state stays closed."""
import json
from .core import digest,PlatformError,fail
from .plugins import MANIFESTS,PluginRegistry
from .client import ClientError


def plugin_reference_contract(store,scope):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect plugin references in the authorized transaction.')
 reasons=set();heads=store.db.execute('SELECT plugin_id,revision FROM plugin_heads WHERE scope_id=? LIMIT 1001',(scope,)).fetchall()
 revisions=store.db.execute('SELECT * FROM plugin_revisions WHERE scope_id=? LIMIT 1001',(scope,)).fetchall()
 runtime=store.db.execute('SELECT * FROM plugin_runtime_state WHERE scope_id=? LIMIT 10001',(scope,)).fetchall()
 for table,reason in (('plugin_state_revisions','PLUGIN_SDK_STATE_REVIEW_REQUIRED'),('plugin_state_heads','PLUGIN_SDK_STATE_REVIEW_REQUIRED'),('plugin_documents','PLUGIN_DOCUMENT_REFERENCE_REVIEW_REQUIRED'),('plugin_document_baselines','PLUGIN_DOCUMENT_REFERENCE_REVIEW_REQUIRED'),('plugin_sync_attempts','PLUGIN_DOCUMENT_REFERENCE_REVIEW_REQUIRED'),('plugin_sync_results','PLUGIN_DOCUMENT_REFERENCE_REVIEW_REQUIRED')):
  if store.db.execute('SELECT 1 FROM '+table+' WHERE scope_id=? LIMIT 1',(scope,)).fetchone():reasons.add(reason)
 complete=len(heads)<=1000 and len(revisions)<=1000 and len(runtime)<=10000
 if not complete:reasons.add('PLUGIN_REFERENCE_BUDGET')
 if any(row['plugin_id']!='trilium' for row in [*heads,*revisions,*runtime]):reasons.add('PLUGIN_REFERENCE_CONTRACT_UNKNOWN')
 if complete and not reasons:
  latest={}
  for row in revisions:
   latest[row['plugin_id']]=max(latest.get(row['plugin_id'],0),row['revision'])
   if row['manifest_digest']!=digest(MANIFESTS['trilium']):reasons.add('PLUGIN_MANIFEST_REVIEW_REQUIRED');continue
   try:
    grants=json.loads(row['grants_json']);config=json.loads(row['config_json'])
    normalized=PluginRegistry(store)._configuration('trilium',bool(row['enabled']),grants,config)
    if normalized!=(grants,config):reasons.add('PLUGIN_CONFIGURATION_REVIEW_REQUIRED')
   except (ValueError,TypeError,PlatformError,ClientError):reasons.add('PLUGIN_CONFIGURATION_REVIEW_REQUIRED')
  if {row['plugin_id']:row['revision'] for row in heads}!=latest:reasons.add('PLUGIN_HEAD_INTEGRITY')
  if runtime and not heads:reasons.add('PLUGIN_RUNTIME_WITHOUT_CONFIGURATION')
  maximum=store.db.execute('SELECT COALESCE(MAX(sequence),0) FROM outbox WHERE scope_id=?',(scope,)).fetchone()[0]
  for row in runtime:
   try:value=json.loads(row['value_json'])
   except (ValueError,TypeError):reasons.add('PLUGIN_RUNTIME_CONTRACT_UNKNOWN');continue
   key=row['key']
   if key=='graph_signal_cursor':valid=type(value) is int and 0<=value<=maximum
   elif key=='graph_cursor':valid=isinstance(value,str) and (not value or bool(store.db.execute('SELECT 1 FROM trilium_sync_maps WHERE scope_id=? AND id=?',(scope,value)).fetchone()))
   elif key in ('graph_pending','graph_inflight'):
    valid=isinstance(value,list) and len(value)<=10000 and all(isinstance(v,str) and v for v in value)
    if valid:valid=len(set(value))==len(value) and all(store.db.execute('SELECT 1 FROM trilium_sync_maps WHERE scope_id=? AND id=?',(scope,v)).fetchone() for v in value)
   else:valid=False
   if not valid:reasons.add('PLUGIN_RUNTIME_CONTRACT_UNKNOWN')
 return {'schema':'seraph.plugin-reference-contract/1','supported':not reasons,'complete':complete,
         'configured_plugins':len(heads),'runtime_keys':len(runtime),'reason_codes':sorted(reasons),
         'configuration_and_grants_changed':False,'state_migration_performed':False}


def retention_equivalent(left,right):
 """Compensation keeps current audited cursors, never rewinds a worker."""
 def semantic(value):
  result=dict(value);count=result.pop('runtime_rows',0);result.pop('runtime_fingerprint',None)
  if type(count) is not int or count<0 or type(result['rows']) is not int or count>result['rows']:raise ValueError()
  if result['plugin_reference_contract'].get('supported') is not True or result['plugin_reference_contract'].get('complete') is not True:raise ValueError()
  result['rows']-=count;result['tables']=[r for r in result['tables'] if r['table']!='plugin_runtime_state']
  contract=dict(result['plugin_reference_contract']);contract.pop('runtime_keys',None);result['plugin_reference_contract']=contract
  return result
 try:return semantic(left)==semantic(right)
 except (KeyError,TypeError,ValueError,AttributeError):return False
