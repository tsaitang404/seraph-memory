"""Revalidate the original independent review after native candidate creation.

Current candidate usability is checked separately. This does not replay a model,
adopt routing, accept knowledge, or reinterpret the original review as new facts.
"""
import re
from .core import digest,fail,text
from .coalescence_read_proof import actor
from .coalescence_candidate_inspection import CoalescenceCandidateInspection
from .assertion_coalescence_preparation import AssertionCoalescencePreparation
from .assertion_coalescence_decision import CoalescenceDecision


class CoalescenceCandidateReview:
 def __init__(self,store):self.store=store
 def _check(self,session,scope,operation,*,_read_proof=None):
  inspection=CoalescenceCandidateInspection(self.store);audit=inspection._inspect_in_snapshot(session,scope,operation,_read_proof=_read_proof)
  if audit['current_blockers']:fail('COALESCENCE_CANDIDATE_HELD','Resolve current candidate support and knowledge holds before review revalidation.')
  principal=actor(self.store,session,scope,_read_proof)
  _,candidate=inspection._operation(principal['workspace_id'],principal['id'],operation);inputs=candidate['submission_inputs']
  receipt=AssertionCoalescencePreparation(self.store)._read(session,scope,inputs['preparation_operation_id'],_read_proof=_read_proof)
  if digest(receipt)!=inputs['preparation_digest']:fail('COALESCENCE_CANDIDATE_UNPROVEN','Original native preparation differs from the retained candidate.')
  decision=CoalescenceDecision(self.store);document=decision._document(scope,receipt['plan'])
  members=lambda items:sorted((m['assertion_id'],m['assertion_revision']) for m in items)
  if document['canonical_id']!=candidate['assertion_id'] or members(document['members'])!=members(inputs['registration_plan']['members']):fail('COALESCENCE_CANDIDATE_UNPROVEN','Original review must cover the exact complete retained component.')
  proof=decision._verify_document(session,scope,document,inputs['decision_source_id'],inputs['decision_source_revision'],_read_proof=_read_proof,_approved_extensions=audit.get('approved_extensions',[]))
  if proof['input_digest']!=inputs['decision_digest']:fail('REVISION_CONFLICT','Current independent review or declared provenance differs from candidate submission.')
  value=dict(schema='seraph.coalescence-candidate-review/1',scope_id=scope,operation_id=operation,assertion_id=candidate['assertion_id'],revision=candidate['revision'],inspection_digest=audit['inspection_digest'],decision_digest=proof['input_digest'],preparation_digest=inputs['preparation_digest'],original_review_revalidated=True,source_truth_proven=False,semantic_revalidation_required=True,canonical_routing_authorized=False,knowledge_accepted=False,read_only=True)
  return {**value,'review_digest':digest(value)}
 def preview(self,session,scope_id,*,operation_id):
  exact=text(operation_id,'operation_id')
  if exact!=operation_id:fail('INPUT_INVALID','Use the exact candidate operation ID.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_CANDIDATE_CONTEXT','Use an independent read-only candidate review snapshot.')
   return self._check(session,scope_id,exact)
 def recheck(self,session,scope_id,*,operation_id,expected_digest):
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_CANDIDATE_CONTEXT','Recheck review in the owning native write transaction.')
  self.store._admin(session)
  for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
  exact=text(operation_id,'operation_id')
  if exact!=operation_id or type(expected_digest) is not str or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the exact candidate operation and complete review digest.')
  value=self._check(session,scope_id,exact)
  if value['review_digest']!=expected_digest:fail('REVISION_CONFLICT','Candidate review inputs changed before commit.')
  return value
