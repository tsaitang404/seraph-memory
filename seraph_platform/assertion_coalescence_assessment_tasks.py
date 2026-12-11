"""Leased semantic observations; saved model output never grants adoption."""
import re
from .core import digest,encode,fail,text,PlatformError
from .models import ModelTransport
from .queue import JobQueue
from .assertion_coalescence_assessment import CoalescenceAssessment,RECIPE,validate
from .assertion_coalescence_preparation import AssertionCoalescencePreparation,SCHEMA as PREPARATION
from .assertion_coalescence_tasks import versions

KIND='knowledge.coalescence-assess'
SCHEMA='seraph.coalescence-assessment-task/1'


def references(receipt,binding,scope):
 refs=versions(receipt)+[dict(type='model_configuration',id=scope,revision=binding['model_revision'])]
 if len(refs)>100:fail('COALESCENCE_ASSESSMENT_INPUT_LIMIT','Complete semantic task inputs exceed the native 100-reference budget.')
 return refs


def inputs_current(store,session,scope,payload,refs):
 # An authority failure must not be converted into task retirement.
 store._admin(session)
 for permission in ('read','work'):store._authorize(session,scope,permission,_fresh=True)
 if type(payload) is not dict or set(payload)!={'schema','recipe_digest','principal_id','binding'} or payload['schema']!=SCHEMA or payload['recipe_digest']!=RECIPE or payload['principal_id']!=session.principal_id:return False
 binding=payload['binding']
 if type(binding) is not dict or set(binding)!={'preparation_operation_id','preparation_digest','recipe_digest','model_revision','request_digest'}:return False
 operation=binding['preparation_operation_id']
 if type(operation) is not str or not operation or operation!=operation.strip() or len(operation)>200:return False
 if any(type(binding[k]) is not str or not re.fullmatch('[a-f0-9]{64}',binding[k]) for k in ('preparation_digest','recipe_digest','request_digest')) or type(binding['model_revision']) is not int or binding['model_revision']<1:return False
 try:
  _,_,fresh=CoalescenceAssessment(store)._snapshot(session,scope,operation)
  receipt=AssertionCoalescencePreparation(store)._read(session,scope,operation)
  return receipt['schema']==PREPARATION and binding==fresh and refs==references(receipt,binding,scope)
 except PlatformError:return False


def _validate_saved(job,binding,context,scope_id):
 value=job['result']
 keys={'schema','scope_id','preparation_operation_id','preparation_digest','recipe_digest','model_revision','request_digest','assessments','all_equivalent','model_called','coalescence_authorized','evidence_adopted','confidence_transferred','acceptance_transferred','independent_support_proven','commit_time_recheck_required'}
 try:
  if type(value) is not dict or set(value)!=keys or job['completion_digest']!=digest(value) or value['schema']!='seraph.coalescence-assessment/1' or value['scope_id']!=scope_id or any(value[k]!=v for k,v in binding.items()):raise ValueError()
  if value['model_called'] is not True or value['commit_time_recheck_required'] is not True or any(value[k] is not False for k in ('coalescence_authorized','evidence_adopted','confidence_transferred','acceptance_transferred','independent_support_proven')):raise ValueError()
  raw=[]
  for item in value['assessments']:
   if type(item) is not dict or set(item)!={'assertion_id','verdict','evidence_ids','reason','coalescence_authorized'} or item['coalescence_authorized'] is not False:raise ValueError()
   raw.append({k:v for k,v in item.items() if k!='coalescence_authorized'})
  checked=validate(encode(dict(schema='seraph.coalescence-assessment-response/1',assessments=raw)),context)
  if checked!=value['assessments'] or type(value['all_equivalent']) is not bool or value['all_equivalent']!=all(i['verdict']=='equivalent' for i in checked):raise ValueError()
 except (ValueError,TypeError,KeyError,PlatformError):fail('COALESCENCE_ASSESSMENT_HISTORY_INVALID','Saved observation differs from its exact task contract.')
 return value


