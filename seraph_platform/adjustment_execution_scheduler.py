"""Automatic execution dispatch; native edit and completion remain one transaction."""
from .core import fail,digest,encode,PlatformError
from .queue import JobQueue
from .models import ModelConfiguration
from .adjustment_policy import AdjustmentPolicy,high_impact_values
from .automation import AutomationPolicy
from .promotion import Promotion
from .adjustment_execution_tasks import AdjustmentExecutionTasks,recipe_digest
from .adjustment_assessment_tasks import KIND as ASSESS_KIND
from .adjustment_entity_tasks import EntityChangeTasks,recipe_digest as entity_recipe_digest
from .adjustment_execution import AdjustmentExecution
from .adjustment_composite_tasks import AdjustmentCompositeTasks,recipe_digest as composite_recipe_digest
from .adjustment_composite_preparation import FIELDS as COMPOSITE_FIELDS
from .adjustment_knowledge_tasks import AdjustmentKnowledgeTasks,recipe_digest as knowledge_recipe_digest,mixed_recipe_digest,MIXED_SCHEMA

EVENT='knowledge.adjustment_assessed'
CONSUMER='adjustment-execution/1'
SCAN='knowledge.adjust-execution-scan'


def context(store,scope):
 row=store.db.execute('SELECT revision FROM model_configuration_heads WHERE scope_id=?',(scope,)).fetchone()
 return dict(model_revision=row[0] if row else 0,adjustment_policy=AdjustmentPolicy(store).binding(scope),verification_policy=AutomationPolicy(store)._read(scope),promotion_policy=Promotion(store)._policy(scope),execution_recipe_digest=digest(dict(low_impact=recipe_digest(),entity_metadata=entity_recipe_digest(),composite=composite_recipe_digest(),knowledge_revision=knowledge_recipe_digest(),mixed_knowledge=mixed_recipe_digest())))


def references(value,scope):
 refs=[dict(type='model_configuration',id=scope,revision=value['model_revision'])];policy=value['adjustment_policy']
 if policy['source_id'] is not None:refs.append(dict(type='source',id=policy['source_id'],revision=policy['revision']))
 return refs


def scan_current(store,scope,payload,refs):
 try:
  if not isinstance(payload,dict) or set(payload)!={'schema','context','epoch','after'} or payload['schema']!='seraph.adjustment-execution-scan/1':return False
  if type(payload['epoch']) is not int or payload['epoch']<0 or not isinstance(payload['after'],str) or len(payload['after'])>200:return False
  value=context(store,scope)
  return value['model_revision']>0 and value['adjustment_policy']['values']['enabled'] and encode(value)==encode(payload['context']) and refs==references(value,scope)
 except (ValueError,TypeError,KeyError,PlatformError):return False


