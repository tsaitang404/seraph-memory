"""Bounded leased assessment jobs; results are observations, never knowledge writes."""
import re
from .core import digest,encode,fail,PlatformError
from .models import strict_json
from .queue import JobQueue
from .adjustment_assessment import AdjustmentAssessment,INSTRUCTIONS
from .adjustment_tasks import KIND as PLAN_KIND

KIND='knowledge.adjust-assess'
SCHEMA='seraph.adjustment-assessment-task/2'


def recipe_digest():
 return digest(dict(schema=SCHEMA,recipe='native-adjustment-assessment-v2',instructions=INSTRUCTIONS))


def inputs_current(store,scope,payload,input_versions):
 """Validate parent generation and its full native dependencies at claim/commit."""
 try:
  if not isinstance(payload,dict) or set(payload)!={'schema','recipe_digest','binding'} or payload['schema']!=SCHEMA or payload['recipe_digest']!=recipe_digest():return False
  binding=payload['binding']
  if not isinstance(binding,dict) or set(binding)!={'job_id','plan_digest','context_digest','policy','request_digest'}:return False
  if not isinstance(binding['job_id'],str) or not binding['job_id'].strip() or len(binding['job_id'])>200:return False
  if any(not isinstance(binding[k],str) or not re.fullmatch('[0-9a-f]{64}',binding[k]) for k in ('plan_digest','context_digest','request_digest')):return False
  # Do not decode an unbounded historical parent while inspecting queued work.
  row=store.db.execute("SELECT * FROM jobs WHERE scope_id=? AND id=? AND kind=? AND length(CAST(payload_json AS BLOB))<=262144 AND length(CAST(input_versions_json AS BLOB))<=32768 AND length(CAST(result_json AS BLOB))<=262144",(scope,binding['job_id'],PLAN_KIND)).fetchone()
  if not row or row['state']!='succeeded' or row['completion_digest']!=binding['plan_digest']:return False
  parent=dict(row);parent['payload']=strict_json(row['payload_json']);parent['input_versions']=strict_json(row['input_versions_json']);plan=strict_json(row['result_json'])
  from .adjustment_views import AdjustmentViews
  if not AdjustmentViews(store)._bound(parent) or digest(plan)!=binding['plan_digest']:return False
  if parent['payload']['snapshot_digest']!=binding['context_digest'] or encode(parent['payload']['policy'])!=encode(binding['policy']) or parent['input_versions']!=input_versions:return False
  return JobQueue(store)._input_current(scope,PLAN_KIND,parent['payload'],parent['input_versions'])
 except (ValueError,TypeError,KeyError,RecursionError,UnicodeError,PlatformError):return False


class AdjustmentAssessmentTasks:
 def __init__(self,store,*,transport=None):
  self.store=store;self.queue=JobQueue(store);self.assessment=AdjustmentAssessment(store,transport=transport)

 def enqueue(self,session,scope_id,*,plan_job_id):
  with self.store.transaction():
   self.store._authorize(session,scope_id,'write')
   _,_,binding=self.assessment._snapshot(session,scope_id,plan_job_id)
   parent=self.queue.get(session,scope_id,plan_job_id)
   payload=dict(schema=SCHEMA,recipe_digest=recipe_digest(),binding=binding)
   return self.queue._enqueue(scope_id,kind=KIND,dedupe_key='adjust-assess:'+digest(payload),payload=payload,input_versions=parent['input_versions'])

 def get(self,session,scope_id,job_id):
  job=self.queue.get(session,scope_id,job_id)
  if job['kind']!=KIND:fail('NOT_FOUND','Adjustment assessment task is unavailable.')
  return job

 def run_one(self,session,scope_id,*,lease_seconds=600):
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Run assessment work outside an open database transaction.')
  with self.store.transaction():
   self.store._authorize(session,scope_id,'read')
   job=self.queue.claim(session,scope_id,kinds=[KIND],lease_seconds=lease_seconds)
  if job is None:return dict(state='idle')
  try:
   result=self.assessment.assess(session,scope_id,job['payload']['binding']['job_id'],_expected_binding=job['payload']['binding'])
  except Exception as error:
   with self.store.transaction(read_only=True):
    self.store._authorize(session,scope_id,'read')
    current=self.queue._input_current(scope_id,KIND,job['payload'],job['input_versions'])
   if not current:return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=dict(knowledge_changed=False,automatic_write_authorized=False))
   code=error.code if isinstance(error,PlatformError) else 'ADJUSTMENT_ASSESSMENT_ERROR'
   if not re.fullmatch('[A-Z0-9_]{1,80}',code):code='ADJUSTMENT_ASSESSMENT_ERROR'
   if code in ('STALE_LEASE','ACCESS_DENIED','INSUFFICIENT_SCOPE'):raise
   return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=code,retryable=code in ('ADJUSTMENT_ASSESSMENT_ERROR','MODEL_TIMEOUT','MODEL_HTTP_ERROR','MODEL_UNAVAILABLE','MODEL_RATE_LIMIT'))
  def effect():
   self.store._authorize(session,scope_id,'read');self.store._authorize(session,scope_id,'work')
   self.store._event(scope_id,'job',job['id'],job['fencing_token'],'knowledge.adjustment_assessed','adjustment-assessment-complete:'+job['id']+':'+str(job['fencing_token']))
   return result
  return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=result,effect=effect)
