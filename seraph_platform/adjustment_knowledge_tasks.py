"""Durable candidate creation, not approval or independent verification completion."""
import re
from .core import fail,digest,encode,text,PlatformError
from .queue import JobQueue
from .adjustment_entity_execution import protected
from .adjustment_knowledge_execution import AdjustmentKnowledgeExecution
from .adjustment_knowledge_preparation import bounded_rows
from .adjustment_assessment_tasks import KIND as ASSESS_KIND,inputs_current as assessment_current

KIND='knowledge.adjust-revision'
SCHEMA='seraph.adjustment-knowledge-task/1'
MIXED_SCHEMA='seraph.adjustment-knowledge-task/2'
SUPPORTED_RECIPES={SCHEMA:digest(dict(schema=SCHEMA,recipe='native-unverified-knowledge-candidates-v1')),MIXED_SCHEMA:digest(dict(schema=MIXED_SCHEMA,recipe='native-atomic-entity-and-knowledge-v1'))}



def recipe_digest():return SUPPORTED_RECIPES[SCHEMA]

def mixed_recipe_digest():return SUPPORTED_RECIPES[MIXED_SCHEMA]


def bound(job):
 return job['max_attempts']==3 and job['dedupe_key']=='adjust-knowledge:'+digest(job['payload']) and job['input_digest']==digest(dict(kind=KIND,payload=job['payload'],input_versions=job['input_versions'],max_attempts=3,run_after=None))


def protection_digest(store,scope,key):
 return digest(dict(protected=protected(store,scope,None,key),entity_heads=bounded_rows(store,scope,'entities'),assertion_keys=bounded_rows(store,scope,'assertion_keys'),interpretations=bounded_rows(store,scope,'assertion_interpretations')))


def inputs_current(store,scope,payload,refs):
 try:
  if not isinstance(payload,dict) or set(payload)!={'schema','recipe_digest','assessment_job_id','assessment_digest','expected_digest','protection_digest'} or payload['schema'] not in SUPPORTED_RECIPES or payload['recipe_digest']!=SUPPORTED_RECIPES[payload['schema']]:return False
  if any(not isinstance(payload[k],str) or not re.fullmatch('[a-f0-9]{64}',payload[k]) for k in ('assessment_digest','expected_digest','protection_digest')):return False
  key=text(payload['assessment_job_id'],'assessment_job_id')
  row=store.db.execute("SELECT * FROM jobs WHERE scope_id=? AND id=? AND kind=? AND state='succeeded' AND length(CAST(payload_json AS BLOB))<=262144 AND length(CAST(input_versions_json AS BLOB))<=32768 AND length(CAST(result_json AS BLOB))<=262144",(scope,key,ASSESS_KIND)).fetchone()
  if not row:return False
  parent=JobQueue(store)._decode(row)
  if parent['completion_digest']!=payload['assessment_digest'] or digest(parent['result'])!=payload['assessment_digest'] or parent['input_versions']!=refs:return False
  if parent['max_attempts']!=3 or parent['dedupe_key']!='adjust-assess:'+digest(parent['payload']) or parent['input_digest']!=digest(dict(kind=ASSESS_KIND,payload=parent['payload'],input_versions=refs,max_attempts=3,run_after=None)):return False
  if not assessment_current(store,scope,parent['payload'],refs):return False
  return protection_digest(store,scope,key)==payload['protection_digest']
 except (PlatformError,ValueError,TypeError,KeyError,RecursionError):return False


