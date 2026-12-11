"""Native leased adjustment planning jobs. Completion persists proposals only."""
import re
from .core import digest,encode,PlatformError,fail
from .queue import JobQueue
from .adjustment_planner import AdjustmentPlanner
from .adjustment_proposals import INSTRUCTIONS,LEGACY_INSTRUCTIONS

KIND='knowledge.adjust-plan'
SCHEMA='seraph.adjustment-task/7'
RECIPE='native-adjustment-planning-v7'


def recipe_digest():return digest(dict(schema=SCHEMA,recipe=RECIPE,instructions=INSTRUCTIONS))

def history_instructions(schema):
 if schema in ('seraph.adjustment-task/4','seraph.adjustment-task/5','seraph.adjustment-task/6'):return LEGACY_INSTRUCTIONS
 if schema==SCHEMA:return INSTRUCTIONS
 fail('ADJUSTMENT_TASK_INVALID','Unsupported historical planning recipe.')

def history_recipe_digest(schema):
 if schema==SCHEMA:return recipe_digest()
 instructions=history_instructions(schema)
 return digest(dict(schema=schema,recipe='native-adjustment-planning-v'+schema.rsplit('/',1)[1],instructions=instructions))



def assertion_head(store,scope,key,version):
 from .evidence_tasks import epoch,review_digest
 from .assertion_interpretation import AssertionInterpretation
 review=store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope,key)).fetchone()
 acceptance=store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,key)).fetchone()
 return dict(assertion_id=key,assertion_revision=version,review_revision=review[0] if review else 0,
  acceptance_revision=acceptance[0] if acceptance else 0,evidence_epoch=epoch(store,scope,key,version),meaning_digest=digest(AssertionInterpretation(store)._interpret_in_snapshot(scope,key,version)),endpoint_review_digest=review_digest(store,scope,key,version))


def versions(payload,scope):
 refs=[dict(type='model_configuration',id=scope,revision=payload['arguments']['model_revision'])]
 refs.extend(dict(type=t['kind'],id=t['id'],revision=t['revision']) for t in payload['targets'])
 refs.extend(dict(type='source',id=s['source_id'],revision=s['source_revision']) for s in payload['source_heads'])
 refs.extend(dict(type='source',id=h['source_id'],revision=h['revision']) for h in payload.get('tag_heads',[]) if h['revision']>0)
 refs.extend(dict(type='source',id=h['source_id'],revision=h['revision']) for h in payload.get('alias_heads',[]) if h['revision']>0)
 if payload['policy']['source_id'] is not None:refs.append(dict(type='source',id=payload['policy']['source_id'],revision=payload['policy']['revision']))
 return refs


def inputs_current(store,scope,payload,input_versions):
 """Guard native metadata, including absent review/attestation heads; no model I/O."""
 try:
  if not isinstance(payload,dict) or set(payload)!={'schema','recipe_digest','arguments','snapshot_digest','targets','source_heads','assertion_heads','tag_heads','alias_heads','skill','policy'}:return False
  if payload['schema']!=SCHEMA or payload['recipe_digest']!=recipe_digest() or not isinstance(payload['snapshot_digest'],str) or not re.fullmatch('[0-9a-f]{64}',payload['snapshot_digest']):return False
  if AdjustmentPlanner.arguments(**payload['arguments'])!=payload['arguments']:return False
  from .adjustment_tags import current as tags_current
  if not tags_current(store,scope,payload['tag_heads'],payload['arguments']['entity_ids']):return False
  from .adjustment_aliases import current as aliases_current
  if not aliases_current(store,scope,payload['alias_heads'],payload['arguments']['entity_ids']):return False
  from .adjustment_policy import AdjustmentPolicy
  policy=AdjustmentPolicy(store).binding(scope)
  if encode(payload['policy'])!=encode(policy) or not policy['values']['enabled']:return False
  from .adjustment_skills import pinned_current
  if not pinned_current(store,scope,payload['skill']):return False
  from .trust import EvidenceTrust
  for span in payload['arguments']['evidence_spans']:
   if EvidenceTrust(store).lineage(scope,span['source_id'],span['source_revision'])['invalid_ancestor']:return False
  targets=payload['targets'];sources=payload['source_heads'];heads=payload['assertion_heads']
  if not isinstance(targets,list) or not 1<=len(targets)<=20 or not isinstance(sources,list) or not sources or len(targets)+len(sources)+1>100 or not isinstance(heads,list):return False
  expected={(kind,key) for kind,name in (('entity','entity_ids'),('assertion','assertion_ids')) for key in payload['arguments'][name]}
  if len(targets)!=len(expected) or {(t['kind'],t['id']) for t in targets}!=expected:return False
  if input_versions!=versions(payload,scope):return False
  for target in targets:
   if set(target)!={'kind','id','revision'} or type(target['revision']) is not int or target['revision']<1:return False
  if len({s['source_id'] for s in sources})!=len(sources):return False
  for source in sources:
   if set(source)!={'source_id','source_revision','attestation_revision'} or any(type(source[k]) is not int for k in ('source_revision','attestation_revision')) or source['source_revision']<1 or source['attestation_revision']<0:return False
   row=store.db.execute('SELECT revision FROM source_attestation_heads WHERE scope_id=? AND source_id=?',(scope,source['source_id'])).fetchone()
   if (row[0] if row else 0)!=source['attestation_revision']:return False
  assertion_targets=[t for t in targets if t['kind']=='assertion']
  if len(heads)!=len(assertion_targets) or {h['assertion_id'] for h in heads}!={t['id'] for t in assertion_targets}:return False
  for head in heads:
   if set(head)!={'assertion_id','assertion_revision','review_revision','acceptance_revision','evidence_epoch','meaning_digest','endpoint_review_digest'} or any(type(head[k]) is not int or head[k]<0 for k in ('assertion_revision','review_revision','acceptance_revision','evidence_epoch')):return False
  for head in heads:
   if any(not isinstance(head[k],str) or not re.fullmatch('[0-9a-f]{64}',head[k]) for k in ('meaning_digest','endpoint_review_digest')):return False
  for target in assertion_targets:
   actual=assertion_head(store,scope,target['id'],target['revision'])
   if next(h for h in heads if h['assertion_id']==target['id'])!=actual:return False
  return True
 except (ValueError,TypeError,KeyError,StopIteration,PlatformError):return False


