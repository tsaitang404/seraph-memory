"""One immutable successor per withdrawn source decision, on the existing queue.

Generation is an explicit owner request, never a reset or silent model retry.
"""
from .core import digest,text,fail
from .queue import JobQueue
from .models import strict_json
from .privacy import credential_like
from .evidence_source_reviews import FLAGS,KIND,SCHEMA,snapshot
from .coalescence_extension_tasks import references
from .source_review_adjudication import SourceAdjudication
from .source_adjudication_withdrawal import native as withdrawal
from .split_preparation_checkpoint import receipt_ledger_intact
RECORD='seraph.source-review-reevaluation-record/1'
COMMAND='evidence.source_review_reevaluation_record'
MAX_ROUNDS=16

def operation(scope,parent):return 'source-review-reevaluation:'+digest([scope,parent])

def successor(store,session,scope,parent,base):
 api=SourceAdjudication(store);job=api.reviews._job(session,scope,parent)
 original=dict(job['payload']['binding']);original.pop('reevaluation',None)
 if original!=base:fail('SOURCE_REEVALUATION_UNPROVEN','Predecessor belongs to different native source inputs.')
 decision=api._native(session,scope,parent)
 if decision is None:return None
 principal=store._authorize(session,scope,'read',_fresh=True);owner=decision['principal_id'];key=operation(scope,parent)
 if not receipt_ledger_intact(store):fail('SOURCE_REEVALUATION_UNPROVEN','Immutable generation receipts are required.')
 row=store.db.execute('SELECT input_digest,result_json,length(CAST(result_json AS BLOB)) AS bytes FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],owner,key)).fetchone()
 if row is None:return None
 if row['bytes']>65536:fail('SOURCE_REEVALUATION_LIMIT','Complete generation receipt exceeds its byte budget.')
 try:
  value=strict_json(row['result_json']);request=value['request'];cancel=withdrawal(store,session,scope,decision)
  if cancel is None:raise ValueError()
  marker=dict(predecessor_job_id=parent,adjudication_digest=digest(decision),withdrawal_digest=digest(cancel),principal_id=owner,operation_id=key)
  expected=dict(schema=RECORD,scope_id=scope,principal_id=owner,operation_id=key,request=request,binding={**base,'reevaluation':marker},**FLAGS)
  if value!=expected or set(request)!={'source_review_job_id','expected_digest','reason','confirm_request'} or request['source_review_job_id']!=parent or request['confirm_request'] is not True or type(request['expected_digest']) is not str or len(request['expected_digest'])!=64 or text(request['reason'],'reason',1500)!=request['reason'] or credential_like(request['reason']) or row['input_digest']!=digest(dict(kind=COMMAND,scope_id=scope,payload=request)):raise ValueError()
 except (ValueError,TypeError,KeyError,RecursionError):fail('SOURCE_REEVALUATION_UNPROVEN','Generation differs from its exact withdrawn predecessor and native receipt.')
 return value

def validate_binding(store,session,scope,binding,base):
 plain=dict(binding);marker=plain.pop('reevaluation',None)
 if plain!=base:return False
 if marker is None:return True
 if type(marker) is not dict or set(marker)!={'predecessor_job_id','adjudication_digest','withdrawal_digest','principal_id','operation_id'}:return False
 record=successor(store,session,scope,marker['predecessor_job_id'],base)
 return record is not None and record['binding']==binding

def head(store,session,scope,base):
 row=store.db.execute('SELECT id FROM jobs WHERE scope_id=? AND dedupe_key=?',(scope,'source-agent-review:'+digest(base))).fetchone()
 if row is None:return None,0
 api=SourceAdjudication(store);seen=set();key=row[0]
 for count in range(1,MAX_ROUNDS+1):
  if key in seen:fail('SOURCE_REEVALUATION_UNPROVEN','Generation history contains a cycle.')
  seen.add(key);job=api.reviews._job(session,scope,key);record=successor(store,session,scope,key,base)
  if record is None:return job,count
  child=store.db.execute('SELECT id FROM jobs WHERE scope_id=? AND dedupe_key=?',(scope,'source-agent-review:'+digest(record['binding']))).fetchone()
  if child is None:fail('SOURCE_REEVALUATION_UNPROVEN','Committed generation has no exact native task.')
  next_job=api.reviews._job(session,scope,child[0])
  if next_job['payload']!=dict(schema=SCHEMA,binding=record['binding']) or next_job['input_versions']!=references(base['source'],scope):fail('SOURCE_REEVALUATION_UNPROVEN','Generation task differs from its native request.')
  key=child[0]
 fail('SOURCE_REEVALUATION_LIMIT','Review the bounded generation history before requesting further rounds.')

class SourceReviewReevaluation:
 def __init__(self,store):self.store=store
 def _preview(self,session,scope,parent):
  api=SourceAdjudication(self.store);decision=api._native(session,scope,parent)
  if decision is None:fail('NOT_FOUND','A recorded decision is required before reevaluation.')
  cancel=withdrawal(self.store,session,scope,decision)
  if cancel is None:fail('SOURCE_REEVALUATION_WITHDRAWAL_REQUIRED','Withdraw the exact unconsumed decision before requesting another round.')
  _,base=snapshot(self.store,session,scope,decision['basis']['extension_id']);latest,rounds=head(self.store,session,scope,base)
  latest_id=None if latest is None else latest['id'];owner=decision['principal_id'];exact=latest_id==parent
  plan=dict(schema='seraph.source-review-reevaluation-preview/1',scope_id=scope,source_review_job_id=parent,extension_id=decision['basis']['extension_id'],adjudication_digest=digest(decision),withdrawal_digest=digest(cancel),source_binding_digest=digest(base),decision_actor=session.principal_id,original_adoption_administrator=owner,actor_is_original_owner=session.principal_id==owner,current_job_id=latest_id,rounds=rounds,maximum_rounds=MAX_ROUNDS,executable=exact and session.principal_id==owner and rounds<MAX_ROUNDS,read_only=True,**FLAGS)
  return {**plan,'preview_digest':digest(plan)},base,decision,cancel
 def preview(self,session,scope_id,*,source_review_job_id):
  with self.store.transaction(read_only=True):return self._preview(session,scope_id,source_review_job_id)[0]
 def request(self,session,scope_id,*,source_review_job_id,expected_digest,reason,operation_id,confirm_request=False):
  if confirm_request is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly request a fresh source observation after cancellation.')
  reason=text(reason,'reason',1500)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in generation reasons.')
  if type(expected_digest) is not str or len(expected_digest)!=64 or any(c not in '0123456789abcdef' for c in expected_digest):fail('INPUT_INVALID','Use the exact generation preview digest.')
  payload=dict(source_review_job_id=source_review_job_id,expected_digest=expected_digest,reason=reason,confirm_request=True)
  with self.store.transaction():
   self.store._admin(session)
   for permission in ('read','write','accept','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   def action():
    plan,base,decision,cancel=self._preview(session,scope_id,source_review_job_id)
    if not plan['actor_is_original_owner']:fail('EXTENSION_ADOPTION_ACTOR_REQUIRED','Only the actual original adoption owner may request another round.')
    if plan['preview_digest']!=expected_digest:fail('REVISION_CONFLICT','Generation inputs changed; read a fresh preview.')
    if not plan['executable']:fail('SOURCE_REEVALUATION_HELD','Use the current cancelled head within the bounded generation budget.')
    key=operation(scope_id,source_review_job_id);marker=dict(predecessor_job_id=source_review_job_id,adjudication_digest=digest(decision),withdrawal_digest=digest(cancel),principal_id=session.principal_id,operation_id=key);binding={**base,'reevaluation':marker}
    def record():return dict(schema=RECORD,scope_id=scope_id,principal_id=session.principal_id,operation_id=key,request=payload,binding=binding,**FLAGS)
    self.store._command(session,scope_id,'accept',key,COMMAND,payload,record)
    job=JobQueue(self.store)._enqueue(scope_id,kind=KIND,dedupe_key='source-agent-review:'+digest(binding),payload=dict(schema=SCHEMA,binding=binding),input_versions=references(base['source'],scope_id),_session=session)
    if job['state']!='queued':fail('SOURCE_REEVALUATION_HELD','Fresh source generation did not retain current inputs.')
    self.store._event(scope_id,'coalescence_extension',plan['extension_id'],base['source']['source_revision'],'assertion.evidence_source_reevaluation_requested',job['id'])
    return dict(schema='seraph.source-review-reevaluation-receipt/1',scope_id=scope_id,source_review_job_id=source_review_job_id,extension_id=plan['extension_id'],job_id=job['id'],generation_digest=digest(binding),state=job['state'],created=True,current_recheck_required=True,**FLAGS)
   return self.store._command(session,scope_id,'accept',operation_id,'evidence.source_review_reevaluate',payload,action)

