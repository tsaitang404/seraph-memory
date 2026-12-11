"""Immutable cancellation of an unconsumed source decision, never deletion.

Consumed support requires the separate contribution compensation protocol.
"""
from .core import digest, text, fail
from .models import strict_json
from .privacy import credential_like
from .split_preparation_checkpoint import receipt_ledger_intact

KIND='evidence.source_adjudication_withdrawal'
SCHEMA='seraph.source-adjudication-withdrawal/1'

def identity(value):
 return 'source-adjudication-withdraw:'+digest([value['scope_id'],value['operation_id'],digest(value)])

def native(store,session,scope,value):
 principal=store._authorize(session,scope,'read',_fresh=True)
 if not receipt_ledger_intact(store):fail('SOURCE_ADJUDICATION_UNPROVEN','Immutable withdrawal receipts are required.')
 key=identity(value)
 row=store.db.execute('SELECT input_digest,result_json,length(CAST(result_json AS BLOB)) AS bytes FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],value['principal_id'],key)).fetchone()
 if row is None:return None
 if row['bytes']>8192:fail('SOURCE_ADJUDICATION_UNPROVEN','Withdrawal receipt exceeds its byte budget.')
 try:
  result=strict_json(row['result_json']);request=result['request']
  if result.get('schema')=='seraph.source-adjudication-withdrawal/2':
   from .source_compensation_execution import native_record
   saved=native_record(store,session,scope,value)
   if saved is None:raise ValueError()
   expected=dict(schema='seraph.source-adjudication-withdrawal/2',scope_id=scope,principal_id=value['principal_id'],operation_id=key,adjudication_digest=digest(value),request=request,withdrawn=True,compensated=True,compensation_operation_id=saved['operation_id'],compensation_digest=digest(saved))
   native_request=saved['request'];bound=dict(source_review_job_id=native_request['source_review_job_id'],expected_digest=native_request['expected_digest'],reason=native_request['reason'],confirm_withdraw=True)
   if result!=expected or request!=bound or row['input_digest']!=digest(dict(kind=KIND,scope_id=scope,payload=request)):raise ValueError()
   return result
  expected=dict(schema=SCHEMA,scope_id=scope,principal_id=value['principal_id'],operation_id=key,adjudication_digest=digest(value),request=request,withdrawn=True,evidence_appended=False,confidence_changed=False,knowledge_accepted=False,model_called=False)
  if result!=expected or set(request)!={'source_review_job_id','expected_digest','reason','confirm_withdraw'} or request['source_review_job_id']!=value['basis']['source_review_job_id'] or request['confirm_withdraw'] is not True or type(request['expected_digest']) is not str or len(request['expected_digest'])!=64 or text(request['reason'],'reason',1500)!=request['reason'] or credential_like(request['reason']) or row['input_digest']!=digest(dict(kind=KIND,scope_id=scope,payload=request)):raise ValueError()
 except (ValueError,KeyError,TypeError,RecursionError):fail('SOURCE_ADJUDICATION_UNPROVEN','Withdrawal differs from its immutable native receipt.')
 return result

class SourceAdjudicationWithdrawal:
 def __init__(self,store):self.store=store
 def _preview(self,session,scope,job):
  from .source_review_adjudication import SourceAdjudication
  value=SourceAdjudication(self.store)._native(session,scope,job)
  if value is None:fail('NOT_FOUND','No native source decision is recorded.')
  previous=native(self.store,session,scope,value);b=value['basis']
  # A consumed source may have propagated to later revisions. Never declare
  # cancellation sufficient merely because today's source task became stale.
  consumed=self.store.db.execute('SELECT 1 FROM evidence_contributions WHERE scope_id=? AND assertion_id=? AND source_id=? AND source_revision=? LIMIT 1',(scope,b['assertion_id'],b['source_id'],b['source_revision'])).fetchone() is not None
  plan=dict(schema='seraph.source-adjudication-withdrawal-preview/1',scope_id=scope,source_review_job_id=job,extension_id=b['extension_id'],adjudication_principal_id=value['principal_id'],adjudication_digest=digest(value),decision_actor=session.principal_id,actor_is_original_owner=session.principal_id==value['principal_id'],withdrawn=previous is not None,compensation_required=consumed,executable=previous is None and not consumed and session.principal_id==value['principal_id'],read_only=True,evidence_appended=False,confidence_changed=False,knowledge_accepted=False,model_called=False)
  return {**plan,'preview_digest':digest(plan)},value
 def preview(self,session,scope_id,*,source_review_job_id):
  with self.store.transaction(read_only=True):return self._preview(session,scope_id,source_review_job_id)[0]
 def apply(self,session,scope_id,*,source_review_job_id,expected_digest,reason,operation_id,confirm_withdraw=False):
  if confirm_withdraw is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly withdraw this exact unconsumed decision.')
  reason=text(reason,'reason',1500)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in withdrawal reasons.')
  if type(expected_digest) is not str or len(expected_digest)!=64 or any(c not in '0123456789abcdef' for c in expected_digest):fail('INPUT_INVALID','Use the complete withdrawal preview digest.')
  request=dict(source_review_job_id=source_review_job_id,expected_digest=expected_digest,reason=reason,confirm_withdraw=True)
  with self.store.transaction():
   self.store._admin(session)
   for permission in ('read','write','accept','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   def action():
    plan,value=self._preview(session,scope_id,source_review_job_id)
    if not plan['actor_is_original_owner']:fail('EXTENSION_ADOPTION_ACTOR_REQUIRED','Only the actual original adoption owner may withdraw its decision.')
    if plan['preview_digest']!=expected_digest:fail('REVISION_CONFLICT','Withdrawal inputs changed; read a fresh preview.')
    if plan['compensation_required']:fail('SOURCE_ADJUDICATION_COMPENSATION_REQUIRED','Already contributed support requires contribution withdrawal and knowledge pause first.')
    if plan['withdrawn']:fail('SOURCE_ADJUDICATION_WITHDRAWN','Decision was already withdrawn; replay the original operation instead.')
    key=identity(value)
    def record():
     result=dict(schema=SCHEMA,scope_id=scope_id,principal_id=session.principal_id,operation_id=key,adjudication_digest=digest(value),request=request,withdrawn=True,evidence_appended=False,confidence_changed=False,knowledge_accepted=False,model_called=False)
     self.store._event(scope_id,'coalescence_extension',value['basis']['extension_id'],value['basis']['source_revision'],'assertion.evidence_source_adjudication_withdrawn',key)
     return result
    saved=self.store._command(session,scope_id,'accept',key,KIND,request,record)
    return dict(schema='seraph.source-adjudication-withdrawal-receipt/1',scope_id=scope_id,source_review_job_id=source_review_job_id,extension_id=plan['extension_id'],adjudication_digest=digest(value),withdrawal_digest=digest(saved),withdrawn=True,evidence_appended=False,confidence_changed=False,knowledge_accepted=False,model_called=False)
   return self.store._command(session,scope_id,'accept',operation_id,'evidence.source_adjudication_withdraw',request,action)

def compensated_marker(store,session,scope,decision,saved):
 """Trusted final marker, only after the same native compensation has recorded its effects."""
 from .source_compensation_execution import native_record
 value=native_record(store,session,scope,decision)
 if value is None or value!=saved or decision['principal_id']!=session.principal_id:fail('SOURCE_COMPENSATION_UNPROVEN','Use the exact native compensation record under its actual owner.')
 r=value['request'];request=dict(source_review_job_id=r['source_review_job_id'],expected_digest=r['expected_digest'],reason=r['reason'],confirm_withdraw=True);key=identity(decision)
 def effect():return dict(schema='seraph.source-adjudication-withdrawal/2',scope_id=scope,principal_id=session.principal_id,operation_id=key,adjudication_digest=digest(decision),request=request,withdrawn=True,compensated=True,compensation_operation_id=value['operation_id'],compensation_digest=digest(value))
 result=store._command(session,scope,'accept',key,KIND,request,effect)
 if native(store,session,scope,decision)!=result:fail('SOURCE_COMPENSATION_UNPROVEN','Complete compensated decision marker is required.')
 return result
