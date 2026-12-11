"""Native durable input revalidation; no semantic verdict or evidence adoption.

Use the actual current queue caller, never a session synthesized from payload.
Completion is an observation and cannot authorize a future coalescence writer.
"""
import re
from .core import digest,fail,text,PlatformError
from .queue import JobQueue
from .assertion_coalescence_preparation import AssertionCoalescencePreparation,SCHEMA as PREPARATION

KIND='knowledge.coalescence-input-review'
PAYLOAD='seraph.coalescence-input-review-task/1'
RECIPE=digest(dict(schema=PAYLOAD,kind=KIND,native_inputs_only=True,semantic_review_required=True,evidence_adopted=False))


def versions(receipt):
 refs=[dict(type='assertion',id=i['assertion_id'],revision=i['assertion_revision']) for i in receipt['plan']['knowledge_evaluation']['items']]
 if not 1<=len(refs)<=100 or len({r['id'] for r in refs})!=len(refs):fail('ASSERTION_COALESCENCE_LIMIT','Use a complete input task within the native 100-reference budget.')
 return sorted(refs,key=lambda r:r['id'])


def inputs_current(store,session,scope,payload,refs):
 # Missing live authority is not evidence of obsolete task inputs.
 store._admin(session);store._authorize(session,scope,'read',_fresh=True)
 if type(payload) is not dict or set(payload)!={'schema','recipe_digest','principal_id','preparation_operation_id','preparation_digest'} or payload['schema']!=PAYLOAD or payload['recipe_digest']!=RECIPE or payload['principal_id']!=session.principal_id:return False
 if not isinstance(payload['preparation_operation_id'],str) or not payload['preparation_operation_id'] or payload['preparation_operation_id']!=payload['preparation_operation_id'].strip() or len(payload['preparation_operation_id'])>200:return False
 if not isinstance(payload['preparation_digest'],str) or not re.fullmatch('[a-f0-9]{64}',payload['preparation_digest']):return False
 try:
  state=AssertionCoalescencePreparation(store)._inspect_in_snapshot(session,scope,payload['preparation_operation_id']);receipt=state['receipt']
  return receipt['schema']==PREPARATION and state['inputs_current'] and digest(receipt)==payload['preparation_digest'] and refs==versions(receipt)
 except PlatformError:return False


class CoalescenceInputTasks:
 def __init__(self,store):self.store=store;self.queue=JobQueue(store);self.preparations=AssertionCoalescencePreparation(store)
 def enqueue(self,session,scope_id,*,preparation_operation_id,confirm_enqueue=False):
  if confirm_enqueue is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Confirm queuing input revalidation only; no evidence is adopted.')
  operation=text(preparation_operation_id,'preparation_operation_id')
  if operation!=preparation_operation_id:fail('INPUT_INVALID','Use the exact preparation operation ID.')
  with self.store.transaction():
   self.preparations._authority(session,scope_id,True)
   state=self.preparations._inspect_in_snapshot(session,scope_id,operation);receipt=state['receipt']
   if receipt['schema']!=PREPARATION:fail('ASSERTION_PREPARATION_UPGRADE_REQUIRED','Prepare fresh native queue observations before enqueuing historical inputs.')
   if not state['inputs_current']:fail('REVISION_CONFLICT','Preparation inputs changed; inspect a fresh complete plan.')
   payload=dict(schema=PAYLOAD,recipe_digest=RECIPE,principal_id=session.principal_id,preparation_operation_id=operation,preparation_digest=digest(receipt))
   return self.queue._enqueue(scope_id,kind=KIND,dedupe_key='coalescence-input-review:'+digest([session.principal_id,operation,RECIPE]),payload=payload,input_versions=versions(receipt),_session=session)
 def run_one(self,session,scope_id,*,job_id=None):
  with self.store.transaction():
   self.preparations._authority(session,scope_id)
   self.store._authorize(session,scope_id,'work',_fresh=True)
   job=self.queue.claim(session,scope_id,kinds=[KIND],job_id=job_id)
   if job is None:return dict(state='idle',evidence_adopted=False)
   result=dict(schema='seraph.coalescence-input-review-result/1',preparation_digest=job['payload']['preparation_digest'],inputs_revalidated=True,model_called=False,network_request_made=False,knowledge_changed=False,semantic_equivalence_proven=False,independent_review_required=True,evidence_adopted=False,confidence_transferred=False,acceptance_transferred=False,task_exemptions_granted=False,coalescence_authorized=False)
   # Queue completion repeats the same full input check after claiming and
   # fences the exact real worker generation. There is no model/network effect.
   return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=result)
