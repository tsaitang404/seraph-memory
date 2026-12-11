"""Internal compensating versions; never restore a past database image."""
import json
from .core import fail,text,digest
from .privacy import credential_like
from .entity_redirects import EntityRedirects


def prepare_compensation(engine,session,scope,*,original_operation_id,original_principal_id=None):
 """Read-only complete plan shared with the native execution transaction."""
 store=engine.store
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect compensation in an authorized snapshot.')
 principal=store._admin(session);store._authorize(session,scope,'read')
 actor=session.principal_id if original_principal_id is None else text(original_principal_id,'original_principal_id')
 payload={'original_operation_id':text(original_operation_id,'original_operation_id')}
 row=store.db.execute('SELECT * FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],actor,payload['original_operation_id'])).fetchone()
 if row is None:fail('NOT_FOUND','Original core migration receipt is unavailable.')
 try:
  receipt=json.loads(row['result_json']);request=receipt['request']
  valid=(receipt['schema']=='seraph.core-reference-migration/1' and receipt['scope_id']==scope
   and receipt['source_id']==request['source_id'] and receipt['target_id']==request['target_id']
   and row['input_digest']==digest({'kind':'entity.core_reference_migration','scope_id':scope,'payload':request}))
 except (KeyError,TypeError,ValueError):fail('COMPENSATION_UNSUPPORTED','Use an authenticated native core migration receipt.')
 if not valid:fail('COMPENSATION_UNSUPPORTED','Original operation is not this scoped core migration.')
 source,target=receipt['source_id'],receipt['target_id'];migrated=receipt.get('migrated_assertions');protected=receipt.get('protected_current_versions');paths=receipt.get('identity_paths');states=receipt.get('identity_states')
 if (not isinstance(migrated,list) or len(migrated)>1000 or not isinstance(protected,list) or len(protected)>1000 or not isinstance(paths,dict) or not isinstance(states,dict)):
  fail('COMPENSATION_UNSUPPORTED','Historical receipt lacks complete compensation guards.')
 required={'assertion_id','before_revision','after_revision','before_body_digest','after_body_digest','evidence_digest','acceptance_version','review_version','evidence_inheritance_operation_id','inherited_contributions_digest'}
 if any(not isinstance(item,dict) or not required<=set(item) or type(item['before_revision']) is not int or type(item['after_revision']) is not int or item['before_revision']<1 or item['after_revision']!=item['before_revision']+1 for item in migrated):
  fail('COMPENSATION_UNSUPPORTED','Migration revision guards are incomplete.')
 if len({item['assertion_id'] for item in migrated})!=len(migrated):fail('COMPENSATION_UNSUPPORTED','Migration revision guards repeat an assertion.')
 if any(type(item) is not dict or set(item)!={'assertion_id','revision'} or not isinstance(item['assertion_id'],str)
   or not item['assertion_id'] or type(item['revision']) is not int or item['revision']<1 for item in protected) or len({item['assertion_id'] for item in protected})!=len(protected):
  fail('COMPENSATION_UNSUPPORTED','Protected current revision guards are invalid or repeated.')
 from .interpretation_checkpoint import capture as capture_interpretations
 interpretation_checkpoint=capture_interpretations(store,scope,[item['assertion_id'] for item in protected])
 original_interpretations=receipt.get('interpretation_checkpoint')
 if original_interpretations is None:
  if interpretation_checkpoint['rows_checked']:fail('COMPENSATION_UNSUPPORTED','Historical receipt lacks retained interpretation protection.')
 elif original_interpretations!=interpretation_checkpoint:fail('REVISION_CONFLICT','Historical interpretation records changed after identity migration.')
 for item in migrated:
  contributions=store.db.execute('''SELECT c.id,h.operation_id FROM evidence_contributions c
   LEFT JOIN evidence_identity_derivations h ON h.contribution_id=c.id AND h.scope_id=c.scope_id
   WHERE c.scope_id=? AND c.assertion_id=? AND c.assertion_revision=? ORDER BY c.id LIMIT 1001''',
   (scope,item['assertion_id'],item['after_revision'])).fetchall()
  if len(contributions)>1000:fail('MERGE_PREVIEW_LIMIT','Compensation contribution inventory exceeds its complete budget.')
  if digest([r['id'] for r in contributions])!=item['inherited_contributions_digest']:
   fail('REVISION_CONFLICT','Contributions changed after migration; review the new independent support first.')
  if not contributions or any(r['operation_id']!=item['evidence_inheritance_operation_id'] for r in contributions):
   fail('COMPENSATION_UNSUPPORTED','Use an original migration with proven native evidence inheritance.')
 engine._check_scope(scope)
 from .entity_merge_preview import EntityMergePreview
 from .entity_merge_core import RETAINED_TABLES
 reader=store if store.db.execute('PRAGMA query_only').fetchone()[0] else store.open_reader()
 try:
  fresh=EntityMergePreview(reader).preview(session,scope,source_entity_id=source,target_entity_id=target,
   expected_source_revision=request['expected_source_revision'],expected_target_revision=request['expected_target_revision'])
 finally:
  if reader is not store:reader.close()
 if fresh['sync_interlock']['blocked']:fail('SYNC_IDENTITY_IN_FLIGHT','Reconcile remote effects before compensation.')
 if {item['table'] for item in fresh['dependent_references']['tables']}-RETAINED_TABLES:
  fail('MERGE_SCOPE_UNSUPPORTED','New reference contracts require explicit compensation review.')
 imported=fresh['import_reference_guard']
 original_imported=receipt.get('import_reference_guard')
 if original_imported is None and imported['rows']:
  fail('COMPENSATION_UNSUPPORTED','Historical receipt lacks import retention guards.')
 if original_imported is not None and (not isinstance(original_imported,dict) or original_imported.get('schema')!=imported['schema']):
  fail('COMPENSATION_UNSUPPORTED','Historical import guard requires explicit version reconciliation.')
 from .plugin_identity_retention import retention_equivalent
 if original_imported is not None and not retention_equivalent(original_imported,imported):
  fail('REVISION_CONFLICT','Import provenance changed after identity migration.')
 from .trust import EvidenceTrust
 trust=EvidenceTrust(store)
 resolver=EntityRedirects(store)
 roots=receipt.get('component_roots',{source:source,target:target})
 guards=receipt.get('member_guards')
 if (not isinstance(roots,dict) or not 2<=len(roots)<=1024 or roots.get(source)!=source or roots.get(target)!=target or any(value not in (source,target) for value in roots.values())):
  fail('COMPENSATION_UNSUPPORTED','Component guards are incomplete.')
 if guards is not None:
  current_members={item['entity_id']:item for item in fresh['identity_components']['target']['members']}
  if set(guards)!=set(roots) or set(current_members)!=set(roots) or any(guards[key]!={field:current_members[key][field] for field in ('revision','key_inventory_fingerprint')} for key in roots):
   fail('REVISION_CONFLICT','Component membership, versions or keys changed after migration.')
 elif set(roots)!={source,target}:fail('COMPENSATION_UNSUPPORTED','Component member guards are unavailable.')
 for key in roots:
  expected=guards[key]['revision'] if guards is not None else request['expected_source_revision'] if key==source else request['expected_target_revision']
  if store.get_entity(session,scope,key)['current_revision']!=expected or paths.get(key)!=resolver._resolve_in_snapshot(scope,key)['path'] or states.get(key)!=trust._identity_state(session,scope,key):
   fail('REVISION_CONFLICT','Entity or redirect history changed after migration.')
 from .assertion_identity import _aliases
 if set(_aliases(store,scope,target))!=set(roots):fail('REVISION_CONFLICT','The identity component changed after migration.')
 from .entity_merge_current_guard import capture as capture_current_guards
 current=capture_current_guards(store,scope,roots)
 if current!=protected:fail('REVISION_CONFLICT','Related current knowledge changed; explicit reconciliation is required.')
 changes=[]
 for item in migrated:
  old=store.get_assertion(session,scope,item['assertion_id'],item['before_revision']);now=store.get_assertion(session,scope,item['assertion_id'])
  if old.get('content_suppressed') or now.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Stopped original evidence cannot be restored implicitly.')
  acceptance=store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,item['assertion_id'])).fetchone()
  review=store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope,item['assertion_id'])).fetchone()
  if (now['revision']!=item['after_revision'] or digest(old['body'])!=item['before_body_digest'] or digest(now['body'])!=item['after_body_digest']
   or digest(old['evidence'])!=item['evidence_digest'] or digest(now['evidence'])!=item['evidence_digest']
   or (acceptance[0] if acceptance else 0)!=item['acceptance_version'] or (review[0] if review else 0)!=item['review_version']):
   fail('REVISION_CONFLICT','Knowledge, evidence or review changed; do not overwrite a later correction.')
  from .assertion_interpretation import AssertionInterpretation
  meaning=AssertionInterpretation(store)._interpret_in_snapshot(scope,item['assertion_id'],item['before_revision'])
  fixed={field for field,value in meaning['endpoints'].items() if value['pinned']}
  for field in ('subject_id','object_entity_id'):
   endpoint=old['body'].get(field)
   if field not in fixed and endpoint is not None and endpoint not in roots and resolver._resolve_in_snapshot(scope,endpoint)['canonical_id']!=endpoint:
    fail('MERGE_SCOPE_UNSUPPORTED','Other endpoint normalization requires separate review.')
  if not old['evidence']:fail('MERGE_EVIDENCE_REQUIRED','Original evidence is no longer active.')
  for evidence in old['evidence']:
   if trust.lineage(scope,evidence['source_id'],evidence['source_revision'])['invalid_ancestor']:
    fail('SOURCE_USE_BLOCKED','Invalid or stopped source lineage cannot authorize restored knowledge.')
  restored_body=dict(old['body'])
  for field in ('subject_id','object_entity_id'):
   if field not in fixed and restored_body.get(field) in roots:restored_body[field]=roots[restored_body[field]]
  changes.append((item,old,restored_body))
 from .identity_fact_retention import retained_ids,checkpoint as identity_checkpoint
 identity_ids=retained_ids(receipt['identity_fact_retention']) if 'identity_fact_retention' in receipt else []
 protected_versions={item['assertion_id']:item['revision'] for item in protected}
 if identity_ids and any(protected_versions.get(item['assertion_id'])!=item['current_revision'] for item in receipt['identity_fact_retention']['items']):fail('COMPENSATION_UNSUPPORTED','Retained identity facts do not match original current-version guards.')
 identity_snapshot=identity_checkpoint(store,scope,identity_ids) if identity_ids else None
 return dict(identity_retained_ids=identity_ids,identity_retained_snapshot=identity_snapshot,source=source,target=target,receipt=receipt,request=request,changes=changes,imported=imported,
  original_receipt_digest=digest(receipt),fresh_plan_digest=fresh['plan_digest'])


