"""Durable exact-input preparation, not approval or evidence adoption.

Stored in the existing immutable native operation journal. No source, schema,
queue, confidence, acceptance or knowledge identity is created by preparation.
"""
import re
from .core import digest,encode,fail,text,PlatformError
from .privacy import credential_like
from .coalescence_read_proof import actor
from .models import strict_json
from .assertion_coalescence import AssertionCoalescence
from .split_preparation_checkpoint import receipt_ledger_intact

KIND='assertion.coalescence_prepare'
SCHEMA='seraph.assertion-coalescence-preparation/2'
MAX_BYTES=262144


class AssertionCoalescencePreparation:
 def __init__(self,store):self.store=store
 def _authority(self,session,scope,write=False,*,_read_proof=None):
  if write and _read_proof is not None:fail('COALESCENCE_READ_CONTEXT','Native read proof cannot authorize a write.')
  principal=actor(self.store,session,scope,_read_proof)
  for permission in (('read','write','accept') if write else ('read',)):self.store._authorize(session,scope,permission,_fresh=True)
  if not receipt_ledger_intact(self.store):fail('ASSERTION_PREPARATION_INTEGRITY','Native operation history guards are required.')
  return principal
 def prepare(self,session,scope_id,*,assertion_id,preview_digest,reason,operation_id,confirm_prepare=False):
  if confirm_prepare is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm recording exact preparation inputs; no evidence is adopted.')
  exact=text(assertion_id,'assertion_id');reason=text(reason,'reason',2000)
  if exact!=assertion_id or not isinstance(preview_digest,str) or not re.fullmatch('[a-f0-9]{64}',preview_digest):fail('INPUT_INVALID','Use exact knowledge identity and preview digest.')
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in preparation reasons.')
  payload=dict(assertion_id=exact,preview_digest=preview_digest,reason=reason,confirm_prepare=True)
  with self.store.transaction():
   self._authority(session,scope_id,True)
   def action():
    principal=self._authority(session,scope_id,True);plan=AssertionCoalescence(self.store)._evidence_plan(session,scope_id,exact)
    if plan['plan_digest']!=preview_digest:fail('REVISION_CONFLICT','Preparation inputs changed; inspect a fresh complete plan.')
    if plan['blockers']:fail('ASSERTION_PREPARATION_HELD','Resolve native knowledge and evidence holds before preparing.')
    from .assertion_preparation_journal import capture
    observation=capture(self.store)
    value=dict(queue_observation=observation,schema=SCHEMA,scope_id=scope_id,workspace_id=principal['workspace_id'],principal_id=session.principal_id,operation_id=operation_id,request=payload,plan=plan,status='prepared_inputs',created_at=float(self.store.clock()),executable=False,evidence_adopted=False,confidence_transferred=False,acceptance_transferred=False,knowledge_changed=False,independent_review_required=True)
    if len(encode(value).encode())>MAX_BYTES:fail('ASSERTION_COALESCENCE_LIMIT','Complete preparation receipt exceeds its byte budget.')
    return value
   return self.store._command(session,scope_id,'admin',operation_id,KIND,payload,action)
 def _read(self,session,scope,operation,*,_read_proof=None):
  principal=self._authority(session,scope,_read_proof=_read_proof)
  args=(principal['workspace_id'],principal['id'],operation)
  size=self.store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
  if size is None:fail('NOT_FOUND','Preparation is unavailable for this actor.')
  if size[0]>MAX_BYTES:fail('ASSERTION_COALESCENCE_LIMIT','Preparation receipt exceeds its byte budget.')
  row=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
  try:
   value=strict_json(row['result_json']);request=value['request'];plan=value['plan']
   if value['schema'] not in ('seraph.assertion-coalescence-preparation/1',SCHEMA) or value['scope_id']!=scope or value['workspace_id']!=args[0] or value['principal_id']!=args[1] or value['operation_id']!=operation:raise ValueError()
   if set(request)!={'assertion_id','preview_digest','reason','confirm_prepare'} or request['confirm_prepare'] is not True or value['status']!='prepared_inputs':raise ValueError()
   if row['input_digest']!=digest(dict(kind=KIND,scope_id=scope,payload=request)):raise ValueError()
   original=dict(plan);expected=original.pop('plan_digest')
   if expected!=request['preview_digest'] or digest(original)!=expected or plan['scope_id']!=scope or plan['blockers'] or plan['schema']!='seraph.assertion-coalescence-evidence-plan/3':raise ValueError()
   if any(value[k] is not False for k in ('executable','evidence_adopted','confidence_transferred','acceptance_transferred','knowledge_changed')) or value['independent_review_required'] is not True:raise ValueError()
  except (ValueError,KeyError,TypeError,RecursionError,PlatformError):fail('ASSERTION_PREPARATION_INTEGRITY','Preparation differs from its exact native journal contract.')
  return value
 def inspect(self,session,scope_id,*,operation_id):
  exact=text(operation_id,'operation_id')
  if exact!=operation_id:fail('INPUT_INVALID','Use the exact preparation operation ID.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('ASSERTION_IDENTITY_CONTEXT','Inspect in an independent read-only snapshot.')
   return self._inspect_in_snapshot(session,scope_id,exact)

 def _inspect_in_snapshot(self,session,scope_id,operation_id):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('ASSERTION_IDENTITY_CONTEXT','Inspect preparation in an owning managed snapshot.')
  receipt=self._read(session,scope_id,operation_id)
  try:
   plan=AssertionCoalescence(self.store)._evidence_plan(session,scope_id,receipt['request']['assertion_id'])
   current=plan['plan_digest']==receipt['request']['preview_digest'] and not plan['blockers']
   if not current and not plan['blockers'] and receipt['schema']==SCHEMA:
    from .assertion_preparation_journal import semantic_digest,queue_only
    current=(semantic_digest(plan)==semantic_digest(receipt['plan']) and queue_only(self.store,receipt.get('queue_observation'),workspace=receipt['workspace_id'],principal=receipt['principal_id'],operation=receipt['operation_id']))
   reason=None if current else 'PREPARATION_INPUT_CHANGED'
  except PlatformError as error:
   if error.code in ('NOT_FOUND','SCOPE_FROZEN','INSUFFICIENT_SCOPE','SCOPE_ROLLED_BACK'):raise
   current=False;reason=error.code
  return dict(schema='seraph.assertion-coalescence-preparation-state/1',receipt=receipt,inputs_current=current,reason_code=reason,executable=False,evidence_adopted=False,read_only=True)