class AdjustmentExecutionScheduler:
 def __init__(self,store):self.store=store;self.queue=JobQueue(store);self.tasks=AdjustmentExecutionTasks(store);self.entity_tasks=EntityChangeTasks(store);self.composite_tasks=AdjustmentCompositeTasks(store);self.knowledge_tasks=AdjustmentKnowledgeTasks(store)

 def _authorize(self,session,scope):
  for permission in ('read','write','work'):self.store._authorize(session,scope,permission)

 def _select(self,session,scope,key):
  tasks=self.tasks
  try:
   flags=high_impact_values(AdjustmentPolicy(self.store).binding(scope)['values']);tasks=self.tasks
   if flags['rename'] or flags['retype'] or flags['knowledge_revision']:
    _,plan,_,_=AdjustmentExecution(self.store)._assessment(session,scope,key)
    changes=[c for c in plan['proposal']['changes'] if c['patch']]
    if flags['knowledge_revision'] and any(c['target']['kind']=='assertion' for c in changes):tasks=self.knowledge_tasks
    elif (flags['rename'] or flags['retype']) and changes and all(c['target']['kind']=='entity' and c['patch'] and set(c['patch'])<= {'name','type_key'} for c in changes):tasks=self.entity_tasks
    elif (flags['rename'] or flags['retype']) and changes and any(set(c['patch'])&{'name','type_key'} for c in changes) and all(c['target']['kind']=='entity' and set(c['patch'])<=COMPOSITE_FIELDS for c in changes):tasks=self.composite_tasks
   task=tasks.enqueue(session,scope,assessment_job_id=key)
   return dict(assessment_job_id=key,state='task',job_id=task['id'],job_state=task['state'])
  except PlatformError as error:
   if error.code in ('REVISION_CONFLICT','ADJUSTMENT_ASSESSMENT_UNAVAILABLE','IMPORT_INTEGRITY','ADJUSTMENT_ASSESSMENT_INVALID','SOURCE_USE_BLOCKED') or tasks in (self.entity_tasks,self.composite_tasks,self.knowledge_tasks) and error.code in ('ADJUSTMENT_INPUT_LIMIT','MERGE_PREVIEW_LIMIT','MAPPING_INTEGRITY','IDENTITY_REVIEW_REQUIRED'):
    return dict(assessment_job_id=key,state='held',reason=error.code)
   raise

 def _scan_enqueue(self,scope,value,epoch,after=''):
  if not after:
   pending=self.store.db.execute("SELECT * FROM jobs WHERE scope_id=? AND kind=? AND state IN ('queued','retry_wait','running') AND json_extract(payload_json,'$.context.model_revision')=? AND json_extract(payload_json,'$.context.adjustment_policy.revision')=? AND json_extract(payload_json,'$.context.verification_policy.revision')=? AND json_extract(payload_json,'$.context.promotion_policy.revision')=? AND json_extract(payload_json,'$.context.execution_recipe_digest')=? ORDER BY created_at,id LIMIT 26",(scope,SCAN,value['model_revision'],value['adjustment_policy']['revision'],value['verification_policy']['revision'],value['promotion_policy']['revision'],value['execution_recipe_digest'])).fetchall()
   for row in pending:
    job=self.queue._decode(row)
    if encode(job['payload'].get('context'))==encode(value) and self.queue._input_current(scope,SCAN,job['payload'],job['input_versions']):return job
   if len(pending)>25:fail('ADJUSTMENT_INPUT_LIMIT','Pending execution scan inventory requires inspection.')
  payload=dict(schema='seraph.adjustment-execution-scan/1',context=value,epoch=epoch,after=after)
  return self.queue._enqueue(scope,kind=SCAN,dedupe_key='adjust-execution-scan:'+digest(payload),payload=payload,input_versions=references(value,scope))

 def dispatch(self,session,scope_id,*,limit=100):
  if type(limit) is not int or not 1<=limit<=1000:fail('INPUT_INVALID','Dispatch 1 to 1000 execution events.')
  with self.store.transaction():
   self._authorize(session,scope_id);model=ModelConfiguration(self.store).get(session,scope_id)
   if model['values'] is None:return dict(state='blocked',reason='MODEL_UNCONFIGURED',processed=0)
   value=context(self.store,scope_id);enabled=value['adjustment_policy']['values']['enabled']
   cursor=self.store.db.execute('SELECT last_sequence FROM pipeline_cursors WHERE scope_id=? AND consumer=?',(scope_id,CONSUMER)).fetchone();after=cursor[0] if cursor else 0
   events=self.store.db.execute('SELECT * FROM outbox WHERE scope_id=? AND sequence>? ORDER BY sequence LIMIT ?',(scope_id,after,limit)).fetchall();items=[]
   if enabled:
    seen=set()
    for event in events:
     if event['event_type']!=EVENT or event['aggregate_type']!='job' or event['aggregate_id'] in seen:continue
     key=event['aggregate_id'];seen.add(key)
     parent=self.store.db.execute('SELECT state,fencing_token FROM jobs WHERE scope_id=? AND kind=? AND id=?',(scope_id,ASSESS_KIND,key)).fetchone()
     if parent and parent['state']=='succeeded' and parent['fencing_token']==event['aggregate_revision']:items.append(self._select(session,scope_id,key))
    if self.store.db.execute("SELECT 1 FROM jobs WHERE scope_id=? AND kind=? AND state='succeeded' LIMIT 1",(scope_id,ASSESS_KIND)).fetchone():
     epoch=self.store.db.execute("SELECT COALESCE(MAX(sequence),0) FROM outbox WHERE scope_id=? AND aggregate_type IN ('source','source_attestation','assertion','review','entity','entity_identity','identity_attestation','automation_policy','promotion_policy','model_configuration')",(scope_id,)).fetchone()[0]
     scan=self._scan_enqueue(scope_id,value,epoch);items.append(dict(state='scan',job_id=scan['id'],job_state=scan['state']))
   if events:
    after=events[-1]['sequence'];self.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?) ON CONFLICT(scope_id,consumer) DO UPDATE SET last_sequence=excluded.last_sequence',(scope_id,CONSUMER,after))
   return dict(state='dispatched',processed=len(events),last_sequence=after,page_full=len(events)==limit,enabled=enabled,items=items)

 def scan_one(self,session,scope_id,*,limit=25):
  if type(limit) is not int or not 1<=limit<=25:fail('INPUT_INVALID','Scan 1 to 25 historical assessments.')
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Claim execution scans outside an open transaction.')
  with self.store.transaction():
   self._authorize(session,scope_id);job=self.queue.claim(session,scope_id,kinds=[SCAN],lease_seconds=600)
  if job is None:return dict(state='idle')
  payload=job['payload']
  def dispatch_page():
   self._authorize(session,scope_id)
   rows=self.store.db.execute("SELECT id FROM jobs WHERE scope_id=? AND kind=? AND state='succeeded' AND id>? ORDER BY id LIMIT ?",(scope_id,ASSESS_KIND,payload['after'],limit+1)).fetchall()
   items=[self._select(session,scope_id,row['id']) for row in rows[:limit]]
   following=self._scan_enqueue(scope_id,payload['context'],payload['epoch'],rows[limit-1]['id']) if len(rows)>limit else None
   return dict(state='scanned',processed=min(len(rows),limit),items=items,next_job_id=following['id'] if following else None,knowledge_changed=False)
  def effect():
   from .adjustment_scan_receipts import record
   return record(self.store,session,scope_id,job,dispatch_page)
  return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=dict(schema='seraph.adjustment-execution-scan-completion/1',job_id=job['id'],payload_digest=digest(payload)),effect=effect)

 def run_one(self,session,scope_id):
  stages=(('knowledge',self.knowledge_tasks),('composite',self.composite_tasks),('entity',self.entity_tasks),('execution',self.tasks))
  for stage,tasks in stages:
   job=tasks.run_one(session,scope_id)
   if job['state']!='idle':break
  if job['state']=='idle':return dict(state='idle',knowledge_changed=False)
  # Candidate creation is not verification completion or new L3 acceptance.
  changed=job['state']=='succeeded' and job['result']['knowledge_changed']
  schema={'knowledge':'seraph.adjustment-knowledge-worker-status/1','composite':'seraph.adjustment-composite-worker-status/1','entity':'seraph.adjustment-entity-worker-status/1','execution':'seraph.adjustment-execution-worker-status/1'}[stage]
  out=dict(schema=schema,state=job['state'],job_id=job['id'],attempts=job['attempts'],error_code=job['error_code'],knowledge_changed=changed,labels_changed=bool(job['state']=='succeeded' and job['result'].get('labels_changed',False)),aliases_changed=bool(job['state']=='succeeded' and job['result'].get('aliases_changed',False)),model_called=False)
  if stage=='knowledge':
   mixed=job['payload']['schema']==MIXED_SCHEMA;effects=job['result'] if job['state']=='succeeded' else {}
   out.update(candidate_creation_only=not mixed,candidate_revisions_created=bool(effects.get('candidate_revisions_created',changed)),independent_review_required=True,verification_completion_proven=False,acceptance_changed=False)
   if mixed:out.update(schema='seraph.adjustment-mixed-worker-status/1',entity_metadata_changed=bool(effects.get('entity_metadata_changed',False)),entity_revisions_changed=bool(effects.get('entity_revisions_changed',False)))
  return out