def compensate(engine,session,scope,*,original_operation_id,original_principal_id=None,reason,operation_id):
 store=engine.store
 actor=session.principal_id if original_principal_id is None else text(original_principal_id,'original_principal_id')
 payload={'original_operation_id':text(original_operation_id,'original_operation_id'),'original_principal_id':actor,'reason':text(reason,'reason',2000)}
 if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in compensation reasons.')
 def action():
  principal=store._admin(session);store._authorize(session,scope,'write');store._authorize(session,scope,'accept')
  prepared=prepare_compensation(engine,session,scope,original_operation_id=payload['original_operation_id'],original_principal_id=actor)
  from .promotion_policy_retention import checkpoint as policy_checkpoint
  policy_before=policy_checkpoint(store,scope)
  source,target=prepared['source'],prepared['target'];receipt,request=prepared['receipt'],prepared['request']
  changes,imported=prepared['changes'],prepared['imported'];resolver=EntityRedirects(store)
  # Release first to restore each original component root; old leaf IDs stay in
  # immutable history and existing leaf redirects are retained. Both the
  # release and every appended knowledge version remain in this one transaction.
  released=resolver._append_in_transaction(session,scope,source_id=source,target_id=None,state='released',
   expected_redirect_revision=receipt['redirect']['redirect_revision'],expected_source_revision=request['expected_source_revision'],
   expected_target_revision=None,reason=reason,operation_id=operation_id)
  restored=[];batch=[]
  for item,old,restored_body in changes:
   child='compensate-revision:'+digest([session.principal_id,operation_id,item['assertion_id']])
   row=dict(assertion_id=item['assertion_id'],body=restored_body,expected_revision=item['after_revision'],
    revision_operation_id=child,attachment_operation_prefix='compensate-evidence:',registration_operation_id='compensate-inheritance:'+digest(child))
   if store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision IN (?,?) LIMIT 1',
     (scope,item['assertion_id'],item['before_revision'],item['after_revision'])).fetchone():row['interpretation_from_revision']=item['before_revision']
   batch.append(row)
  from .identity_revision_batch import revise_candidates
  updates=revise_candidates(store,session,scope,batch,reason=reason) if batch else []
  for (item,old,restored_body),result in zip(changes,updates):
   restored.append({'assertion_id':item['assertion_id'],'from_revision':item['after_revision'],'restored_from_revision':item['before_revision'],'revision':result['revision'],'canonical_projection':restored_body!=old['body'],'restored_body_digest':digest(restored_body)})
  from .entity_merge_imports import import_reference_guard
  if import_reference_guard(store,scope)!=imported:fail('MAPPING_INTEGRITY','Compensation changed import provenance.')
  if prepared['identity_retained_ids']:
   from .identity_fact_retention import checkpoint as identity_checkpoint
   if identity_checkpoint(store,scope,prepared['identity_retained_ids'])!=prepared['identity_retained_snapshot']:fail('REVISION_CONFLICT','Compensation changed retained identity facts.')
  if policy_checkpoint(store,scope)!=policy_before:fail('REVISION_CONFLICT','Promotion policy changed during identity compensation.')
  return {'schema':'seraph.core-reference-compensation/1','scope_id':scope,'original_operation_id':payload['original_operation_id'],
   'original_principal_id':actor,'source_id':source,'target_id':target,'restored_assertions':restored,'redirect':released,
   'history_retained':True,'accepted_revisions_transferred':False,'full_split_complete':False}
 return store._command(session,scope,'admin',operation_id,'entity.core_reference_compensate',payload,action)
