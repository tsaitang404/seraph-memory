"""One-snapshot submission inputs; no candidate creation or knowledge adoption.

A saved model observation is advisory. An explicit independent review is a
separate prerequisite, and all native inputs are checked again at submission.
"""
import re
from .core import digest,encode,fail,text
from .assertion_coalescence_preparation import AssertionCoalescencePreparation
from .assertion_coalescence_assessment_tasks import CoalescenceAssessmentTasks
from .assertion_coalescence_decision import CoalescenceDecision
from .assertion_coalescence_registration_plan import CoalescenceRegistrationPlan

MAX_BYTES=262144


class CoalescenceSubmission:
 def __init__(self,store):self.store=store
 def _inputs(self,assertion,preparation,job,source,version):
  for field,value in (('assertion_id',assertion),('preparation_operation_id',preparation),('assessment_job_id',job),('decision_source_id',source)):
   if text(value,field)!=value:fail('INPUT_INVALID','Use exact native submission references.')
  if type(version) is not int or not 1<=version<2**63:fail('INPUT_INVALID','Use an exact review source revision.')
 def _check(self,session,scope,assertion,preparation,job,source,version):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('COALESCENCE_SUBMISSION_CONTEXT','Use an owning managed submission snapshot.')
  self.store._admin(session)
  for permission in ('read','work'):self.store._authorize(session,scope,permission,_fresh=True)
  state=AssertionCoalescencePreparation(self.store)._inspect_in_snapshot(session,scope,preparation)
  if not state['inputs_current']:fail('REVISION_CONFLICT','Prepare fresh complete native inputs before submission.')
  receipt=state['receipt'];history=CoalescenceAssessmentTasks(self.store).get(session,scope,job_id=job)
  if history['state']!='succeeded' or history['inputs_current'] is not True or history['assessment_status']!='current_observation' or history['assessment'] is None:fail('COALESCENCE_SUBMISSION_ASSESSMENT_REQUIRED','Use a completed current native semantic observation.')
  assessment=history['assessment']
  if assessment['preparation_operation_id']!=preparation or assessment['preparation_digest']!=digest(receipt):fail('COALESCENCE_SUBMISSION_BINDING','Observation and preparation must identify the same native inputs.')
  if assessment['all_equivalent'] is not True:fail('COALESCENCE_SUBMISSION_NOT_EQUIVALENT','Every compared statement must be equivalent; observations do not override review.')
  proof=CoalescenceDecision(self.store)._verify(session,scope,assertion,source,version)
  plan=CoalescenceRegistrationPlan(self.store)._plan(session,scope,assertion)
  members=lambda items:sorted((item['assertion_id'],item['assertion_revision']) for item in items)
  if receipt['plan']['canonical_id']!=plan['target_assertion_id'] or proof['canonical_id']!=plan['target_assertion_id'] or members(receipt['plan']['knowledge_evaluation']['items'])!=members(plan['members']) or members(proof['members'])!=members(plan['members']):fail('COALESCENCE_SUBMISSION_BINDING','Review, observation and registration must cover the same complete current component.')
  value=dict(schema='seraph.coalescence-submission-inputs/1',scope_id=scope,principal_id=session.principal_id,preparation_operation_id=preparation,preparation_digest=digest(receipt),assessment_job_id=job,assessment_digest=digest(assessment),decision_source_id=source,decision_source_revision=version,decision_digest=proof['input_digest'],registration_plan=plan,independent_review_checked=True,semantic_observation_checked=True,source_truth_proven=False,executable=False,evidence_adopted=False,coalescence_authorized=False,confidence_transferred=False,acceptance_transferred=False)
  if len(encode(value).encode())>MAX_BYTES:fail('COALESCENCE_SUBMISSION_LIMIT','Complete native submission inputs exceed their byte budget.')
  return {**value,'input_digest':digest(value)}
 def preview(self,session,scope_id,*,assertion_id,preparation_operation_id,assessment_job_id,decision_source_id,decision_source_revision):
  self._inputs(assertion_id,preparation_operation_id,assessment_job_id,decision_source_id,decision_source_revision)
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_SUBMISSION_CONTEXT','Use an independent read-only submission preview.')
   return self._check(session,scope_id,assertion_id,preparation_operation_id,assessment_job_id,decision_source_id,decision_source_revision)
 def recheck(self,session,scope_id,*,assertion_id,preparation_operation_id,assessment_job_id,decision_source_id,decision_source_revision,expected_digest):
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_SUBMISSION_CONTEXT','Recheck inside the owning native write transaction.')
  self.store._admin(session)
  for permission in ('read','work','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
  self._inputs(assertion_id,preparation_operation_id,assessment_job_id,decision_source_id,decision_source_revision)
  if type(expected_digest) is not str or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the complete native submission digest.')
  value=self._check(session,scope_id,assertion_id,preparation_operation_id,assessment_job_id,decision_source_id,decision_source_revision)
  if value['input_digest']!=expected_digest:fail('REVISION_CONFLICT','Native submission inputs changed before commit.')
  return value
