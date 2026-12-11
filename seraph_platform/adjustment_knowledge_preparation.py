"""Native preparation for unverified assertion candidates, never fact approval.

All fields use the existing assertion/endpoint identity rules. The old review
only gates candidate preparation; no old score, evidence set or acceptance is
promised to a proposed new revision. Candidate commit/verification is separate.
"""
from .core import fail,digest,text,encode,PlatformError
from .adjustment_execution import AdjustmentExecution
from .adjustment_policy import AdjustmentPolicy,high_impact_values,execution_values,threshold_order
from .adjustment_actions import ASSERTION_FIELDS
from .knowledge_locks import KnowledgeLocks
from .review import KnowledgeReview
from .trust import EvidenceTrust
from .promotion import Promotion
from .interpretation_revision import prepare as prepare_meaning
from .assertion_identity import identity_owners
from .privacy import credential_like
from .entity_merge_notes import note_preservation
from .sync_identity_interlock import inspect_sync_interlock
from .adjustment_entity_execution import protected


def bounded_rows(store,scope,table):
 out=[];used=0
 for row in store.db.execute('SELECT * FROM '+table+' WHERE scope_id=? ORDER BY rowid LIMIT 10001',(scope,)):
  value=dict(row);used+=len(encode(value).encode())
  if len(out)>=10000 or used>1000000:fail('ADJUSTMENT_INPUT_LIMIT','Complete candidate metadata inventory exceeds its review budget.')
  out.append(value)
 return out


