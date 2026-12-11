"""Immutable explicit approval statements, separate from model observations/apply.

Reuse the native operation journal; approving does not add a source, knowledge
entity, contribution or adoption. Consumers name one exact issuer/operation.
"""
from dataclasses import dataclass
import re
from .core import digest,encode,fail,text,PlatformError
from .models import strict_json
from .privacy import credential_like
from .split_preparation_checkpoint import receipt_ledger_intact
from .coalescence_extension_preparation import ExtensionPreparation,_inputs
from .coalescence_evidence_extensions import source_state
from .source_blocks import assertion_blocked

KIND='assertion.coalescence_extension_approve'
SCHEMA='seraph.coalescence-extension-approval/1'
MAX_BYTES=262144


def _exact(value,name):
 exact=text(value,name)
 if exact!=value:fail('INPUT_INVALID','Use exact approval identities.')
 return exact


def _issuer_current(store,scope,principal):
 row=store.db.execute('SELECT admin,disabled FROM principals WHERE id=?',(principal,)).fetchone()
 if row is None or row['disabled']:return False
 if row['admin']:return True
 grants={r[0] for r in store.db.execute('SELECT permission FROM scope_grants WHERE scope_id=? AND principal_id=?',(scope,principal))}
 return {'read','write','accept'}<=grants


def _content_suppressed(store,scope,value):
 binding=value['preparation']['binding']
 try:
  state=source_state(store,scope,binding['source_id'],binding['source_revision'])
  return state['stopped'] or assertion_blocked(store,scope,binding['assertion_id'],binding['assertion_revision'])
 except (PlatformError,ValueError,TypeError,RecursionError):return True


@dataclass(frozen=True)
class _ApprovalGuard:
 preparation:object
 approval:dict
 seal:str
 def check(self,store,session,scope):
  if digest(self.approval)!=self.seal:fail('EXTENSION_APPROVAL_UNPROVEN','Approval guard document changed.')
  prepared=self.preparation.check(store,session,scope)
  if not _issuer_current(store,scope,self.approval['principal_id']):fail('EXTENSION_APPROVAL_INACTIVE','The original approver no longer has current approval authority.')
  return dict(approval=strict_json(encode(self.approval)),preparation=prepared)


