"""Internal atomic core-reference migration, not a public or complete merge API.

Only reviewed native, import and frozen sync-history contracts are supported.
Remote-effect, plugin and active-job contracts require separate reviewed handlers.
"""
from .core import fail,text,revision,digest,encode
from .privacy import credential_like
from .entity_redirects import EntityRedirects
from .entity_merge_imports import IMPORT_TABLES,import_reference_guard
from .profile_identity_retention import PROFILE_TABLES
from .working_memory_retention import WORKING_TABLES
from .fixed_context_retention import CONTEXT_TABLES
from .skill_identity_retention import SKILL_TABLES
from .agent_skills import TABLES as AGENT_SKILL_TABLES
from .operational_observations import TABLES as OPERATIONAL_TABLES
from .evidence_identity_retention import EVIDENCE_IDENTITY_TABLES

RETAINED_TABLES=frozenset('''entities entity_keys entity_revisions entity_type_revisions
 identity_attestations identity_attestation_heads assertions assertion_keys assertion_revisions
 assertion_evidence acceptances acceptance_history promotion_records review_revisions review_heads
 assertion_vectors assertion_interpretations evidence_contributions evidence_producer_bindings evidence_contribution_withdrawals
 entity_redirect_revisions entity_redirect_heads'''.split())|IMPORT_TABLES|EVIDENCE_IDENTITY_TABLES


SAFE_SCOPE_TABLES=frozenset({'scope_mutation_epochs'})|RETAINED_TABLES|PROFILE_TABLES|WORKING_TABLES|CONTEXT_TABLES|SKILL_TABLES|frozenset(AGENT_SKILL_TABLES)|frozenset(OPERATIONAL_TABLES)|frozenset('''scope_grants sources source_revisions source_attestations source_attestation_heads outbox outbox_deliveries jobs pipeline_cursors assertion_interpretations'''.split())

REVIEWED_BLOCKERS=frozenset(('MERGE_APPLY_NOT_IMPLEMENTED','REFERENCE_CATALOG_INCOMPLETE','UNCLASSIFIED_REFERENCE_REVIEW_REQUIRED',
 'KEY_NAMESPACE_REVIEW_REQUIRED','ACCEPTED_KNOWLEDGE_REVIEW_REQUIRED','TRILIUM_WRITE_HISTORY_REVIEW_REQUIRED'))


