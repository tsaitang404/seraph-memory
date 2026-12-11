"""Transactional completion-event dispatch and bounded historical assessment scan."""
from .core import digest,encode,fail,PlatformError
from .queue import JobQueue
from .models import ModelConfiguration
from .adjustment_policy import AdjustmentPolicy
from .adjustment_assessment_tasks import AdjustmentAssessmentTasks,recipe_digest
from .adjustment_tasks import KIND as PLAN_KIND

CONSUMER='adjustment-assessment/1'
EVENT='knowledge.adjustment_planned'
SCAN='knowledge.adjust-assessment-scan'


def scan_current(store,scope,payload,refs):
 try:
  if not isinstance(payload,dict) or set(payload)!={'schema','policy','model_revision','after','assessment_recipe_digest'} or payload['schema']!='seraph.adjustment-assessment-scan/2':return False
  if type(payload['model_revision']) is not int or not 1<=payload['model_revision']<2**63 or not isinstance(payload['after'],str) or len(payload['after'])>200:return False
  if payload['assessment_recipe_digest']!=recipe_digest():return False
  policy=AdjustmentPolicy(store).binding(scope)
  if encode(policy)!=encode(payload['policy']) or not policy['values']['enabled']:return False
  expected=[dict(type='model_configuration',id=scope,revision=payload['model_revision'])]
  if policy['source_id'] is not None:expected.append(dict(type='source',id=policy['source_id'],revision=policy['revision']))
  return refs==expected
 except (ValueError,TypeError,KeyError,PlatformError):return False


class AdjustmentAssessmentScheduler:
 def __init__(self,store,*,transport=None):
  self.store=store;self.queue=JobQueue(store);self.tasks=AdjustmentAssessmentTasks(store,transport=transport)

 def _authorize(self,session,scope):
  for permission in ('read','write','work'):self.store._authorize(session,scope,permission)

 def _select(self,session,scope,key):
  try:
   job=self.tasks.enqueue(session,scope,plan_job_id=key)
   return dict(plan_job_id=key,state='task',job_id=job['id'],job_state=job['state'])
  except PlatformError as error:
   if error.code in ('ADJUSTMENT_PLAN_UNAVAILABLE','REVISION_CONFLICT','SOURCE_USE_BLOCKED','ADJUSTMENT_PRIVATE_INPUT','ADJUSTMENT_INPUT_LIMIT'):
    return dict(plan_job_id=key,state='held',reason=error.code)
   raise

 def _scan_enqueue(self,scope,policy,model,after=''):
  payload=dict(schema='seraph.adjustment-assessment-scan/2',policy=policy,model_revision=model,after=after,assessment_recipe_digest=recipe_digest())
  refs=[dict(type='model_configuration',id=scope,revision=model)]
  if policy['source_id'] is not None:refs.append(dict(type='source',id=policy['source_id'],revision=policy['revision']))
  return self.queue._enqueue(scope,kind=SCAN,dedupe_key='adjust-assessment-scan:'+digest(payload),payload=payload,input_versions=refs)

 def dispatch(self,session,scope_id,*,limit=100):
  if type(limit) is not int or not 1<=limit<=1000:fail('INPUT_INVALID','Dispatch 1 to 1000 assessment events.')
  with self.store.transaction():
   self._authorize(session,scope_id);model=ModelConfiguration(self.store).get(session,scope_id)
   if model['values'] is None:return dict(state='blocked',reason='MODEL_UNCONFIGURED',processed=0)
   policy=AdjustmentPolicy(self.store).binding(scope_id)
   cursor=self.store.db.execute('SELECT last_sequence FROM pipeline_cursors WHERE scope_id=? AND consumer=?',(scope_id,CONSUMER)).fetchone();after=cursor[0] if cursor else 0
   rows=self.store.db.execute('SELECT * FROM outbox WHERE scope_id=? AND sequence>? ORDER BY sequence LIMIT ?',(scope_id,after,limit)).fetchall();items=[]
   if policy['values']['enabled']:
    seen=set()
    for event in rows:
     if event['event_type']!=EVENT or event['aggregate_type']!='job' or event['aggregate_id'] in seen:continue
     key=event['aggregate_id'];seen.add(key)
     parent=self.store.db.execute('SELECT state,fencing_token FROM jobs WHERE scope_id=? AND id=? AND kind=?',(scope_id,key,PLAN_KIND)).fetchone()
     if parent and parent['state']=='succeeded' and parent['fencing_token']==event['aggregate_revision']:items.append(self._select(session,scope_id,key))
    if self.store.db.execute("SELECT 1 FROM jobs WHERE scope_id=? AND kind=? AND state='succeeded' LIMIT 1",(scope_id,PLAN_KIND)).fetchone():
     scan=self._scan_enqueue(scope_id,policy,model['revision']);items.append(dict(state='scan',job_id=scan['id'],job_state=scan['state']))
   if rows:
    after=rows[-1]['sequence'];self.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?) ON CONFLICT(scope_id,consumer) DO UPDATE SET last_sequence=excluded.last_sequence',(scope_id,CONSUMER,after))
   return dict(state='dispatched',processed=len(rows),last_sequence=after,page_full=len(rows)==limit,enabled=policy['values']['enabled'],items=items)

 def scan_one(self,session,scope_id,*,limit=25):
  if type(limit) is not int or not 1<=limit<=25:fail('INPUT_INVALID','Scan 1 to 25 historical proposals.')
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Run assessment scan leasing outside an open database transaction.')
  with self.store.transaction():
   self._authorize(session,scope_id);job=self.queue.claim(session,scope_id,kinds=[SCAN],lease_seconds=600)
  if job is None:return dict(state='idle')
  payload=job['payload']
  def dispatch_page():
   self._authorize(session,scope_id)
   rows=self.store.db.execute("SELECT id FROM jobs WHERE scope_id=? AND kind=? AND state='succeeded' AND id>? ORDER BY id LIMIT ?",(scope_id,PLAN_KIND,payload['after'],limit+1)).fetchall()
   items=[self._select(session,scope_id,row['id']) for row in rows[:limit]]
   following=self._scan_enqueue(scope_id,payload['policy'],payload['model_revision'],rows[limit-1]['id']) if len(rows)>limit else None
   return dict(state='scanned',processed=min(len(rows),limit),items=items,next_job_id=following['id'] if following else None,knowledge_changed=False)
  def effect():
   from .adjustment_scan_receipts import record
   return record(self.store,session,scope_id,job,dispatch_page)
  return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=dict(schema='seraph.adjustment-assessment-scan-completion/1',job_id=job['id'],payload_digest=digest(payload)),effect=effect)

 def run_one(self,session,scope_id):
  job=self.tasks.run_one(session,scope_id)
  if job['state']=='idle':return dict(state='idle',knowledge_changed=False)
  return dict(schema='seraph.adjustment-assessment-worker-status/1',state=job['state'],job_id=job['id'],attempts=job['attempts'],error_code=job['error_code'],assessment_saved=job['state']=='succeeded',knowledge_changed=False,automatic_write_authorized=False)
