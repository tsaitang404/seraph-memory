"""Explicit administrator cross-version withdrawal transaction.

All affected versions retain evidence/history. Historical reviews may be held,
but only the current L2 revision gets a runnable verification job. Independent
versions outside the proven root lineage keep their review and acceptance.
"""
import re
from .core import fail,text,digest,identifier
from .privacy import credential_like
from .evidence_inheritance import EvidenceInheritance
from .evidence_withdrawals import EvidenceWithdrawals
from .review import KnowledgeReview
from .evidence_tasks import enqueue as enqueue_evidence

SCHEMA='seraph.evidence-propagation-preview/1'


class EvidencePropagation:
 def __init__(self,store):self.store=store
 def _authority(self,session,scope):
  self.store._admin(session)
  for permission in ('read','write','accept'):self.store._authorize(session,scope,permission)
 def _preview(self,session,scope,contribution):
  base=EvidenceWithdrawals(self.store).preview(session,scope,contribution_id=contribution)
  impact=EvidenceInheritance(self.store)._withdrawal_impact(scope,contribution)
  # These three are exactly the old command's single-version boundary. All
  # producer/scope/source/decision/withdrawal guards remain authoritative.
  replaced={'TARGET_REVISION_CHANGED','ACCEPTED_VERSION_DIFFERS','INHERITED_EVIDENCE_RUNTIME_REQUIRED'}
  root_authority=dict(schema='seraph.evidence-root-authority/1',kind='producer_binding',supported='PRODUCER_UNPROVEN' not in base['blockers'])
  if base['contribution']['kind'] is None:
   from .evidence_root_authority import native_original
   native=native_original(self.store,scope,contribution)
   root_authority=dict(schema='seraph.evidence-root-authority/1',kind='native_original',supported=native['supported'],native=native)
   if native['supported']:replaced.add('PRODUCER_UNPROVEN')
  blockers=[b for b in base['blockers'] if b not in replaced]
  if not impact['derived_contributions']:blockers.append('USE_VERSION_BOUND_WITHDRAWAL')
  if impact.get('cross_assertion_descendants',0):blockers.append('CROSS_ASSERTION_PROPAGATION_REQUIRED')
  versions=sorted({e['assertion_revision'] for e in impact['edges'] if e['assertion_id']==base['contribution']['assertion_id'] and e['active_original_roots_before']>e['active_original_roots_after']})
  reviews=KnowledgeReview(self.store);key=base['contribution']['assertion_id']
  targets=[dict(assertion_revision=version,review=reviews.get(session,scope,key,assertion_revision=version),
                queue_verification=version==base['current_assertion_revision']) for version in versions]
  acceptance=base['acceptance'];pause=bool(acceptance and acceptance['status']=='accepted' and acceptance['accepted_revision'] in versions)
  value=dict(schema=SCHEMA,scope_id=scope,contribution_id=contribution,base=base,inheritance_impact=impact,targets=targets,
             pause_acceptance=pause,root_authority=root_authority,blockers=sorted(set(blockers)),read_only=True,model_called=False,physical_edges_deleted=0)
  return {**value,'preview_digest':digest(value),'executable':not blockers,'public_tool_registered':True}
 def preview(self,session,scope_id,*,contribution_id):
  contribution_id=text(contribution_id,'contribution_id')
  with self.store.transaction(read_only=True):
   self._authority(session,scope_id);return self._preview(session,scope_id,contribution_id)
 def _hold(self,session,scope,key,version,reason,root,operation):
  request=dict(assertion_id=key,assertion_revision=version,contribution_id=root,reason=reason)
  def effect():
   # The outer fresh complete plan authorizes this exact historical revision.
   # Do not call feedback(), which intentionally requires the current L2 head.
   feedback=identifier();self.store.db.execute('INSERT INTO knowledge_feedback VALUES (?,?,?,?,?,?,?,?,?)',
    (feedback,scope,key,version,'uncertain',reason,session.principal_id,operation,self.store.clock()))
   self.store._event(scope,'assertion',key,version,'feedback.recorded',operation)
   reviews=KnowledgeReview(self.store);selected=reviews.get(session,scope,key,assertion_revision=version)
   current=self.store.db.execute('SELECT current_revision FROM assertions WHERE id=? AND scope_id=?',(key,scope)).fetchone()[0]
   # Historical holds may have advanced the shared review head. A current
   # task must bind the new head, never an older selected review revision.
   if (selected['status']!='needs_review' or selected['confidence'] is not None
       or (current==version and selected['selected_review_revision']!=selected['review_revision'])):
    review_version=reviews._write(session,scope,key,version,'needs_review',None,reason,[],operation)
   else:review_version=selected['selected_review_revision']
   job=None
   if current==version:
    job=enqueue_evidence(self.store,scope,kind='knowledge.verify',dedupe_key=f'verify:{key}:{review_version}',
     payload=dict(assertion_id=key,assertion_revision=version,review_revision=review_version),
     input_versions=[dict(type='assertion',id=key,revision=version),dict(type='review',id=key,revision=review_version)])
   return dict(assertion_revision=version,feedback_id=feedback,review_revision=review_version,status='needs_review',confidence=None,
               verification_job_id=job['id'] if job else None,historical_reconciliation_required=version!=current)
  return self.store._command(session,scope,'write',operation,'evidence.inheritance_hold',request,effect)
 def apply(self,session,scope_id,*,contribution_id,preview_digest,reason,operation_id,confirm_withdraw=False):
  if confirm_withdraw is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm withdrawal and the complete version impact.')
  contribution_id=text(contribution_id,'contribution_id');reason=text(reason,'reason',1500);operation_id=text(operation_id,'operation_id')
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in withdrawal reasons.')
  if not isinstance(preview_digest,str) or not re.fullmatch('[0-9a-f]{64}',preview_digest):fail('INPUT_INVALID','Use the complete fresh propagation preview digest.')
  request=dict(contribution_id=contribution_id,preview_digest=preview_digest,reason=reason,confirm_withdraw=True)
  with self.store.transaction():
   self._authority(session,scope_id)
   def effect():
    plan=self._preview(session,scope_id,contribution_id)
    if plan['preview_digest']!=preview_digest:fail('REVISION_CONFLICT','Evidence or knowledge changed; review the complete impact again.')
    if plan['blockers']:fail('REVIEW_REQUIRED','Resolve the propagation blockers first.')
    key=plan['base']['contribution']['assertion_id'];principal=self.store._principal(session)
    prefix='evidence-propagation:'+digest(operation_id)
    leaves=[prefix+':hold:'+str(t['assertion_revision']) for t in plan['targets']]
    if plan['pause_acceptance']:leaves.append(prefix+':pause')
    for leaf in leaves:
     if self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],session.principal_id,leaf)).fetchone():
      fail('EVIDENCE_WITHDRAWAL_REUSED','A previous command cannot be adopted as a new propagation effect.')
    self.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',
     (contribution_id,principal['workspace_id'],scope_id,session.principal_id,operation_id,preview_digest,reason,self.store.clock()))
    # One evidence epoch per affected revision fences queued, running and retry
    # jobs before any new verification is queued. Do not touch other versions.
    for target in plan['targets']:
     self.store._event(scope_id,'assertion',key,target['assertion_revision'],'evidence.contribution_withdrawn',operation_id)
    holds=[self._hold(session,scope_id,key,t['assertion_revision'],reason,contribution_id,prefix+':hold:'+str(t['assertion_revision'])) for t in plan['targets']]
    acceptance=None
    if plan['pause_acceptance']:
     old=plan['base']['acceptance']
     acceptance=self.store.accept(session,scope_id,key,assertion_revision=old['accepted_revision'],
      expected_assertion_revision=plan['base']['current_assertion_revision'],expected_acceptance_revision=old['revision'],
      status='disputed',reason=reason,operation_id=prefix+':pause')
    return dict(schema='seraph.evidence-propagation-receipt/1',scope_id=scope_id,contribution_id=contribution_id,
                assertion_id=key,withdrawn=True,holds=holds,acceptance_disputed=acceptance,
                physical_edges_deleted=0,model_called=False,public_tool_registered=True)
   return self.store._command(session,scope_id,'accept',operation_id,'evidence.propagation_withdraw',request,effect)