class CoalescenceAssessmentTasks:
 def __init__(self,store,*,transport=None):self.store=store;self.queue=JobQueue(store);self.assessment=CoalescenceAssessment(store,transport=transport)
 def enqueue(self,session,scope_id,*,preparation_operation_id,confirm_enqueue=False):
  if confirm_enqueue is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Confirm queueing a separate model observation; no evidence is adopted.')
  operation=text(preparation_operation_id,'preparation_operation_id')
  if operation!=preparation_operation_id:fail('INPUT_INVALID','Use the exact preparation operation ID.')
  with self.store.transaction():
   preparations=AssertionCoalescencePreparation(self.store);preparations._authority(session,scope_id,True);self.store._authorize(session,scope_id,'work',_fresh=True)
   _,_,binding=self.assessment._snapshot(session,scope_id,operation);receipt=preparations._read(session,scope_id,operation)
   if receipt['schema']!=PREPARATION:fail('ASSERTION_PREPARATION_UPGRADE_REQUIRED','Prepare native queue observations before scheduling semantic comparison.')
   payload=dict(schema=SCHEMA,recipe_digest=RECIPE,principal_id=session.principal_id,binding=binding)
   return self.queue._enqueue(scope_id,kind=KIND,dedupe_key='coalescence-assessment:'+digest([session.principal_id,operation,RECIPE,binding['model_revision']]),payload=payload,input_versions=references(receipt,binding,scope_id),_session=session)
 def run_one(self,session,scope_id,*,job_id=None,lease_seconds=600):
  if self.store.db.in_transaction:fail('COALESCENCE_ASSESSMENT_CONTEXT','Run semantic work outside an open database transaction.')
  with self.store.transaction():
   self.store._admin(session)
   for permission in ('read','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   if isinstance(self.assessment.transport,ModelTransport) and not self.assessment.transport.enabled:fail('MODEL_DISABLED','Semantic model execution is disabled; keep tasks queued.')
   job=self.queue.claim(session,scope_id,kinds=[KIND],job_id=job_id,lease_seconds=lease_seconds)
  if job is None:return dict(state='idle',evidence_adopted=False)
  try:
   result=self.assessment.assess(session,scope_id,preparation_operation_id=job['payload']['binding']['preparation_operation_id'],_expected_binding=job['payload']['binding'])
  except Exception as error:
   with self.store.transaction(read_only=True):current=inputs_current(self.store,session,scope_id,job['payload'],job['input_versions'])
   if not current:return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=dict(evidence_adopted=False,coalescence_authorized=False))
   code=error.code if isinstance(error,PlatformError) else 'COALESCENCE_ASSESSMENT_ERROR'
   if not re.fullmatch('[A-Z0-9_]{1,80}',code):code='COALESCENCE_ASSESSMENT_ERROR'
   if code in ('STALE_LEASE','FORBIDDEN','NOT_FOUND','INSUFFICIENT_SCOPE'):raise
   return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=code,retryable=code in ('COALESCENCE_ASSESSMENT_ERROR','MODEL_TIMEOUT','MODEL_HTTP_ERROR','MODEL_UNAVAILABLE','MODEL_RATE_LIMIT'))
  return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=result)
 def get(self,session,scope_id,*,job_id):
  exact=text(job_id,'job_id')
  if exact!=job_id:fail('INPUT_INVALID','Use the exact semantic task ID.')
  with self.store.transaction(read_only=True):
   self.store._admin(session);self.store._authorize(session,scope_id,'read',_fresh=True)
   sizes=self.store.db.execute('SELECT length(CAST(payload_json AS BLOB)),length(CAST(input_versions_json AS BLOB)),coalesce(length(CAST(result_json AS BLOB)),0) FROM jobs WHERE scope_id=? AND id=?',(scope_id,exact)).fetchone()
   if sizes is None:fail('NOT_FOUND','Semantic task is unavailable.')
   if any(n>limit for n,limit in zip(sizes,(262144,32768,262144))):fail('COALESCENCE_ASSESSMENT_HISTORY_INVALID','Saved task exceeds its complete history byte budget.')
   job=self.queue.get(session,scope_id,exact)
   if job['kind']!=KIND or type(job['payload']) is not dict or job['payload'].get('principal_id')!=session.principal_id:fail('NOT_FOUND','Semantic task is unavailable for this actor.')
   # Metadata-only history stays readable without work authority. Saved model
   # text is disclosed only after a current complete native snapshot succeeds.
   current=None
   try:current=inputs_current(self.store,session,scope_id,job['payload'],job['input_versions'])
   except PlatformError as error:
    if error.code not in ('INSUFFICIENT_SCOPE','NOT_FOUND','FORBIDDEN'):raise
   result=None;status='not_completed' if job['state']!='succeeded' else 'unchecked' if current is None else 'stale_or_held'
   if current and job['state']=='succeeded':
    binding=job['payload']['binding']
    try:
     context,_,_=self.assessment._snapshot(session,scope_id,binding['preparation_operation_id']);value=_validate_saved(job,binding,context,scope_id)
    except PlatformError:fail('COALESCENCE_ASSESSMENT_HISTORY_INVALID','Saved observation differs from its exact task contract.')
    result=value;status='current_observation'
   return dict(schema='seraph.coalescence-assessment-history/1',job_id=job['id'],state=job['state'],attempts=job['attempts'],error_code=job['error_code'],stored_result_present=job['result'] is not None,current_inputs_checked=current is not None,inputs_current=current,assessment_status=status,assessment=result,evidence_adopted=False,coalescence_authorized=False,read_only=True)
