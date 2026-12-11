"""Revalidate saved native semantic observations without invoking a provider."""
import re
from .core import digest,fail,text
from .coalescence_read_proof import actor
from .models import strict_json
from .queue import JobQueue
from .coalescence_candidate_review import CoalescenceCandidateReview
from .coalescence_candidate_inspection import CoalescenceCandidateInspection
from .assertion_coalescence_preparation import AssertionCoalescencePreparation
from .assertion_coalescence_assessment import CoalescenceAssessment,RECIPE
from .assertion_coalescence_assessment_tasks import KIND,SCHEMA,references,_validate_saved


class CoalescenceCandidateSemantics:
 def __init__(self,store):self.store=store
 def _check(self,session,scope,operation,*,_read_proof=None):
  principal=actor(self.store,session,scope,_read_proof)
  if _read_proof is None:self.store._authorize(session,scope,'work',_fresh=True)
  review=CoalescenceCandidateReview(self.store)._check(session,scope,operation,_read_proof=_read_proof)
  _,candidate=CoalescenceCandidateInspection(self.store)._operation(principal['workspace_id'],principal['id'],operation);inputs=candidate['submission_inputs']
  receipt=AssertionCoalescencePreparation(self.store)._read(session,scope,inputs['preparation_operation_id'],_read_proof=_read_proof)
  context,_,binding=CoalescenceAssessment(self.store)._context(session,scope,inputs['preparation_operation_id'],receipt,_read_proof=_read_proof)
  key=inputs['assessment_job_id'];args=(scope,key)
  sizes=self.store.db.execute('SELECT length(CAST(payload_json AS BLOB)),length(CAST(input_versions_json AS BLOB)),coalesce(length(CAST(result_json AS BLOB)),0) FROM jobs WHERE scope_id=? AND id=?',args).fetchone()
  if sizes is None:fail('NOT_FOUND','Original semantic task is unavailable.')
  if any(n>limit for n,limit in zip(sizes,(262144,32768,262144))):fail('COALESCENCE_ASSESSMENT_HISTORY_INVALID','Complete retained task exceeds its byte budget.')
  raw=self.store.db.execute('SELECT payload_json,input_versions_json,result_json FROM jobs WHERE scope_id=? AND id=?',args).fetchone()
  try:
   parsed=[strict_json(value) if value is not None else None for value in raw]
  except (ValueError,TypeError,RecursionError,UnicodeError):fail('COALESCENCE_ASSESSMENT_HISTORY_INVALID','Retained task contains invalid closed JSON.')
  if _read_proof is not None:
   actor(self.store,session,scope,_read_proof);self.store._authorize(session,scope,'read',_fresh=True)
   job=JobQueue(self.store)._read(scope,key)
  else:job=JobQueue(self.store).get(session,scope,key)
  expected=dict(schema=SCHEMA,recipe_digest=RECIPE,principal_id=principal['id'],binding=binding)
  if job['kind']!=KIND or job['payload']!=expected or job['input_versions']!=references(receipt,binding,scope) or parsed!=[job['payload'],job['input_versions'],job['result']]:fail('COALESCENCE_CANDIDATE_SEMANTICS_CHANGED','Retained observation differs from the exact preparation, current model, actor or comparison context.')
  if job['state']!='succeeded':fail('COALESCENCE_CANDIDATE_SEMANTICS_REQUIRED','A successful retained semantic task is required.')
  result=_validate_saved(job,binding,context,scope)
  if result['all_equivalent'] is not True or digest(result)!=inputs['assessment_digest']:fail('COALESCENCE_CANDIDATE_SEMANTICS_CHANGED','Retained semantic result differs from the candidate submission.')
  value=dict(schema='seraph.coalescence-candidate-semantics/1',scope_id=scope,operation_id=operation,assertion_id=candidate['assertion_id'],revision=candidate['revision'],inspection_digest=review['inspection_digest'],review_digest=review['review_digest'],assessment_job_id=key,assessment_digest=digest(result),model_revision=binding['model_revision'],request_digest=binding['request_digest'],original_review_revalidated=True,semantic_observation_revalidated=True,model_called_now=False,provider_execution_proven=False,source_truth_proven=False,canonical_routing_authorized=False,knowledge_accepted=False,read_only=True)
  return {**value,'semantic_digest':digest(value)}
 def preview(self,session,scope_id,*,operation_id):
  exact=text(operation_id,'operation_id')
  if exact!=operation_id:fail('INPUT_INVALID','Use the exact candidate operation ID.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_CANDIDATE_CONTEXT','Use an independent read-only semantic revalidation snapshot.')
   return self._check(session,scope_id,exact)
 def recheck(self,session,scope_id,*,operation_id,expected_digest):
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_CANDIDATE_CONTEXT','Recheck semantics inside the owning native write transaction.')
  self.store._admin(session)
  for permission in ('read','work','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
  exact=text(operation_id,'operation_id')
  if exact!=operation_id or type(expected_digest) is not str or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the exact candidate operation and complete semantic digest.')
  value=self._check(session,scope_id,exact)
  if value['semantic_digest']!=expected_digest:fail('REVISION_CONFLICT','Candidate semantic inputs changed before commit.')
  return value