class AdjustmentTasks:
 def __init__(self,store,*,transport=None):
  self.store=store;self.queue=JobQueue(store);self.planner=AdjustmentPlanner(store,transport=transport)

 def enqueue(self,session,scope_id,*,entity_ids,assertion_ids,evidence_spans,model_revision,skill_id=None):
  args=self.planner.arguments(entity_ids=entity_ids,assertion_ids=assertion_ids,evidence_spans=evidence_spans,model_revision=model_revision)
  with self.store.transaction():
   self.store._authorize(session,scope_id,'write')
   from .adjustment_policy import AdjustmentPolicy
   policy=AdjustmentPolicy(self.store).binding(scope_id)
   if not policy['values']['enabled']:fail('ADJUSTMENT_DISABLED','Adjustment planning tasks are disabled by the current scope policy.')
   selected_skill=policy['values']['skill_id'] if skill_id is None else skill_id
   from .adjustment_skills import resolve
   skill=resolve(self.store,session,scope_id,selected_skill)
   snapshot,_=self.planner._snapshot(session,scope_id,args['entity_ids'],args['assertion_ids'],args['evidence_spans'],args['model_revision'])
   payload=dict(schema=SCHEMA,recipe_digest=recipe_digest(),skill=skill,policy=policy,arguments=args,snapshot_digest=digest(snapshot),
    targets=[{k:t[k] for k in ('kind','id','revision')} for t in snapshot['targets']],source_heads=snapshot['source_heads'],assertion_heads=snapshot['assertion_heads'],tag_heads=snapshot['tag_heads'],alias_heads=snapshot['alias_heads'])
   refs=versions(payload,scope_id)
   if len(refs)>100:fail('ADJUSTMENT_INPUT_LIMIT','Adjustment metadata and evidence exceed the native reference budget.')
   return self.queue._enqueue(scope_id,kind=KIND,dedupe_key='adjust-plan:'+digest(payload),payload=payload,input_versions=refs)

 def get(self,session,scope_id,job_id):
  job=self.queue.get(session,scope_id,job_id)
  if job['kind']!=KIND:fail('NOT_FOUND','Adjustment planning task is unavailable.')
  return job

 def run_one(self,session,scope_id,*,lease_seconds=600):
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Run adjustment planning outside an open database transaction.')
  with self.store.transaction():
   self.store._authorize(session,scope_id,'read')
   job=self.queue.claim(session,scope_id,kinds=[KIND],lease_seconds=lease_seconds)
  if job is None:return dict(state='idle')
  try:
   payload=job['payload']
   if job['input_versions']!=versions(payload,scope_id):fail('ADJUSTMENT_TASK_INVALID','Adjustment input references differ from the native planning contract.')
   result=self.planner._plan(session,scope_id,**payload['arguments'],_expected_digest=payload['snapshot_digest'],_skill=payload['skill'])
  except Exception as error:
   # If metadata changed, let the native completion guard retire this generation.
   with self.store.transaction(read_only=True):
    self.store._authorize(session,scope_id,'read')
    current=self.queue._input_current(scope_id,KIND,job['payload'],job['input_versions'])
   if not current:return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=dict(proposal_only=True,knowledge_changed=False))
   code=error.code if isinstance(error,PlatformError) else 'ADJUSTMENT_MODEL_ERROR'
   if not re.fullmatch('[A-Z0-9_]{1,80}',code):code='ADJUSTMENT_MODEL_ERROR'
   if code in ('STALE_LEASE','ACCESS_DENIED','INSUFFICIENT_SCOPE'):raise
   retryable=code in ('ADJUSTMENT_MODEL_ERROR','MODEL_TIMEOUT','MODEL_HTTP_ERROR','MODEL_UNAVAILABLE','MODEL_RATE_LIMIT')
   return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=code,retryable=retryable)
  def effect():
   self.store._authorize(session,scope_id,'read');self.store._authorize(session,scope_id,'work')
   self.store._event(scope_id,'job',job['id'],job['fencing_token'],'knowledge.adjustment_planned','adjustment-plan-complete:'+job['id']+':'+str(job['fencing_token']))
   return result
  return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=result,effect=effect)
