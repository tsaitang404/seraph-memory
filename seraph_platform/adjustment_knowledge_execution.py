"""Internal atomic candidate revision and fresh verification request.

The new L2 head is explicitly needs_review with confidence None. Original L3
acceptance, old revisions and their reviews stay untouched; no model calls,
confidence transfer, source fabrication or automatic acceptance occur here.
"""
import re
from .core import fail,digest,text,encode
from .adjustment_knowledge_preparation import AdjustmentKnowledgePreparation,bounded_rows
from .adjustment_entity_execution import protected
from .candidate_evidence_target import CandidateEvidenceTarget
from .assertion_interpretation import AssertionInterpretation
from .review import KnowledgeReview
from .queue import JobQueue
from .entity_merge_notes import note_preservation
from .sync_identity_interlock import inspect_sync_interlock
from .retrieval_time import TemporalEligibility

REASON='Native adjustment candidate requires fresh independent verification'


class AdjustmentKnowledgeExecution(AdjustmentKnowledgePreparation):
 def apply(self,session,scope_id,*,assessment_job_id,expected_digest,operation_id):
  key=text(assessment_job_id,'assessment_job_id')
  if not isinstance(expected_digest,str) or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the unchanged native knowledge candidate preparation digest.')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   def action():
    binding=self._prepare(session,scope_id,key)
    if digest(binding)!=expected_digest:fail('REVISION_CONFLICT','Knowledge candidate prerequisites changed; prepare again.')
    return self._commit_prepared(session,scope_id,key,binding,expected_digest,operation_id)
   return self.store._command(session,scope_id,'write',operation_id,'adjustment.knowledge-candidates',dict(assessment_job_id=key,expected_digest=expected_digest),action)

 def _commit_prepared(self,session,scope_id,key,binding,expected_digest,operation_id):
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('ADJUSTMENT_CONTEXT','Prepared candidate execution requires the owning write transaction.')
  def result(state,items):return dict(schema='seraph.adjustment-knowledge-result/1',scope_id=scope_id,assessment_job_id=key,input_digest=expected_digest,state=state,items=items,knowledge_changed=bool(items),candidate_creation_only=True,independent_review_required=True,confidence_transferred=False,acceptance_changed=False,model_called=False)
  if binding['interlock']['blocked'] or any(i['state']=='held' for i in binding['items']):return result('held',[])
  expected_keys=list(binding['assertion_keys']);expected_pins=list(binding['interpretations']);versions={};review_versions={};items=[];observed={};observed_jobs={}
  for index,candidate in binding['candidates'].items():
   target=candidate['target'];aid=target['id'];version=target['revision']+1;op=digest(dict(operation_id=operation_id,target=target));rev_op='knowledge-candidate-revision:'+op;first=candidate['evidence'][0]
   arguments=dict(assertion_id=aid,body=candidate['body'],source_id=first['source_id'],source_revision=first['source_revision'],expected_revision=target['revision'],reason=REASON)
   from .evidence_producers import EvidenceProducers
   EvidenceProducers(self.store).require_new_operation(session,rev_op)
   revised=self.store.revise_assertion(session,scope_id,**arguments,operation_id=rev_op)
   if revised!=dict(assertion_id=aid,revision=version):fail('REVISION_CONFLICT','Candidate revision differs from its native plan.')
   current=self.store.get_assertion(session,scope_id,aid)
   if current['body']!=candidate['body'] or current['current_revision']!=version:fail('REVISION_CONFLICT','Candidate body differs from its prepared native meaning.')
   frame=CandidateEvidenceTarget(self.store,self.store._transaction_token,session.principal_id,scope_id,aid,version,digest(candidate['body']),digest(AssertionInterpretation(self.store)._interpret_in_snapshot(scope_id,aid,version)),rev_op,arguments,tuple((r['source_id'],r['source_revision']) for r in candidate['evidence']))
   for ref in candidate['evidence'][1:]:
    attached=self.store._create_assertion(session,scope_id,body=candidate['body'],source_id=ref['source_id'],source_revision=ref['source_revision'],operation_id='knowledge-candidate-evidence:'+digest([op,ref]),_candidate=frame)
    if attached!=revised:fail('REVISION_CONFLICT','Explicit candidate evidence resolved to a different revision.')
   feedback=KnowledgeReview(self.store).feedback(session,scope_id,aid,assertion_revision=version,kind='uncertain',reason=REASON,operation_id='knowledge-candidate-review:'+op)
   pending=feedback['review'];job_id=feedback['verification_job_id']
   if pending['status']!='needs_review' or pending['confidence'] is not None or pending['assertion_revision']!=version or job_id is None:fail('REVISION_CONFLICT','Candidate must start without a confidence score and with fresh verification work.')
   job=JobQueue(self.store).get(session,scope_id,job_id)
   if job['kind']!='knowledge.verify' or job['state']!='queued' or job['payload']['assertion_id']!=aid or job['payload']['assertion_revision']!=version or job['payload']['review_revision']!=pending['review_revision']:fail('REVISION_CONFLICT','Verification request does not target the exact new candidate revision.')
   observed_jobs[job_id]=job
   versions[aid]=version;review_versions[aid]=pending['review_revision'];observed[aid]=self.store.get_assertion(session,scope_id,aid)
   if observed[aid]['evidence']!=candidate['evidence']:fail('REVISION_CONFLICT','Candidate has evidence outside its exact independent proposal cites.')
   if not any(r['identity_key']==candidate['identity_key'] for r in expected_keys):expected_keys.append(dict(scope_id=scope_id,identity_key=candidate['identity_key'],assertion_id=aid))
   doc=candidate['interpretation']
   for entry in doc['copies']:
    basis=digest(dict(schema=doc['schema'],source_pin_digest=entry['source_pin_digest'],from_revision=doc['from_revision'],copy_from_revision=doc['copy_from_revision'],target_body_fingerprint=digest(candidate['body']),field=entry['field'],operation_id=rev_op,principal_id=session.principal_id))
    expected_pins.append(dict(scope_id=scope_id,assertion_id=aid,assertion_revision=version,field=entry['field'],stored_entity_id=entry['stored_entity_id'],retained_entity_id=entry['retained_entity_id'],body_fingerprint=digest(candidate['body']),basis_digest=basis,principal_id=session.principal_id,operation_id=rev_op))
   items.append(dict(target=target,revision=version,review_revision=pending['review_revision'],verification_job_id=job_id,review_status='needs_review',confidence=None,evidence_count=len(candidate['evidence'])))
  for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
  guard=protected(self.store,scope_id,session.principal_id,key);expected=dict(binding['protected'])
  heads=[{**r,**({'current_revision':versions[r['id']]} if r['id'] in versions else {})} for r in binding['assertion_heads']]
  reviews=[{**r,**({'revision':review_versions[r['assertion_id']]} if r['assertion_id'] in review_versions else {})} for r in binding['review_heads']]
  expected.update(assertions=digest([digest(r) for r in heads]),review_heads=digest([digest(r) for r in reviews]),assertion_interpretations=digest([digest(r) for r in expected_pins]))
  if guard!=expected or bounded_rows(self.store,scope_id,'assertion_keys')!=expected_keys or bounded_rows(self.store,scope_id,'entities')!=binding['entity_heads']:fail('REVISION_CONFLICT','Protected knowledge, keys, evidence or identity changed during candidate creation.')
  window=TemporalEligibility(self.store.clock())
  for deps in binding['checks']:
   if deps and isinstance(deps[0],dict) and 'body' in deps[0] and not window.observe(deps[0]['body']):fail('REVISION_CONFLICT','Original reviewed knowledge expired before candidate completion.')
  for item in items:
   aid=item['target']['id'];current=self.store.get_assertion(session,scope_id,aid);review=KnowledgeReview(self.store).get(session,scope_id,aid);job=JobQueue(self.store).get(session,scope_id,item['verification_job_id'])
   if current!=observed[aid] or review['review_revision']!=item['review_revision'] or review['status']!='needs_review' or review['confidence'] is not None or job!=observed_jobs[item['verification_job_id']] or job['state']!='queued' or not JobQueue(self.store)._input_current(scope_id,job['kind'],job['payload'],job['input_versions']):fail('REVISION_CONFLICT','Candidate or verification request changed before completion.')
  if note_preservation(self.store,session,scope_id,binding['members'])!=binding['notes'] or inspect_sync_interlock(self.store,scope_id,binding['members'])!=binding['interlock']:fail('REVISION_CONFLICT','Candidate note or synchronization prerequisites changed.')
  return result('candidates_created' if items else 'no_change',items)
