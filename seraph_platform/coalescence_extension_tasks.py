"""Shared leased source-review observations; no creator impersonation or approval."""
import re
from .core import digest,encode,fail,text,PlatformError
from .models import ModelTransport
from .queue import JobQueue
from .coalescence_extension_assessment import ExtensionAssessment,RECIPE,validate

KIND='knowledge.coalescence-evidence-assess'
SCHEMA='seraph.extension-assessment-task/1'


def references(binding,scope):
 return [dict(type='assertion',id=binding['assertion_id'],revision=binding['assertion_revision']),dict(type='model_configuration',id=scope,revision=binding['model_revision'])]

def inputs_current(store,session,scope,payload,refs):
 store._authorize(session,scope,'read',_fresh=True)
 if type(payload) is not dict or set(payload)!={'schema','binding'} or payload['schema']!=SCHEMA or type(payload['binding']) is not dict:return False
 key=payload['binding'].get('extension_id')
 if type(key) is not str or not key or key!=key.strip() or len(key)>200:return False
 try:
  _,_,binding=ExtensionAssessment(store)._snapshot(session,scope,key)
  return binding==payload['binding'] and refs==references(binding,scope)
 except PlatformError as error:
  if error.code in ('NOT_FOUND','INSUFFICIENT_SCOPE','UNAUTHENTICATED','SCOPE_ROLLED_BACK','SCOPE_RECOVERY_REQUIRED'):raise
  return False


def checked_result(job,context,binding,scope):
 value=job['result'];flags=('provider_execution_proven','evidence_approved','evidence_appended','confidence_transferred','acceptance_transferred','independent_support_created')
 try:
  if type(value) is not dict or set(value)!={'schema','scope_id',*binding,'observation','model_called',*flags,'commit_time_recheck_required'} or value['schema']!='seraph.extension-assessment/1' or value['scope_id']!=scope or job['completion_digest']!=digest(value) or any(value[k]!=v for k,v in binding.items()):raise ValueError()
  if value['model_called'] is not True or value['commit_time_recheck_required'] is not True or any(value[k] is not False for k in flags):raise ValueError()
  raw=dict(schema='seraph.extension-assessment-response/1',extension_id=binding['extension_id'],source_id=binding['source_id'],source_revision=binding['source_revision'],**value['observation'])
  if validate(encode(raw),context)!=value['observation']:raise ValueError()
 except (ValueError,TypeError,KeyError,PlatformError):fail('EXTENSION_ASSESSMENT_HISTORY_INVALID','Saved observation differs from its exact source review contract.')
 return value


class ExtensionAssessmentTasks:
 def __init__(self,store,*,transport=None):self.store=store;self.queue=JobQueue(store);self.assessment=ExtensionAssessment(store,transport=transport)
 def enqueue(self,session,scope_id,*,extension_id):
  key=text(extension_id,'extension_id')
  if key!=extension_id:fail('INPUT_INVALID','Use the exact pending extension ID.')
  with self.store.transaction():
   self.store._authorize(session,scope_id,'write',_fresh=True);self.store._authorize(session,scope_id,'read',_fresh=True)
   _,_,binding=self.assessment._snapshot(session,scope_id,key)
   payload=dict(schema=SCHEMA,binding=binding)
   return self.queue._enqueue(scope_id,kind=KIND,dedupe_key='extension-assessment:'+digest(binding),payload=payload,input_versions=references(binding,scope_id),_session=session)
 def run_one(self,session,scope_id,*,job_id=None,lease_seconds=600):
  if self.store.db.in_transaction:fail('EXTENSION_ASSESSMENT_CONTEXT','Run source review outside a database transaction.')
  with self.store.transaction():
   for permission in ('read','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   if isinstance(self.assessment.transport,ModelTransport) and not self.assessment.transport.enabled:fail('MODEL_DISABLED','Keep source review queued until host model execution is enabled.')
   job=self.queue.claim(session,scope_id,kinds=[KIND],job_id=job_id,lease_seconds=lease_seconds)
  if job is None:return dict(state='idle',evidence_approved=False)
  try:result=self.assessment.assess(session,scope_id,extension_id=job['payload']['binding']['extension_id'],_expected_binding=job['payload']['binding'])
  except Exception as error:
   with self.store.transaction(read_only=True):current=inputs_current(self.store,session,scope_id,job['payload'],job['input_versions'])
   if not current:return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=dict(evidence_approved=False))
   code=error.code if isinstance(error,PlatformError) else 'EXTENSION_ASSESSMENT_ERROR'
   if not re.fullmatch('[A-Z0-9_]{1,80}',code):code='EXTENSION_ASSESSMENT_ERROR'
   if code in ('STALE_LEASE','FORBIDDEN','NOT_FOUND','INSUFFICIENT_SCOPE','UNAUTHENTICATED'):raise
   return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=code,retryable=code in ('EXTENSION_ASSESSMENT_ERROR','MODEL_TIMEOUT','MODEL_HTTP_ERROR','MODEL_UNAVAILABLE','MODEL_RATE_LIMIT'))
  with self.store.transaction():
   completed=self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=result)
   if completed['state']=='succeeded':self.store._event(scope_id,'coalescence_extension',job['payload']['binding']['extension_id'],job['payload']['binding']['source_revision'],'assertion.coalescence_extension_assessed',job['id'])
   return completed
 def get(self,session,scope_id,*,job_id):
  key=text(job_id,'job_id')
  if key!=job_id:fail('INPUT_INVALID','Use the exact source review task ID.')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read',_fresh=True)
   sizes=self.store.db.execute('SELECT length(CAST(payload_json AS BLOB)),length(CAST(input_versions_json AS BLOB)),coalesce(length(CAST(result_json AS BLOB)),0) FROM jobs WHERE scope_id=? AND id=?',(scope_id,key)).fetchone()
   if sizes is None:fail('NOT_FOUND','Source review task is unavailable.')
   if any(n>cap for n,cap in zip(sizes,(262144,32768,262144))):fail('EXTENSION_ASSESSMENT_HISTORY_INVALID','Complete task history exceeds its byte budget.')
   job=self.queue._read(scope_id,key)
   if job['kind']!=KIND:fail('NOT_FOUND','This is not a pending source review task.')
   current=inputs_current(self.store,session,scope_id,job['payload'],job['input_versions']);result=None
   if current and job['state']=='succeeded':
    context,_,binding=self.assessment._snapshot(session,scope_id,job['payload']['binding']['extension_id']);result=checked_result(job,context,binding,scope_id)
   return dict(job_id=key,state=job['state'],attempts=job['attempts'],error_code=job['error_code'],stored_result_present=job['result'] is not None,inputs_current=current,assessment=result,evidence_approved=False,read_only=True)