class ExtensionDecisions:
 def __init__(self,store):self.store=store
 def _authority(self,session,scope,*,write=False):
  principal=self.store._authorize(session,scope,'read',_fresh=True)
  if write:
   for permission in ('write','accept'):self.store._authorize(session,scope,permission,_fresh=True)
  if not receipt_ledger_intact(self.store):fail('EXTENSION_APPROVAL_UNPROVEN','Immutable native operation receipts are required.')
  return principal
 def approve(self,session,scope_id,*,extension_id,job_id,preparation_digest,reason,operation_id,confirm_approve=False):
  if confirm_approve is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly approve this exact source-support preparation; evidence is not appended yet.')
  key,job=_inputs(extension_id,job_id);reason=text(reason,'reason',2000)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in approval reasons.')
  if type(preparation_digest) is not str or not re.fullmatch('[a-f0-9]{64}',preparation_digest):fail('INPUT_INVALID','Use the complete reviewed preparation digest.')
  payload=dict(extension_id=key,job_id=job,preparation_digest=preparation_digest,reason=reason,confirm_approve=True)
  with self.store.transaction():
   principal=self._authority(session,scope_id,write=True)
   def action():
    guard=ExtensionPreparation(self.store).capture(session,scope_id,extension_id=key,job_id=job,expected_digest=preparation_digest);prepared=guard.check(self.store,session,scope_id)
    value=dict(schema=SCHEMA,scope_id=scope_id,workspace_id=principal['workspace_id'],principal_id=session.principal_id,operation_id=operation_id,request=payload,preparation=prepared,created_at=float(self.store.clock()),approval_recorded=True,approval_recheck_required=True,evidence_appended=False,knowledge_accepted=False,confidence_transferred=False,acceptance_transferred=False,independent_support_created=False)
    if len(encode(value).encode())>MAX_BYTES:fail('EXTENSION_APPROVAL_LIMIT','Complete approval statement exceeds its byte budget.')
    guard.check(self.store,session,scope_id)
    self.store._event(scope_id,'coalescence_extension',key,1,'assertion.coalescence_extension_approved',operation_id)
    return value
   value=self.store._command(session,scope_id,'accept',operation_id,KIND,payload,action)
   self._native(session,scope_id,session.principal_id,operation_id)
   if _content_suppressed(self.store,scope_id,value):fail('SOURCE_USE_BLOCKED','Use redacted approval history after source use stops; do not replay its original rationale.')
   return value
 def _native(self,session,scope,issuer,operation):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('EXTENSION_APPROVAL_CONTEXT','Read approval in an owning managed snapshot.')
  principal=self._authority(session,scope);args=(principal['workspace_id'],issuer,operation)
  size=self.store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
  if size is None:fail('NOT_FOUND','Approval statement is unavailable.')
  if size[0]>MAX_BYTES:fail('EXTENSION_APPROVAL_LIMIT','Complete approval statement exceeds its byte budget.')
  row=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
  try:
   value=strict_json(row['result_json']);request=value['request'];prepared=value['preparation'];unsealed=dict(prepared);sealed=unsealed.pop('preparation_digest')
   fields={'schema','scope_id','workspace_id','principal_id','operation_id','request','preparation','created_at','approval_recorded','approval_recheck_required','evidence_appended','knowledge_accepted','confidence_transferred','acceptance_transferred','independent_support_created'}
   if set(value)!=fields or value['schema']!=SCHEMA or value['scope_id']!=scope or (value['workspace_id'],value['principal_id'],value['operation_id'])!=args:raise ValueError()
   if set(request)!={'extension_id','job_id','preparation_digest','reason','confirm_approve'} or request['confirm_approve'] is not True or row['input_digest']!=digest(dict(kind=KIND,scope_id=scope,payload=request)):raise ValueError()
   if sealed!=digest(unsealed) or sealed!=request['preparation_digest'] or prepared['schema']!='seraph.coalescence-extension-preparation/1' or prepared['scope_id']!=scope or prepared['extension_id']!=request['extension_id'] or prepared['assessment_job_id']!=request['job_id']:raise ValueError()
   if value['approval_recorded'] is not True or value['approval_recheck_required'] is not True or any(value[k] is not False for k in ('evidence_appended','knowledge_accepted','confidence_transferred','acceptance_transferred','independent_support_created')):raise ValueError()
  except (ValueError,TypeError,KeyError,RecursionError,UnicodeError):fail('EXTENSION_APPROVAL_UNPROVEN','Approval differs from its complete immutable native statement.')
  return value
 def get(self,session,scope_id,*,principal_id,operation_id):
  issuer=_exact(principal_id,'principal_id');operation=_exact(operation_id,'operation_id')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('EXTENSION_APPROVAL_CONTEXT','Use an independent read-only approval inspection.')
   value=self._native(session,scope_id,issuer,operation);current=False;code=None;request=value['request']
   try:
    prepared=ExtensionPreparation(self.store).preview(session,scope_id,extension_id=request['extension_id'],job_id=request['job_id']);current=prepared==value['preparation']
    if not current:code='REVISION_CONFLICT'
   except PlatformError as error:
    if error.code in ('NOT_FOUND','INSUFFICIENT_SCOPE','UNAUTHENTICATED','SCOPE_ROLLED_BACK','SCOPE_RECOVERY_REQUIRED'):raise
    code=error.code
   issuer_active=_issuer_current(self.store,scope_id,issuer)
   suppressed=_content_suppressed(self.store,scope_id,value)
   if suppressed:value={**value,'request':{**value['request'],'reason':'[来源暂不可用]'}}
   return dict(approval=value,approval_content_suppressed=bool(suppressed),original_receipt_returned=not suppressed,inputs_current=current,issuer_authority_current=issuer_active,eligible_for_apply=current and issuer_active and not suppressed,evidence_apply_implemented=True,evidence_apply_public=True,apply_requires_original_adoption_administrator=True,current_blocker=code if code else (None if issuer_active else 'EXTENSION_APPROVAL_INACTIVE'),evidence_appended=False,read_only=True)
 def capture(self,session,scope_id,*,principal_id,operation_id):
  issuer=_exact(principal_id,'principal_id');operation=_exact(operation_id,'operation_id')
  # Preparation.capture enforces genuine writer and actual executor permissions.
  self._authority(session,scope_id,write=True);value=self._native(session,scope_id,issuer,operation)
  if not _issuer_current(self.store,scope_id,issuer):fail('EXTENSION_APPROVAL_INACTIVE','The original approver no longer has current approval authority.')
  request=value['request'];guard=ExtensionPreparation(self.store).capture(session,scope_id,extension_id=request['extension_id'],job_id=request['job_id'],expected_digest=request['preparation_digest'])
  wrapped=_ApprovalGuard(guard,value,digest(value));wrapped.check(self.store,session,scope_id)
  return wrapped
