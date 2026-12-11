"""Leased native edits commit together with their completion and operation receipt."""
import re
from .core import fail,digest,encode,text,PlatformError
from .queue import JobQueue
from .models import strict_json
from .adjustment_execution import AdjustmentExecution
from .adjustment_assessment_tasks import KIND as ASSESS_KIND
from .knowledge_locks import KnowledgeLocks
from .automation import AutomationPolicy
from .promotion import Promotion
from .retrieval_time import TemporalEligibility

KIND='knowledge.adjust-execute'
SCHEMA='seraph.adjustment-execution-task/4'
LOCK_FIELDS=('target_kind','target_id','revision','source_id','locked')


def recipe_digest():return digest(dict(schema=SCHEMA,recipe='native-atomic-description-label-alias-execution-v4'))


def bound_job(job):
 return (job['max_attempts']==3 and job['dedupe_key']=='adjust-execute:'+digest(job['payload']) and job['input_digest']==digest(dict(kind=KIND,payload=job['payload'],input_versions=job['input_versions'],max_attempts=3,run_after=None)))


def prerequisites(guards):
 return dict(verification_policy=guards['verification_policy'],promotion_policy=guards['promotion_policy'],locks=[{k:l[k] for k in LOCK_FIELDS} for l in guards['locks']],temporal=[dict(assertion_id=t['id'],assertion_revision=t['revision'],window={k:t['fields'][k] for k in ('valid_from','valid_until') if k in t['fields']}) for t in guards['context']['targets'] if t['kind']=='assertion'])


def inputs_current(store,scope,payload,refs):
 try:
  if not isinstance(payload,dict) or set(payload)!={'schema','recipe_digest','assessment_job_id','assessment_digest','expected_digest','prerequisites'} or payload['schema']!=SCHEMA or payload['recipe_digest']!=recipe_digest():return False
  if not isinstance(payload['assessment_job_id'],str) or not payload['assessment_job_id'].strip() or len(payload['assessment_job_id'])>200:return False
  if any(not isinstance(payload[k],str) or not re.fullmatch('[0-9a-f]{64}',payload[k]) for k in ('assessment_digest','expected_digest')):return False
  row=store.db.execute("SELECT * FROM jobs WHERE scope_id=? AND id=? AND kind=? AND state='succeeded' AND length(CAST(payload_json AS BLOB))<=262144 AND length(CAST(input_versions_json AS BLOB))<=32768 AND length(CAST(result_json AS BLOB))<=262144",(scope,payload['assessment_job_id'],ASSESS_KIND)).fetchone()
  if not row or row['completion_digest']!=payload['assessment_digest']:return False
  parent=JobQueue(store)._decode(row)
  if parent['input_versions']!=refs or digest(parent['result'])!=payload['assessment_digest']:return False
  if parent['dedupe_key']!='adjust-assess:'+digest(parent['payload']) or parent['max_attempts']!=3 or parent['input_digest']!=digest(dict(kind=ASSESS_KIND,payload=parent['payload'],input_versions=refs,max_attempts=3,run_after=None)):return False
  if not JobQueue(store)._input_current(scope,ASSESS_KIND,parent['payload'],refs):return False
  expected=payload['prerequisites']
  if not isinstance(expected,dict) or set(expected)!={'verification_policy','promotion_policy','locks','temporal'}:return False
  if encode(expected['verification_policy'])!=encode(AutomationPolicy(store)._read(scope)) or encode(expected['promotion_policy'])!=encode(Promotion(store)._policy(scope)):return False
  if not isinstance(expected['locks'],list) or len(expected['locks'])>20 or not isinstance(expected['temporal'],list) or len(expected['temporal'])>20:return False
  seen=set();locks=KnowledgeLocks(store)
  for lock in expected['locks']:
   if not isinstance(lock,dict) or set(lock)!=set(LOCK_FIELDS) or lock['target_kind'] not in ('entity','assertion') or not isinstance(lock['target_id'],str):return False
   identity=(lock['target_kind'],lock['target_id'])
   if identity in seen:return False
   seen.add(identity)
   if encode({k:v for k,v in locks._read(scope,*identity).items() if k in LOCK_FIELDS})!=encode(lock):return False
  seen=set();clock=TemporalEligibility(store.clock())
  for item in expected['temporal']:
   if not isinstance(item,dict) or set(item)!={'assertion_id','assertion_revision','window'} or type(item['assertion_revision']) is not int or item['assertion_revision']<1 or not isinstance(item['assertion_id'],str) or not isinstance(item['window'],dict) or set(item['window'])-{'valid_from','valid_until'}:return False
   if item['assertion_id'] in seen or not any(r==dict(type='assertion',id=item['assertion_id'],revision=item['assertion_revision']) for r in refs):return False
   seen.add(item['assertion_id'])
   body=store.db.execute('SELECT body_json FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=? AND length(CAST(body_json AS BLOB))<=262144',(scope,item['assertion_id'],item['assertion_revision'])).fetchone()
   if not body:return False
   actual=strict_json(body[0]);window={k:actual[k] for k in ('valid_from','valid_until') if k in actual}
   if encode(window)!=encode(item['window']) or not clock.observe(window):return False
  if seen!={r['id'] for r in refs if r['type']=='assertion'}:return False
  return True
 except (ValueError,TypeError,KeyError,RecursionError,UnicodeError,PlatformError):return False