class AdjustmentKnowledgeTasks:
 def __init__(self,store):
  from .adjustment_mixed import AdjustmentMixed
  self.store=store;self.queue=JobQueue(store);self.execution=AdjustmentKnowledgeExecution(store);self.mixed=AdjustmentMixed(store)
 def enqueue(self,session,scope_id,*,assessment_job_id):
  key=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
   binding=self.execution._prepare(session,scope_id,key);parent=self.queue.get(session,scope_id,key)
   schema=MIXED_SCHEMA if {i['target']['kind'] for i in binding['items'] if i['state']!='no_change'}=={'entity','assertion'} else SCHEMA
   if schema==MIXED_SCHEMA:binding,_=self.mixed._prepare(session,scope_id,key)
   payload=dict(schema=schema,recipe_digest=SUPPORTED_RECIPES[schema],assessment_job_id=key,assessment_digest=parent['completion_digest'],expected_digest=digest(binding),protection_digest=protection_digest(self.store,scope_id,key))
   return self.queue._enqueue(scope_id,kind=KIND,dedupe_key='adjust-knowledge:'+digest(payload),payload=payload,input_versions=parent['input_versions'])
 def get(self,session,scope_id,job_id):
  key=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   row=self.store.db.execute('SELECT kind,length(CAST(payload_json AS BLOB)) p,length(CAST(input_versions_json AS BLOB)) v,length(CAST(result_json AS BLOB)) r FROM jobs WHERE scope_id=? AND id=?',(scope_id,key)).fetchone()
   if not row or row['kind']!=KIND:fail('NOT_FOUND','Knowledge-candidate task is unavailable in this scope.')
   if row['p']>262144 or row['v']>32768 or row['r'] is not None and row['r']>262144:fail('ADJUSTMENT_INPUT_LIMIT','Knowledge-candidate task exceeds its bounded history format.')
   value=self.queue.get(session,scope_id,key)
   if value['state']=='succeeded':
    from .split_preparation_checkpoint import receipt_ledger_intact
    from .tool_outputs import validate
    p=value['payload'];marker=dict(schema='seraph.adjustment-knowledge-completion/1',job_id=key,payload_digest=digest(p))
    if not bound(value) or p.get('schema') not in SUPPORTED_RECIPES or p.get('recipe_digest')!=SUPPORTED_RECIPES[p['schema']] or value['completion_digest']!=digest(marker) or not receipt_ledger_intact(self.store):fail('IMPORT_INTEGRITY','Knowledge-candidate history lacks its exact native completion proof.')
    receipt=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?',(scope_id,value['lease_owner'],'knowledge-candidate-job:'+key)).fetchone()
    arguments=dict(scope_id=scope_id,assessment_job_id=p['assessment_job_id'],expected_digest=p['expected_digest'])
    expected=digest(dict(kind='adjustment.mixed-execute' if p['schema']==MIXED_SCHEMA else 'adjustment.knowledge-candidates',scope_id=scope_id,payload={k:arguments[k] for k in ('assessment_job_id','expected_digest')}))
    if not receipt or receipt['input_digest']!=expected or receipt['result_json']!=encode(value['result']):fail('IMPORT_INTEGRITY','Knowledge-candidate result differs from its native atomic receipt.')
    self._validate_result(p,value['result'],arguments)
   return value
 def _validate_result(self,payload,value,args):
  if payload['schema']==MIXED_SCHEMA:
   from .adjustment_mixed import validate_result
   validate_result(value,args)
  else:
   from .tool_outputs import validate
   validate('adjustment_knowledge_apply',value,arguments=args)
 def run_one(self,session,scope_id,*,lease_seconds=600):
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Claim knowledge-candidate tasks outside a transaction.')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
   job=self.queue.claim(session,scope_id,kinds=[KIND],lease_seconds=lease_seconds)
  if job is None:return dict(state='idle')
  marker=dict(schema='seraph.adjustment-knowledge-completion/1',job_id=job['id'],payload_digest=digest(job['payload']))
  def effect():
   from .tool_outputs import validate,validate_write_receipt
   args=dict(assessment_job_id=job['payload']['assessment_job_id'],expected_digest=job['payload']['expected_digest'],operation_id='knowledge-candidate-job:'+job['id'])
   api=self.mixed if job['payload']['schema']==MIXED_SCHEMA else self.execution
   result=api.apply(session,scope_id,**args);self._validate_result(job['payload'],result,dict(scope_id=scope_id,**args));validate_write_receipt(self.store,session,args['operation_id'],result);return result
  try:
   if not bound(job):fail('ADJUSTMENT_TASK_INVALID','Knowledge-candidate task binding or retry budget is invalid.')
   self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=marker,effect=effect)
   return self.get(session,scope_id,job['id'])
  except Exception as error:
   code=error.code if isinstance(error,PlatformError) else 'KNOWLEDGE_CANDIDATE_ERROR'
   if not re.fullmatch('[A-Z0-9_]{1,80}',code):code='KNOWLEDGE_CANDIDATE_ERROR'
   if code in ('ACCESS_DENIED','INSUFFICIENT_SCOPE','STALE_LEASE'):raise
   with self.store.transaction(read_only=True):
    saved=self.get(session,scope_id,job['id'])
    if saved['state']=='succeeded':return saved
    current=self.queue._input_current(scope_id,KIND,job['payload'],job['input_versions'])
   if not current:return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=marker)
   return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=code,retryable=code=='KNOWLEDGE_CANDIDATE_ERROR')
