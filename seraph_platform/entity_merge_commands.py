"""Public reviewed identity migration; native receipts remain the authority.

No source bodies, note HTML, confidence transfer, arbitrary split or remote I/O.
Unknown reference contracts remain closed. Undo is guarded native compensation.
"""
import json
from .core import fail,text,revision,digest,encode,PlatformError
from .privacy import credential_like
from .entity_merge_core import CoreEntityMerge,RETAINED_TABLES,REVIEWED_BLOCKERS
from .entity_merge_preview import EntityMergePreview
from .entity_merge_notes import note_preservation

APPLY='seraph.entity-merge-command/1'
COMPENSATE='seraph.entity-merge-compensation-command/1'
KINDS={APPLY:'entity.merge_apply',COMPENSATE:'entity.merge_compensate'}


def native_id(schema,principal,operation):
 return ('entity-merge-core:' if schema==APPLY else 'entity-merge-compensation-core:')+digest([principal,operation])


def operation_key(value):
 if not isinstance(value,str) or value!=value.strip():fail('INPUT_INVALID','Use an exact stable operation ID.')
 return text(value,'operation_id')


class EntityMergeCommands:
 def __init__(self,store):self.store=store;self.core=CoreEntityMerge(store)
 def _authority(self,session,scope,*,write=False):
  self.store._admin(session);self.store._authorize(session,scope,'read')
  if write:
   for permission in ('write','accept'):self.store._authorize(session,scope,permission)
 def _context(self):
  if self.store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Use an independent top-level identity command.')
 def preview(self,session,scope_id,*,source_entity_id,target_entity_id,expected_source_revision,expected_target_revision,max_revisions=1000,preserve_competing_notes=False,endpoint_reviews=None):
  if type(preserve_competing_notes) is not bool:fail('INPUT_INVALID','Use a boolean preservation choice.')
  with self.store.transaction(read_only=True):
   self._authority(session,scope_id)
   raw=EntityMergePreview(self.store).preview(session,scope_id,source_entity_id=source_entity_id,target_entity_id=target_entity_id,
    expected_source_revision=expected_source_revision,expected_target_revision=expected_target_revision,max_revisions=max_revisions,endpoint_reviews=endpoint_reviews)
   members={row['entity_id'] for side in ('source','target') for row in raw['identity_components'][side]['members']}
   policy=note_preservation(self.store,session,scope_id,members)
   blockers=set(raw['blockers'])-REVIEWED_BLOCKERS
   if preserve_competing_notes:blockers.discard('TRILIUM_MAPPING_CONFLICT')
   if policy['requires_confirmation'] and not preserve_competing_notes:blockers.add('NOTE_PRESERVATION_CONFIRMATION_REQUIRED')
   unsupported=sorted({row['table'] for row in raw['dependent_references']['tables']}-RETAINED_TABLES)
   if unsupported or not raw['scope_reference_contract']['supported']:blockers.add('MERGE_SCOPE_UNSUPPORTED')
   if len(raw['assertion_revisions'])>1000:blockers.add('MERGE_APPLY_REVISION_LIMIT')
   from .entity_merge_endpoint_reviews import requirements
   endpoint_requirements=requirements(self.store,session,scope_id,raw)
   result=dict(raw);result.update(core_plan_digest=raw['plan_digest'],application_contract='seraph.entity-merge-application-plan/1',
    knowledge_endpoint_reviews=endpoint_requirements,
    preserve_competing_notes=preserve_competing_notes,note_preservation=policy,informational_review_flags=sorted(set(raw['blockers'])&REVIEWED_BLOCKERS),
    unsupported_reference_tables=unsupported,blockers=sorted(blockers),execution_available=not blockers,
    independent_decision_evidence_required=True,explicit_confirmation_required=True,accepted_revisions_transferred=False,
    authorization_granted=False,remote_observation_performed=False)
   if raw['identity_collisions']:
    from .assertion_collision_review import review as collision_review
    result['collision_resolution_review']=collision_review(self.store,session,scope_id,raw,max_revisions=max_revisions)
   del result['plan_digest'];result['plan_digest']=digest(result);return result
 def apply(self,session,scope_id,*,source_entity_id,target_entity_id,expected_source_revision,expected_target_revision,plan_digest,
   decision_source_id,decision_source_revision,decision,reason,operation_id,confirm_merge=False,preserve_competing_notes=False,endpoint_reviews=None):
  if confirm_merge is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm identity migration while retaining history and old accepted versions.')
  if decision!='same_real_entity':fail('IDENTITY_REVIEW_REQUIRED','Supply an explicit same-real-entity decision.')
  if type(preserve_competing_notes) is not bool:fail('INPUT_INVALID','Use a boolean preservation choice.')
  operation_id=operation_key(operation_id)
  payload=dict(source_entity_id=text(source_entity_id,'source_entity_id'),target_entity_id=text(target_entity_id,'target_entity_id'),
   expected_source_revision=revision(expected_source_revision),expected_target_revision=revision(expected_target_revision),plan_digest=text(plan_digest,'plan_digest'),
   decision_source_id=text(decision_source_id,'decision_source_id'),decision_source_revision=revision(decision_source_revision),decision=decision,
   reason=text(reason,'reason',2000),confirm_merge=True,preserve_competing_notes=preserve_competing_notes)
  from .entity_merge_reviewed_plan import normalize
  endpoint_reviews=normalize(endpoint_reviews)
  if endpoint_reviews is not None:payload['endpoint_reviews']=endpoint_reviews
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in identity reasons.')
  with self.store._lock:
   self._context();self._authority(session,scope_id,write=True)
   def action():
    reader=self.store.open_reader()
    try:fresh=EntityMergeCommands(reader).preview(session,scope_id,source_entity_id=payload['source_entity_id'],target_entity_id=payload['target_entity_id'],expected_source_revision=payload['expected_source_revision'],expected_target_revision=payload['expected_target_revision'],preserve_competing_notes=preserve_competing_notes,endpoint_reviews=endpoint_reviews)
    finally:reader.close()
    if fresh['plan_digest']!=payload['plan_digest']:fail('REVISION_CONFLICT','Read a fresh complete identity migration plan.')
    if not fresh['execution_available']:fail('IDENTITY_REVIEW_REQUIRED','Resolve the remaining identity and reference blockers.')
    child=native_id(APPLY,session.principal_id,operation_id)
    native=self.core._apply_local(session,scope_id,source_id=payload['source_entity_id'],target_id=payload['target_entity_id'],
     expected_source_revision=payload['expected_source_revision'],expected_target_revision=payload['expected_target_revision'],plan_digest=fresh['core_plan_digest'],
     decision_source_id=payload['decision_source_id'],decision_source_revision=payload['decision_source_revision'],decision=decision,reason=payload['reason'],operation_id=child,preserve_competing_notes=preserve_competing_notes,endpoint_reviews=endpoint_reviews)
    self.store._event(scope_id,'entity_merge_command',encode([session.principal_id,operation_id]),1,'entity.merge_applied',operation_id)
    return dict(schema=APPLY,scope_id=scope_id,principal_id=session.principal_id,operation_id=operation_id,request=payload,native_operation_id=child,
     source_id=native['source_id'],target_id=native['target_id'],identity_merge_applied=True,history_retained=True,
     assertions_revised=len(native['migrated_assertions']),notes_preserved=fresh['note_preservation']['notes_checked'],
     accepted_revisions_transferred=False,synchronization_resumed=False,full_merge_complete=False,compensation_requires_fresh_preview=True)
   return self.store._command(session,scope_id,'admin',operation_id,'entity.merge_apply',payload,action)
 def _load(self,session,scope,principal,operation,budget):
  workspace=self.store._admin(session)['workspace_id']
  args=(workspace,principal,operation)
  size=self.store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
  if size is None:fail('NOT_FOUND','Identity command receipt unavailable.')
  budget[0]+=size[0]
  if size[0]>1048576 or budget[0]>8*1048576:fail('MERGE_PREVIEW_LIMIT','Identity receipt verification exceeds its complete budget.')
  row=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
  try:value=json.loads(row['result_json'])
  except (ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','Identity command receipt is invalid.')
  if not isinstance(value,dict):fail('MAPPING_INTEGRITY','Identity receipt context is invalid.')
  return row['input_digest'],value
 def _record(self,session,scope,principal,operation,budget,*,merge_only=False):
  fingerprint,value=self._load(session,scope,principal,operation,budget)
  schema=value.get('schema');payload=value.get('request')
  if schema not in KINDS or merge_only and schema!=APPLY or value.get('scope_id')!=scope or value.get('principal_id')!=principal or value.get('operation_id')!=operation:
   fail('NOT_FOUND','A matching public scoped identity command is required.')
  if not isinstance(payload,dict) or fingerprint!=digest(dict(kind=KINDS[schema],scope_id=scope,payload=payload)):
   fail('MAPPING_INTEGRITY','Identity record lacks its native public command input receipt.')
  required=({'source_entity_id','target_entity_id','expected_source_revision','expected_target_revision','plan_digest','decision_source_id','decision_source_revision','decision','reason','confirm_merge','preserve_competing_notes'} if schema==APPLY
   else {'original_operation_id','original_principal_id','plan_digest','reason','confirm_compensation'})
  if schema==APPLY and 'endpoint_reviews' in payload:required=required|{'endpoint_reviews'}
  if set(payload)!=required:fail('MAPPING_INTEGRITY','Identity command request fields are incomplete.')
  child=native_id(schema,principal,operation)
  if value.get('native_operation_id')!=child:fail('MAPPING_INTEGRITY','Identity command refers to another native operation.')
  native_input,native=self._load(session,scope,principal,child,budget)
  if schema==APPLY:
   if not isinstance(native.get('request'),dict) or type(payload['preserve_competing_notes']) is not bool:fail('MAPPING_INTEGRITY','Identity preservation request is invalid.')
   core_payload=dict(source_id=payload['source_entity_id'],target_id=payload['target_entity_id'],expected_source_revision=payload['expected_source_revision'],expected_target_revision=payload['expected_target_revision'],
    plan_digest=native.get('request',{}).get('plan_digest'),decision_source_id=payload['decision_source_id'],decision_source_revision=payload['decision_source_revision'],decision=payload['decision'],reason=payload['reason'])
   if payload.get('confirm_merge') is not True or payload.get('decision')!='same_real_entity':fail('MAPPING_INTEGRITY','The public identity decision was not explicit.')
   if payload['preserve_competing_notes']:core_payload['preserve_competing_notes']=True
   if 'endpoint_reviews' in payload:core_payload['endpoint_reviews']=payload['endpoint_reviews']
   kind='entity.core_reference_migration';native_schema='seraph.core-reference-migration/1'
   if native.get('request')!=core_payload:fail('MAPPING_INTEGRITY','Native identity migration differs from its public request.')
   if native.get('source_id')!=payload['source_entity_id'] or native.get('target_id')!=payload['target_entity_id']:fail('MAPPING_INTEGRITY','Native migration endpoints differ from its request.')
  else:
   original=self._record(session,scope,payload['original_principal_id'],payload['original_operation_id'],budget,merge_only=True)
   core_payload=dict(original_operation_id=original['native_operation_id'],original_principal_id=original['principal_id'],reason=payload['reason'])
   if payload.get('confirm_compensation') is not True:fail('MAPPING_INTEGRITY','The compensation decision was not explicit.')
   kind='entity.core_reference_compensate';native_schema='seraph.core-reference-compensation/1'
  if native_input!=digest(dict(kind=kind,scope_id=scope,payload=core_payload)) or native.get('schema')!=native_schema or native.get('scope_id')!=scope:
   fail('MAPPING_INTEGRITY','The public identity command lacks its matching native execution receipt.')
  if any(value.get(key)!=native.get(key) for key in ('source_id','target_id')):fail('MAPPING_INTEGRITY','Identity receipt endpoints differ.')
  return value
 def get(self,session,scope_id,*,operation_id,original_principal_id=None):
  operation=operation_key(operation_id);principal=session.principal_id if original_principal_id is None else text(original_principal_id,'original_principal_id')
  with self.store.transaction(read_only=True):
   self._authority(session,scope_id);record=self._record(session,scope_id,principal,operation,[0])
   return dict(record=record,historical_record_only=True,current_eligibility_checked=False,authorization_granted=False)
 def list(self,session,scope_id,*,after='',limit=25):
  if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a page size from 1 to 100.')
  if not isinstance(after,str) or after and (not after.isascii() or not after.isdecimal() or len(after)>19 or not 0<int(after)<2**63):fail('INPUT_INVALID','Use the returned identity-history cursor.')
  with self.store.transaction(read_only=True):
   self._authority(session,scope_id)
   if after and not self.store.db.execute("SELECT 1 FROM outbox WHERE scope_id=? AND sequence=? AND aggregate_type='entity_merge_command'",(scope_id,int(after))).fetchone():fail('INPUT_INVALID','Use a history cursor from this scope.')
   rows=self.store.db.execute("SELECT sequence,aggregate_id,event_type,operation_id FROM outbox WHERE scope_id=? AND sequence>? AND aggregate_type='entity_merge_command' AND event_type IN ('entity.merge_applied','entity.merge_compensated') ORDER BY sequence LIMIT ?",(scope_id,int(after or '0'),limit+1)).fetchall()
   items=[];budget=[0]
   for row in rows[:limit]:
    try:reference=json.loads(row['aggregate_id'])
    except (ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','Identity history event is invalid.')
    if not isinstance(reference,list) or len(reference)!=2 or any(not isinstance(v,str) for v in reference) or reference[1]!=row['operation_id']:fail('MAPPING_INTEGRITY','Identity history event context is invalid.')
    record=self._record(session,scope_id,*reference,budget)
    if row['event_type']!=('entity.merge_applied' if record['schema']==APPLY else 'entity.merge_compensated'):fail('MAPPING_INTEGRITY','Identity history event kind differs.')
    items.append(record)
   return dict(items=items,has_more=len(rows)>limit,next_after=str(rows[limit-1]['sequence']) if len(rows)>limit else None,historical_record_only=True,authorization_granted=False)
 def compensation_preview(self,session,scope_id,*,original_operation_id,original_principal_id=None):
  operation=operation_key(original_operation_id);principal=session.principal_id if original_principal_id is None else text(original_principal_id,'original_principal_id')
  with self.store.transaction(read_only=True):
   self._authority(session,scope_id);original=self._record(session,scope_id,principal,operation,[0],merge_only=True)
   result=dict(schema='seraph.entity-merge-compensation-plan/1',scope_id=scope_id,original_operation_id=operation,original_principal_id=principal,
    source_id=original['source_id'],target_id=original['target_id'],blockers=[],execution_available=False,accepted_revisions_transferred=False,
    full_split_complete=False,authorization_granted=False,remote_observation_performed=False)
   from .entity_merge_compensation import prepare_compensation
   try:
    prepared=prepare_compensation(self.core,session,scope_id,original_operation_id=original['native_operation_id'],original_principal_id=principal)
    result.update(execution_available=True,native_receipt_digest=prepared['original_receipt_digest'],current_guard_digest=prepared['fresh_plan_digest'],assertions_to_revise=len(prepared['changes']))
   except PlatformError as error:result['blockers']=[error.code]
   result['plan_digest']=digest(result);return result
 def compensate(self,session,scope_id,*,original_operation_id,plan_digest,reason,operation_id,original_principal_id=None,confirm_compensation=False):
  if confirm_compensation is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm guarded compensation without replacing later edits or old acceptances.')
  operation_id=operation_key(operation_id);principal=session.principal_id if original_principal_id is None else text(original_principal_id,'original_principal_id')
  payload=dict(original_operation_id=operation_key(original_operation_id),original_principal_id=principal,plan_digest=text(plan_digest,'plan_digest'),reason=text(reason,'reason',2000),confirm_compensation=True)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in compensation reasons.')
  with self.store._lock:
   self._context();self._authority(session,scope_id,write=True)
   def action():
    reader=self.store.open_reader()
    try:fresh=EntityMergeCommands(reader).compensation_preview(session,scope_id,original_operation_id=payload['original_operation_id'],original_principal_id=principal)
    finally:reader.close()
    if fresh['plan_digest']!=payload['plan_digest']:fail('REVISION_CONFLICT','Review a fresh complete compensation plan.')
    if not fresh['execution_available']:fail('COMPENSATION_UNSUPPORTED','Resolve later changes and remaining reference blockers before compensation.')
    original=self._record(session,scope_id,principal,payload['original_operation_id'],[0],merge_only=True)
    child=native_id(COMPENSATE,session.principal_id,operation_id)
    native=self.core._compensate_local(session,scope_id,original_operation_id=original['native_operation_id'],original_principal_id=principal,reason=payload['reason'],operation_id=child)
    self.store._event(scope_id,'entity_merge_command',encode([session.principal_id,operation_id]),1,'entity.merge_compensated',operation_id)
    return dict(schema=COMPENSATE,scope_id=scope_id,principal_id=session.principal_id,operation_id=operation_id,request=payload,native_operation_id=child,
     source_id=native['source_id'],target_id=native['target_id'],compensation_applied=True,history_retained=True,assertions_revised=len(native['restored_assertions']),
     accepted_revisions_transferred=False,full_split_complete=False,synchronization_resumed=False)
   return self.store._command(session,scope_id,'admin',operation_id,'entity.merge_compensate',payload,action)