class AdjustmentExecutionTasks:
 def __init__(self,store):self.store=store;self.queue=JobQueue(store);self.execution=AdjustmentExecution(store)

 def enqueue(self,session,scope_id,*,assessment_job_id):
  assessment_job_id=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
   _,stamp,_,guards=self.execution._snapshot(session,scope_id,assessment_job_id)
   parent=self.queue.get(session,scope_id,assessment_job_id)
   payload=dict(schema=SCHEMA,recipe_digest=recipe_digest(),assessment_job_id=parent['id'],assessment_digest=parent['completion_digest'],expected_digest=stamp,prerequisites=prerequisites(guards))
   return self.queue._enqueue(scope_id,kind=KIND,dedupe_key='adjust-execute:'+digest(payload),payload=payload,input_versions=parent['input_versions'])

 def get(self,session,scope_id,job_id):
  with self.store.transaction(read_only=True):
   value=self.queue.get(session,scope_id,job_id)
   if value['kind']!=KIND:fail('NOT_FOUND','Adjustment execution task is unavailable.')
   if value['state']=='succeeded':
    if not bound_job(value):fail('IMPORT_INTEGRITY','Execution task differs from its supported native input or retry budget.')
    from .split_preparation_checkpoint import receipt_ledger_intact
    from .tool_outputs import validate
    payload=value['payload'];operation='adjustment-execution-job:'+value['id']
    marker=dict(schema='seraph.adjustment-execution-completion/1',job_id=value['id'],payload_digest=digest(payload))
    if not receipt_ledger_intact(self.store) or value['completion_digest']!=digest(marker):fail('IMPORT_INTEGRITY','Execution completion is not backed by its native transaction marker.')
    receipt=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?',(scope_id,value['lease_owner'],operation)).fetchone()
    arguments=dict(scope_id=scope_id,assessment_job_id=payload['assessment_job_id'],expected_digest=payload['expected_digest'])
    fingerprint=digest(dict(kind='adjustment.execute',scope_id=scope_id,payload={k:arguments[k] for k in ('assessment_job_id','expected_digest')}))
    if not receipt or receipt['input_digest']!=fingerprint or receipt['result_json']!=encode(value['result']):fail('IMPORT_INTEGRITY','Execution success requires its matching native edit or disposition receipt.')
    validate('adjustment_execution_apply',value['result'],arguments=arguments)
   return value

 def run_one(self,session,scope_id,*,lease_seconds=600):
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Claim execution work outside an open database transaction.')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
   job=self.queue.claim(session,scope_id,kinds=[KIND],lease_seconds=lease_seconds)
  if job is None:return dict(state='idle')
  marker=dict(schema='seraph.adjustment-execution-completion/1',job_id=job['id'],payload_digest=digest(job['payload']))
  def effect():
   arguments=dict(scope_id=scope_id,assessment_job_id=job['payload']['assessment_job_id'],expected_digest=job['payload']['expected_digest'],operation_id='adjustment-execution-job:'+job['id'])
   value=self.execution.apply(session,**arguments)
   from .tool_outputs import validate,validate_write_receipt
   validate('adjustment_execution_apply',value,arguments=arguments)
   validate_write_receipt(self.store,session,arguments['operation_id'],value)
   return value
  # Local effects only. Their rollback must finish before retry bookkeeping.
  try:
   if not bound_job(job):fail('ADJUSTMENT_TASK_INVALID','Execution requires the exact native task identity and three-attempt budget.')
   self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=marker,effect=effect)
   return self.get(session,scope_id,job['id'])
  except Exception as error:
   code=error.code if isinstance(error,PlatformError) else 'ADJUSTMENT_EXECUTION_ERROR'
   if not re.fullmatch('[A-Z0-9_]{1,80}',code):code='ADJUSTMENT_EXECUTION_ERROR'
   if code in ('STALE_LEASE','ACCESS_DENIED','INSUFFICIENT_SCOPE'):raise
   with self.store.transaction(read_only=True):
    self.store._authorize(session,scope_id,'read')
    saved=self.get(session,scope_id,job['id'])
    # An ambiguous post-commit interruption must be observed, never re-executed.
    if saved['state']=='succeeded':return saved
    current=self.queue._input_current(scope_id,KIND,job['payload'],job['input_versions'])
   if not current:return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=marker)
   return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=code,retryable=code=='ADJUSTMENT_EXECUTION_ERROR')