class AdjustmentKnowledgePreparation:
 def __init__(self,store):self.store=store
 def _prepare(self,session,scope,key,*,_entity_projection=False):
  for permission in ('read','work'):self.store._authorize(session,scope,permission)
  context,plan,observations,assessment_digest=AdjustmentExecution(self.store)._assessment(session,scope,key)
  policy=AdjustmentPolicy(self.store).binding(scope);trust=EvidenceTrust(self.store);review=KnowledgeReview(self.store);promotion=Promotion(self.store);locks=KnowledgeLocks(self.store)
  evidence={e['id']:e['reference'] for e in context['evidence']};items=[];candidates={};checks=[];members=set();planned_keys={}
  for index,change in enumerate(plan['proposal']['changes']):
   target=change['target'];patch=change['patch'];observation=observations[index];reason=None;candidate=None;deps=[]
   if _entity_projection and target['kind']=='entity':patch={}
   if not patch:
    items.append(dict(change_index=index,target=target,state='no_change',reason=None));checks.append([]);continue
   if target['kind']!='assertion' or set(patch)-ASSERTION_FIELDS:reason='ACTION_WORKFLOW_REQUIRED'
   elif not policy['values']['enabled'] or not high_impact_values(policy['values'])['knowledge_revision']:reason='ACTION_DISABLED'
   elif not threshold_order(self.store,scope,policy['values']):reason='THRESHOLD_ORDER'
   elif observation['verdict']!='supported' or observation['meaning'] not in ('equivalent','changed'):reason='SEMANTIC_REVIEW_REQUIRED'
   else:
    old=self.store.get_assertion(session,scope,target['id']);native=review.get(session,scope,target['id']);lock=locks.get(session,scope,target_kind='assertion',target_id=target['id']);report=promotion.check(session,scope,target['id']);hold=self.store.db.execute('SELECT * FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,target['id'])).fetchone();deps.extend([old,native,lock,report,dict(hold) if hold else None])
    if old['current_revision']!=target['revision']:fail('REVISION_CONFLICT','Knowledge changed since its independently assessed proposal.')
    if lock['locked']:reason='MANUAL_LOCK'
    elif hold and hold['status'] in ('disputed','retracted'):reason='MANUAL_OR_ACCEPTANCE_HOLD'
    elif native['status']!='verified' or native['confidence'] is None or native['confidence']<execution_values(policy['values'])['adjust_at']:reason='NATIVE_REVIEW_REQUIRED'
    elif set(report['reasons'])-{'CONFIDENCE_BELOW_THRESHOLD','INDEPENDENT_EVIDENCE_REQUIRED'}:reason='NATIVE_ELIGIBILITY_REQUIRED'
    else:
     refs=[]
     for eid in observation['evidence_ids']:
      ref=evidence[eid];error,proof=promotion._source_candidate(scope,ref['source_id'],ref['source_revision']);deps.append([ref,error,proof])
      if error:reason='REVIEWED_ORIGINAL_EVIDENCE_REQUIRED';break
      entry=dict(source_id=ref['source_id'],source_revision=ref['source_revision'])
      if entry not in refs:refs.append(entry)
     if not refs:reason='REVIEWED_ORIGINAL_EVIDENCE_REQUIRED'
     if reason is None:
      from .adjustment_assertion_patch import apply as apply_assertion_patch
      proposed=apply_assertion_patch(old['body'],patch)
      if credential_like(encode(proposed)):reason='PROTECTED_CONTENT'
      else:
       try:
        meaning=prepare_meaning(self.store,session,scope,target['id'],target['revision'],proposed,_preview=bool(self.store.db.execute('PRAGMA query_only').fetchone()[0]))
        deps.append(meaning.document)
        owners=identity_owners(self.store,scope,meaning.identity_body,meaning.key)-{target['id']};deps.append(sorted(owners))
        if owners:reason='IDENTITY_COLLISION'
        endpoints={meaning.identity_body[k] for k in ('subject_id','object_entity_id') if k in meaning.identity_body}
        for field in ('subject_id','object_entity_id'):
         if field in patch and meaning.identity_body.get(field)!=patch[field]:reason='ENDPOINT_REVIEW_REQUIRED'
        for identity in sorted(endpoints):
         proof=trust.identity_get(session,scope,identity);entity_lock=locks.get(session,scope,target_kind='entity',target_id=identity);deps.extend([proof,entity_lock])
         if proof['status']!='verified':reason='IDENTITY_REVIEW_REQUIRED'
         if entity_lock['locked']:reason='MANUAL_LOCK'
        if reason is None:
         candidate=dict(target=target,body=meaning.body,identity_body=meaning.identity_body,identity_key=meaning.key,interpretation=meaning.document,evidence=sorted(refs,key=lambda r:(r['source_id'],r['source_revision'])))
         members.update(endpoints);members.update(old['body'][k] for k in ('subject_id','object_entity_id') if k in old['body']);planned_keys.setdefault(meaning.key,[]).append(index)
       except PlatformError as error:
        if error.code in ('INPUT_INVALID','IDENTITY_AMBIGUOUS','IDENTITY_REVIEW_REQUIRED','HISTORICAL_INTERPRETATION_REVIEW_REQUIRED'):reason='CANDIDATE_BODY_REVIEW_REQUIRED';deps.append(dict(error_code=error.code))
        else:raise
   items.append(dict(change_index=index,target=target,state='held' if reason else 'ready_candidate',reason=reason));checks.append(deps)
   if candidate is not None:candidates[index]=candidate
  for indices in planned_keys.values():
   if len(indices)>1:
    for index in indices:items[index].update(state='held',reason='PLANNED_IDENTITY_COLLISION');candidates.pop(index,None)
  members=sorted(members);notes=note_preservation(self.store,session,scope,members);interlock=inspect_sync_interlock(self.store,scope,members)
  return dict(**({'entity_projection':'mixed-knowledge-composition/1'} if _entity_projection else {}),schema='seraph.adjustment-knowledge-binding/1',scope_id=scope,assessment_job_id=key,assessment_digest=assessment_digest,policy=policy,promotion_policy=promotion._policy(scope),items=items,candidates=candidates,checks=checks,members=members,notes=notes,interlock=interlock,protected=protected(self.store,scope,session.principal_id,key),assertion_keys=bounded_rows(self.store,scope,'assertion_keys'),interpretations=bounded_rows(self.store,scope,'assertion_interpretations'),assertion_heads=bounded_rows(self.store,scope,'assertions'),review_heads=bounded_rows(self.store,scope,'review_heads'),entity_heads=bounded_rows(self.store,scope,'entities'))

 def preview(self,session,scope_id,*,assessment_job_id):
  key=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction(read_only=True):
   binding=self._prepare(session,scope_id,key)
   return dict(schema='seraph.adjustment-knowledge-preparation/1',scope_id=scope_id,assessment_job_id=key,input_digest=digest(binding),state='held' if binding['interlock']['blocked'] or any(i['state']=='held' for i in binding['items']) else 'ready_candidate',items=binding['items'],candidate_creation_only=True,independent_review_required=True,read_only=True,knowledge_changed=False,acceptance_changed=False,model_called=False,automatic_write_authorized=False)