class CoreEntityMerge:
 def __init__(self,store):self.store=store

 def _check_scope(self,scope_id,*,_executor=None):
  from .entity_merge_scope import scope_reference_contract
  if not scope_reference_contract(self.store,scope_id,_executor=_executor)['supported']:
   fail('MERGE_SCOPE_UNSUPPORTED','Review the complete scope reference contract before migrating identity references.')

 def _compensate_local(self,session,scope_id,*,original_operation_id,reason,operation_id,original_principal_id=None):
  from .entity_merge_compensation import compensate
  return compensate(self,session,scope_id,original_operation_id=original_operation_id,original_principal_id=original_principal_id,reason=reason,operation_id=operation_id)

 def _apply_local(self,session,scope_id,*,source_id,target_id,expected_source_revision,expected_target_revision,
                  plan_digest,decision_source_id,decision_source_revision,decision,reason,operation_id,preserve_competing_notes=False,endpoint_reviews=None,_executor=None):
  """Compose native revisions and redirect atomically; intentionally unregistered."""
  if decision!='same_real_entity':fail('IDENTITY_REVIEW_REQUIRED','An explicit same-real-entity decision is required.')
  if type(preserve_competing_notes) is not bool:fail('INPUT_INVALID','Use an explicit boolean note-preservation decision.')
  payload=dict(source_id=text(source_id,'source_id'),target_id=text(target_id,'target_id'),
   expected_source_revision=revision(expected_source_revision),expected_target_revision=revision(expected_target_revision),
   plan_digest=text(plan_digest,'plan_digest'),decision_source_id=text(decision_source_id,'decision_source_id'),
   decision_source_revision=revision(decision_source_revision),decision=decision,reason=text(reason,'reason',2000))
  from .entity_merge_reviewed_plan import normalize
  endpoint_reviews=normalize(endpoint_reviews)
  if endpoint_reviews is not None:payload['endpoint_reviews']=endpoint_reviews
  if preserve_competing_notes:payload['preserve_competing_notes']=True
  if _executor is not None:
   from .identity_task_census import verify_executor_guard
   payload['executor_binding']=verify_executor_guard(_executor,self.store,scope_id,[source_id,target_id])
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in a merge decision.')
  def action():
   self.store._authorize(session,scope_id,'write');self.store._authorize(session,scope_id,'accept')
   from .trust import EvidenceTrust
   from .migration_quarantine import source_held
   trust=EvidenceTrust(self.store)
   self.store.get_source(session,scope_id,decision_source_id,decision_source_revision)
   proof=trust.source_get(session,scope_id,decision_source_id)
   if (proof['status']!='verified' or proof.get('source_revision')!=decision_source_revision or proof['lineage']['model_derived']
       or proof['lineage']['invalid_ancestor'] or source_held(self.store,scope_id,decision_source_id)):
    fail('IDENTITY_REVIEW_REQUIRED','Use current verified independent identity-decision evidence.')
   self._check_scope(scope_id,_executor=_executor)
   from .promotion_policy_retention import checkpoint as policy_checkpoint
   policy_before=policy_checkpoint(self.store,scope_id)
   # Hold the writer lock before the independent read-only census. No concurrent
   # writer can change references between this snapshot and the mutations below.
   from .entity_merge_preview import EntityMergePreview
   reader=self.store.open_reader()
   try:
    fresh=EntityMergePreview(reader).preview(session,scope_id,source_entity_id=source_id,target_entity_id=target_id,
     expected_source_revision=expected_source_revision,expected_target_revision=expected_target_revision,endpoint_reviews=endpoint_reviews)
   finally:reader.close()
   if fresh['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Merge impact changed; review a fresh preview.')
   if fresh['sync_interlock']['blocked']:fail('SYNC_IDENTITY_IN_FLIGHT','Reconcile attempted remote effects before identity migration.')
   unsupported={row['table'] for row in fresh['dependent_references']['tables']}-RETAINED_TABLES
   if unsupported:fail('MERGE_SCOPE_UNSUPPORTED','A reference contract is not implemented by the core migration.')
   resolver=EntityRedirects(self.store)
   if any(resolver._resolve_in_snapshot(scope_id,key)['redirected'] for key in (source_id,target_id)):
    fail('IDENTITY_REVIEW_REQUIRED','Review canonical endpoints before reference migration.')
   components=fresh['identity_components']
   members={item['entity_id']:item for side in ('source','target') for item in components[side]['members']}
   if _executor is not None:verify_executor_guard(_executor,self.store,scope_id,members)
   component_roots={item['entity_id']:root for side,root in (('source',source_id),('target',target_id)) for item in components[side]['members']}
   allowed=set(REVIEWED_BLOCKERS);note_policy=None
   if _executor is not None:allowed.add('SCOPE_REFERENCE_REVIEW_REQUIRED')
   if preserve_competing_notes:
    from .entity_merge_notes import note_preservation
    note_policy=note_preservation(self.store,session,scope_id,members)
    allowed.add('TRILIUM_MAPPING_CONFLICT')
   if set(fresh['blockers'])-allowed:fail('IDENTITY_REVIEW_REQUIRED','Resolve the preview identity, uniqueness or synchronization blockers.')
   from .identity_fact_retention import checkpoint as identity_checkpoint
   identity_retention=fresh.get('identity_fact_retention');identity_ids=[v['assertion_id'] for v in identity_retention['items']] if identity_retention else []
   if identity_ids and identity_checkpoint(self.store,scope_id,identity_ids)!=identity_retention['snapshot_digest']:fail('REVISION_CONFLICT','Identity fact preservation changed after preview.')
   changes=[]
   review_refs={item['assertion_id']:item['endpoint_review'] for item in fresh['assertion_revisions'] if item['current'] and 'endpoint_review' in item}
   from .interpretation_revision import prepare
   for impact in fresh['assertion_revisions']:
    if not impact['current']:continue
    record=self.store.get_assertion(session,scope_id,impact['assertion_id'],impact['revision'])
    body=dict(record['body'])
    for field in impact['projection_roles']:body[field]=target_id
    if body==record['body'] and record['assertion_id'] not in review_refs:continue
    if record.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Suppressed original knowledge cannot be migrated implicitly.')
    if not record['evidence']:fail('MERGE_EVIDENCE_REQUIRED','Original active evidence is required for the new candidate version.')
    for evidence in record['evidence']:
     if source_held(self.store,scope_id,evidence['source_id']):
      fail('MIGRATION_REVIEW_REQUIRED','Resolve quarantined source evidence before migrating its knowledge.')
     if trust.lineage(scope_id,evidence['source_id'],evidence['source_revision'])['invalid_ancestor']:
      fail('SOURCE_USE_BLOCKED','Invalid or stopped source lineage cannot authorize migrated knowledge.')
    if credential_like(encode(body)):fail('CREDENTIAL_CONTENT','Protected knowledge needs separate review.')
    if prepare(self.store,session,scope_id,record['assertion_id'],record['revision'],body,_endpoint_review=review_refs.get(record['assertion_id'])).body!=body:
     fail('MERGE_SCOPE_UNSUPPORTED','Other endpoint normalization requires a separate impact review.')
    changes.append((record,body))
   migrated=[];batch=[]
   for record,body in changes:
    child='merge-revision:'+digest([session.principal_id,operation_id,record['assertion_id']])
    batch.append(dict(assertion_id=record['assertion_id'],expected_revision=record['revision'],body=body,
     revision_operation_id=child,attachment_operation_prefix='merge-evidence:',registration_operation_id='merge-inheritance:'+digest(child)))
    if record['assertion_id'] in review_refs:batch[-1]['endpoint_review']=review_refs[record['assertion_id']]
   from .identity_revision_batch import revise_candidates
   updates=revise_candidates(self.store,session,scope_id,batch,reason=reason) if batch else []
   for (record,body),updated in zip(changes,updates):
    child='merge-revision:'+digest([session.principal_id,operation_id,record['assertion_id']])
    evidence=record['evidence']
    acceptance=self.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,record['assertion_id'])).fetchone()
    review=self.store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope_id,record['assertion_id'])).fetchone()
    migrated.append({'assertion_id':record['assertion_id'],'before_revision':record['revision'],'after_revision':updated['revision'],
     'before_body_digest':digest(record['body']),'after_body_digest':digest(body),'evidence_digest':digest(evidence),
     'acceptance_version':acceptance[0] if acceptance else 0,'review_version':review[0] if review else 0,
     'evidence_inheritance_operation_id':'merge-inheritance:'+digest(child),
     'inherited_contributions_digest':digest([r[0] for r in self.store.db.execute('SELECT id FROM evidence_contributions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY id',(scope_id,record['assertion_id'],updated['revision']))])})
   head=self.store.db.execute('SELECT revision FROM entity_redirect_heads WHERE source_id=?',(source_id,)).fetchone()
   redirect=resolver._append_in_transaction(session,scope_id,source_id=source_id,target_id=target_id,state='active',
    expected_redirect_revision=head[0] if head else 0,expected_source_revision=expected_source_revision,
    expected_target_revision=expected_target_revision,reason=reason,operation_id=operation_id)
   from .entity_merge_current_guard import capture as capture_current_guards
   protected=capture_current_guards(self.store,scope_id,members)
   if import_reference_guard(self.store,scope_id)!=fresh['import_reference_guard']:
    fail('MAPPING_INTEGRITY','Import provenance changed during native migration.')
   if note_policy is not None and note_preservation(self.store,session,scope_id,members)!=note_policy:
    fail('MAPPING_INTEGRITY','The exact existing notes must remain unchanged during identity migration.')
   if identity_ids and identity_checkpoint(self.store,scope_id,identity_ids)!=identity_retention['snapshot_digest']:fail('REVISION_CONFLICT','Identity fact history changed during migration.')
   if _executor is not None:verify_executor_guard(_executor,self.store,scope_id,members)
   if policy_checkpoint(self.store,scope_id)!=policy_before:fail('REVISION_CONFLICT','Promotion policy changed during identity migration.')
   identity_paths={key:resolver._resolve_in_snapshot(scope_id,key)['path'] for key in members}
   from .interpretation_checkpoint import capture as capture_interpretations
   interpretation_checkpoint=capture_interpretations(self.store,scope_id,[item['assertion_id'] for item in protected])
   result={'schema':'seraph.core-reference-migration/1','scope_id':scope_id,'source_id':source_id,'target_id':target_id,
    'request':payload,'import_reference_guard':fresh['import_reference_guard'],'migrated_assertions':migrated,'redirect':redirect,'old_ids_and_history_retained':True,
    'accepted_revisions_transferred':False,'full_merge_complete':False,'compensation_available':False,
    'internal_compensation_available':True,'protected_current_versions':protected,'identity_paths':identity_paths,'interpretation_checkpoint':interpretation_checkpoint,
    'identity_states':{key:trust._identity_state(session,scope_id,key) for key in members},
    'component_roots':component_roots,'member_guards':{key:{field:item[field] for field in ('revision','key_inventory_fingerprint')} for key,item in members.items()}}
   if identity_retention is not None:result['identity_fact_retention']=identity_retention
   if note_policy is not None:result['note_preservation']=note_policy
   return result
  return self.store._command(session,scope_id,'admin',operation_id,'entity.core_reference_migration',payload,action)
