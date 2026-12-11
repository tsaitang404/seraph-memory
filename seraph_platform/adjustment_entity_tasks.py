"""Durable fenced entity metadata edits; no provider calls or legacy task adoption."""
import re
from .core import fail,digest,encode,text,PlatformError
from .queue import JobQueue
from .adjustment_entity_execution import EntityChangeExecution,protected
from .adjustment_assessment_tasks import KIND as ASSESS_KIND,inputs_current as assessment_current

KIND='knowledge.adjust-entity'
SCHEMA='seraph.adjustment-entity-task/2'
SUPPORTED_RECIPES={
 'seraph.adjustment-entity-task/1':digest(dict(schema='seraph.adjustment-entity-task/1',recipe='native-atomic-entity-metadata-v1')),
 SCHEMA:digest(dict(schema=SCHEMA,recipe='native-atomic-entity-metadata-with-no-change-v2')),
}


def recipe_digest():return SUPPORTED_RECIPES[SCHEMA]


def bound(job):
 return job['max_attempts']==3 and job['dedupe_key']=='adjust-entity:'+digest(job['payload']) and job['input_digest']==digest(dict(kind=KIND,payload=job['payload'],input_versions=job['input_versions'],max_attempts=3,run_after=None))


def inputs_current(store,scope,payload,refs):
 try:
  if not isinstance(payload,dict) or set(payload)!={'schema','recipe_digest','assessment_job_id','assessment_digest','expected_digest','protection_digest'} or payload['schema']!=SCHEMA or payload['recipe_digest']!=recipe_digest():return False
  if any(not isinstance(payload[k],str) or not re.fullmatch('[a-f0-9]{64}',payload[k]) for k in ('assessment_digest','expected_digest','protection_digest')):return False
  key=text(payload['assessment_job_id'],'assessment_job_id')
  row=store.db.execute("SELECT * FROM jobs WHERE scope_id=? AND id=? AND kind=? AND state='succeeded' AND length(CAST(payload_json AS BLOB))<=262144 AND length(CAST(input_versions_json AS BLOB))<=32768 AND length(CAST(result_json AS BLOB))<=262144",(scope,key,ASSESS_KIND)).fetchone()
  if not row:return False
  parent=JobQueue(store)._decode(row)
  if parent['completion_digest']!=payload['assessment_digest'] or digest(parent['result'])!=payload['assessment_digest'] or parent['input_versions']!=refs:return False
  if parent['max_attempts']!=3 or parent['dedupe_key']!='adjust-assess:'+digest(parent['payload']) or parent['input_digest']!=digest(dict(kind=ASSESS_KIND,payload=parent['payload'],input_versions=refs,max_attempts=3,run_after=None)):return False
  if not assessment_current(store,scope,parent['payload'],refs):return False
  heads=[dict(r) for r in store.db.execute('SELECT id,current_revision,type_key FROM entities WHERE scope_id=? ORDER BY id LIMIT 10001',(scope,))]
  if len(heads)>10000:return False
  return digest(dict(protected=protected(store,scope,None,key),heads=heads))==payload['protection_digest']
 except (PlatformError,ValueError,TypeError,KeyError,RecursionError):return False


class EntityChangeTasks:
 def __init__(self,store):self.store=store;self.queue=JobQueue(store);self.execution=EntityChangeExecution(store)
 def enqueue(self,session,scope_id,*,assessment_job_id):
  key=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
   binding,_=self.execution._prepare(session,scope_id,key);parent=self.queue.get(session,scope_id,key)
   payload=dict(schema=SCHEMA,recipe_digest=recipe_digest(),assessment_job_id=key,assessment_digest=parent['completion_digest'],expected_digest=digest(binding),protection_digest=digest(dict(protected=binding['protected'],heads=binding['heads'])))
   return self.queue._enqueue(scope_id,kind=KIND,dedupe_key='adjust-entity:'+digest(payload),payload=payload,input_versions=parent['input_versions'])
 def get(self,session,scope_id,job_id):
  key=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   row=self.store.db.execute('SELECT kind,length(CAST(payload_json AS BLOB)) p,length(CAST(input_versions_json AS BLOB)) v,length(CAST(result_json AS BLOB)) r FROM jobs WHERE scope_id=? AND id=?',(scope_id,key)).fetchone()
   if not row or row['kind']!=KIND:fail('NOT_FOUND','Entity-change task is unavailable in this scope.')
   if row['p']>262144 or row['v']>32768 or row['r'] is not None and row['r']>262144:fail('ADJUSTMENT_INPUT_LIMIT','Entity-change task exceeds its bounded history format.')
   value=self.queue.get(session,scope_id,key)
   if value['state']=='succeeded':
    from .split_preparation_checkpoint import receipt_ledger_intact
    from .tool_outputs import validate
    p=value['payload'];marker=dict(schema='seraph.adjustment-entity-completion/1',job_id=key,payload_digest=digest(p))
    if not bound(value) or p.get('schema') not in SUPPORTED_RECIPES or p.get('recipe_digest')!=SUPPORTED_RECIPES[p['schema']] or value['completion_digest']!=digest(marker) or not receipt_ledger_intact(self.store):fail('IMPORT_INTEGRITY','Entity-change history lacks its exact native completion proof.')
    receipt=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?',(scope_id,value['lease_owner'],'entity-change-job:'+key)).fetchone()
    arguments=dict(scope_id=scope_id,assessment_job_id=p['assessment_job_id'],expected_digest=p['expected_digest'])
    expected=digest(dict(kind='adjustment.entity-change',scope_id=scope_id,payload={k:arguments[k] for k in ('assessment_job_id','expected_digest')}))
    if not receipt or receipt['input_digest']!=expected or receipt['result_json']!=encode(value['result']):fail('IMPORT_INTEGRITY','Entity-change result differs from its native atomic receipt.')
    validate('adjustment_entity_apply',value['result'],arguments=arguments)
   return value
 def run_one(self,session,scope_id,*,lease_seconds=600):
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Claim entity-change tasks outside a transaction.')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
   job=self.queue.claim(session,scope_id,kinds=[KIND],lease_seconds=lease_seconds)
  if job is None:return dict(state='idle')
  marker=dict(schema='seraph.adjustment-entity-completion/1',job_id=job['id'],payload_digest=digest(job['payload']))
  def effect():
   from .tool_outputs import validate,validate_write_receipt
   args=dict(assessment_job_id=job['payload']['assessment_job_id'],expected_digest=job['payload']['expected_digest'],operation_id='entity-change-job:'+job['id'])
   result=self.execution.apply(session,scope_id,**args);validate('adjustment_entity_apply',result,arguments=dict(scope_id=scope_id,**args));validate_write_receipt(self.store,session,args['operation_id'],result);return result
  try:
   if not bound(job):fail('ADJUSTMENT_TASK_INVALID','Entity-change task binding or retry budget is invalid.')
   self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=marker,effect=effect)
   return self.get(session,scope_id,job['id'])
  except Exception as error:
   code=error.code if isinstance(error,PlatformError) else 'ENTITY_CHANGE_ERROR'
   if not re.fullmatch('[A-Z0-9_]{1,80}',code):code='ENTITY_CHANGE_ERROR'
   if code in ('ACCESS_DENIED','INSUFFICIENT_SCOPE','STALE_LEASE'):raise
   with self.store.transaction(read_only=True):
    saved=self.get(session,scope_id,job['id'])
    if saved['state']=='succeeded':return saved
    current=self.queue._input_current(scope_id,KIND,job['payload'],job['input_versions'])
   if not current:return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=marker)
   return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=code,retryable=code=='ENTITY_CHANGE_ERROR')
