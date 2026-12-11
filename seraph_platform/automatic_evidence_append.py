"""Policy-delegated append based on native confidence, never model self-scores."""
import re
from .core import digest,fail,text,PlatformError
from .evidence_append_policy import EvidenceAppendPolicy
from .evidence_review_inbox import EvidenceReviewInbox
from .coalescence_extension_preparation import ExtensionPreparation
from .coalescence_extension_decisions import ExtensionDecisions
from .coalescence_extension_apply import ExtensionApply
from .review import KnowledgeReview
from .promotion import Promotion

class AutomaticEvidenceAppend:
 def __init__(self,store):self.store=store
 def _evaluate(self,session,scope,key):
  if not self.store.db.in_transaction or self.store._transaction_token is None or not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('AUTO_EVIDENCE_CONTEXT','Evaluate within an owning read-only section.')
  self.store._authorize(session,scope,'read',_fresh=True);policy=EvidenceAppendPolicy(self.store)._read(scope);inbox=EvidenceReviewInbox(self.store).get(session,scope,extension_id=key);reasons=[];review=None;prepared=None;proof=None;confirm=False
  if not policy['values']['enabled']:reasons.append('POLICY_DISABLED')
  if inbox['state']!='pending_evidence':reasons.append('SUPPORT_ALREADY_ACTIVE' if inbox['state']=='active_support' else 'SOURCE_OR_ROUTING_HELD')
  assessment=inbox['assessment'];observation=None if assessment is None else assessment['observation'];adjudication=None
  if policy['values']['enabled'] and observation is not None and observation['verdict']!='supports' and inbox['state']=='pending_evidence':
   from .evidence_source_reviews import EvidenceSourceReviews
   from .source_review_adjudication import SourceAdjudication
   try:
    candidate=EvidenceSourceReviews(self.store).current(session,scope,extension_id=key)
    if candidate is not None and candidate['state']=='succeeded' and candidate['inputs_current']:
     resolved=SourceAdjudication(self.store).get(session,scope,source_review_job_id=candidate['job_id'])
     if resolved is not None and resolved['eligible_for_preparation']:
      adjudication=resolved['adjudication_digest'];assessment=dict(job_id=candidate['job_id'],observation=resolved['observation']);observation=resolved['observation']
   except PlatformError as error:
    if error.code not in ('AUTO_VERIFY_DISABLED','SOURCE_REVIEW_NOT_REQUIRED'):raise
  if observation is None:reasons.append('CURRENT_SOURCE_ASSESSMENT_REQUIRED')
  elif observation['verdict']!='supports':reasons.append('SOURCE_SUPPORT_NOT_CONFIRMED');confirm=True
  review=KnowledgeReview(self.store).get(session,scope,inbox['assertion_id'],assertion_revision=inbox['assertion_revision']);confidence=review['confidence']
  if review['status']!='verified' or confidence is None:reasons.append('CANONICAL_CONFIDENCE_REQUIRED');confirm=True
  else:
   if confidence<policy['values']['confirm_below']:reasons.append('AGENT_CONFIRMATION_REQUIRED');confirm=True
   if confidence<policy['values']['append_at']:reasons.append('BELOW_APPEND_THRESHOLD')
  error,source=Promotion(self.store)._source_candidate(scope,inbox['source_id'],inbox['source_revision'])
  if error:reasons.append(error)
  else:proof=digest(source)
  if observation is not None and observation['verdict']=='supports' and inbox['state']=='pending_evidence':
   prepared=ExtensionPreparation(self.store).preview(session,scope,extension_id=key,job_id=assessment['job_id'])
  binding=dict(adjudication_digest=adjudication,policy=digest(policy),inbox=digest(inbox),review=digest(review),source_proof=proof,preparation_digest=None if prepared is None else prepared['preparation_digest'])
  value=dict(schema='seraph.automatic-evidence-decision/1',scope_id=scope,extension_id=key,policy_revision=policy['revision'],assertion_id=inbox['assertion_id'],assertion_revision=inbox['assertion_revision'],confidence=confidence,eligible=not reasons,reasons=sorted(set(reasons)),agent_confirmation_required=confirm,assessment_job_id=None if assessment is None else assessment['job_id'],preparation_digest=None if prepared is None else prepared['preparation_digest'],binding_digest=digest(binding),evidence_appended=False,model_called=False,read_only=True)
  return {**value,'input_digest':digest(value)}
 def preview(self,session,scope_id,*,extension_id):
  key=text(extension_id,'extension_id')
  if key!=extension_id:fail('INPUT_INVALID','Use the exact pending extension ID.')
  with self.store.transaction(read_only=True):return self._evaluate(session,scope_id,key)
 def apply(self,session,scope_id,*,extension_id,expected_digest,operation_id):
  key=text(extension_id,'extension_id');payload=dict(extension_id=key,expected_digest=expected_digest)
  if key!=extension_id or type(expected_digest) is not str or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the exact extension ID and complete decision digest.')
  with self.store.transaction():
   if self.store.db.execute('PRAGMA query_only').fetchone()[0] or self.store._read_authority is not None or getattr(self.store,'_reader',False):fail('AUTO_EVIDENCE_CONTEXT','Use a genuine owning writer for automatic append.')
   principal=self.store._admin(session)
   for permission in ('read','write','accept','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   def action():
    self.store.db.execute('PRAGMA query_only=ON')
    try:decision=self._evaluate(session,scope_id,key)
    finally:self.store.db.execute('PRAGMA query_only=OFF')
    if decision['input_digest']!=expected_digest:fail('REVISION_CONFLICT','Automatic append inputs or policy changed; evaluate again.')
    if not decision['eligible']:fail('AUTO_EVIDENCE_HELD','Current policy, native confidence and verified source must permit append.')
    approve='aea:'+digest([principal['workspace_id'],session.principal_id,scope_id,operation_id,'approve']);append='aea:'+digest([principal['workspace_id'],session.principal_id,scope_id,operation_id,'append']);reason='Automatic evidence append under policy revision '+str(decision['policy_revision'])
    ExtensionDecisions(self.store).approve(session,scope_id,extension_id=key,job_id=decision['assessment_job_id'],preparation_digest=decision['preparation_digest'],reason=reason,operation_id=approve,confirm_approve=True)
    applied=ExtensionApply(self.store).apply(session,scope_id,approval_principal_id=session.principal_id,approval_operation_id=approve,reason=reason,operation_id=append,confirm_apply=True)
    return dict(schema='seraph.automatic-evidence-append/1',scope_id=scope_id,extension_id=key,decision_digest=expected_digest,policy_revision=decision['policy_revision'],application=applied,policy_delegated=True,model_called=False,knowledge_accepted=False)
   return self.store._command(session,scope_id,'accept',operation_id,'evidence_append.automatic_apply',payload,action)
