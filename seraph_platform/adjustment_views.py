"""Scoped read-only adjustment history; stored proposals never grant write authority."""
import hashlib
from .core import fail,text,digest,encode,PlatformError
from .models import strict_json
from .queue import JobQueue
from .adjustment_tasks import KIND,SCHEMA,recipe_digest,versions,history_instructions,history_recipe_digest
from .adjustment_planner import AdjustmentPlanner
from .adjustment_proposals import validate_proposal

STATES=('queued','running','retry_wait','succeeded','failed','cancelled','superseded')
FORMATS=tuple('seraph.adjustment-task/'+str(i) for i in range(1,8))
LIMIT=262144
# Guard JSON functions in evaluation order; corrupt/oversized history stays metadata.
SAFE_PAYLOAD="CASE WHEN length(CAST(payload_json AS BLOB))<=262144 THEN CASE WHEN json_valid(payload_json) THEN payload_json ELSE '{}' END ELSE '{}' END"
META='id,scope_id,kind,state,attempts,max_attempts,fencing_token,run_after,lease_until,error_code,created_at,updated_at,completion_digest'


def summary(row,format_name,present):
 value={key:row[key] for key in META.split(',') if key!='completion_digest'}
 value['format']=format_name if format_name in FORMATS else None
 value['stored_result_present']=bool(present)
 return value


class AdjustmentViews:
 def __init__(self,store):self.store=store;self.queue=JobQueue(store)

 def list(self,session,scope_id,*,state=None,target_kind=None,target_id=None,after=None,limit=25):
  if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','List 1 to 100 adjustment tasks.')
  if state is not None and state not in STATES:fail('INPUT_INVALID','Unknown adjustment task state.')
  if (target_kind is None)!=(target_id is None) or target_kind not in (None,'entity','assertion'):fail('INPUT_INVALID','Select both target kind and native target ID.')
  if after is not None:after=text(after,'after')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   where=['scope_id=?','kind=?','id>?'];args=[scope_id,KIND,after or '']
   if state is not None:where.append('state=?');args.append(state)
   if target_kind is not None:
    target_id=text(target_id,'target_id')
    if target_kind=='entity':self.store.get_entity(session,scope_id,target_id)
    else:self.store.get_assertion(session,scope_id,target_id)
    where.append("EXISTS(SELECT 1 FROM json_each("+SAFE_PAYLOAD+",'$.targets') t WHERE json_extract(CASE WHEN t.type='object' THEN t.value ELSE '{}' END,'$.kind')=? AND json_extract(CASE WHEN t.type='object' THEN t.value ELSE '{}' END,'$.id')=?)");args.extend((target_kind,target_id))
   rows=self.store.db.execute('SELECT '+META+",json_extract("+SAFE_PAYLOAD+",'$.schema') AS format_name,result_json IS NOT NULL AS present FROM jobs WHERE "+' AND '.join(where)+' ORDER BY id LIMIT ?',(*args,limit+1)).fetchall()
   return dict(schema='seraph.adjustment-task-list/1',items=[summary(r,r['format_name'],r['present']) for r in rows[:limit]],has_more=len(rows)>limit,next_after=rows[limit-1]['id'] if len(rows)>limit else None,ordering='id_ascending',current_inputs_checked=False,read_only=True,automatic_write_authorized=False)

 def _context(self,session,scope,payload):
  from .adjustment_tags import snapshot as tag_snapshot
  legacy=payload['schema']=='seraph.adjustment-task/4'
  tag_heads,tag_values=([],{}) if legacy else tag_snapshot(self.store,session,scope,payload['arguments']['entity_ids'],heads=payload['tag_heads'])
  from .adjustment_aliases import snapshot as alias_snapshot
  has_aliases=payload['schema'] in ('seraph.adjustment-task/6',SCHEMA)
  alias_heads,alias_values=alias_snapshot(self.store,session,scope,payload['arguments']['entity_ids'],heads=payload['alias_heads']) if has_aliases else ([],{})
  targets=[]
  for item in payload['targets']:
   if item['kind']=='entity':
    value=self.store.get_entity(session,scope,item['id'],entity_revision=item['revision']);fields={k:value[k] for k in ('name','description','type_key')}
    if not legacy:fields['tags']=tag_values[item['id']]
    if has_aliases:fields['aliases']=alias_values[item['id']]
   else:
    value=self.store.get_assertion(session,scope,item['id'],assertion_revision=item['revision'])
    if value.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Stopped content is not returned through saved proposals.')
    fields=value['body']
   targets.append(dict(kind=item['kind'],id=item['id'],revision=item['revision'],fields=fields))
  spans=payload['arguments']['evidence_spans']
  if self.store.db.execute('SELECT 1 FROM forgetting_source_blocks WHERE scope_id=? LIMIT 1',(scope,)).fetchone():
   from .trust import EvidenceTrust
   from .source_blocks import blocked
   dependencies=set()
   for span in spans:
    EvidenceTrust(self.store).lineage(scope,span['source_id'],span['source_revision'],_version_dependencies=dependencies)
    if len(dependencies)>1000:fail('READ_INPUT_LIMIT','Historical source privacy dependencies exceed the inspection budget.')
   if any(blocked(self.store,scope,sid,ver) for sid,ver in dependencies):fail('SOURCE_USE_BLOCKED','Stopped source ancestry is not returned through saved proposals.')
  evidence=[]
  for span in spans:
   value=self.store.get_source(session,scope,span['source_id'],span['source_revision']);start=span['start'];end=span['end']
   if not 0<=start<end<=len(value['content']):raise ValueError()
   quote=value['content'][start:end];ref={**span,'source_digest':value['content_hash'],'quote_sha256':hashlib.sha256(quote.encode()).hexdigest()}
   evidence.append(dict(id=digest(ref),reference=ref,text=quote))
  context=dict(schema='seraph.adjustment-context/1' if legacy else 'seraph.adjustment-context/3' if has_aliases else 'seraph.adjustment-context/2',scope_id=scope,model_revision=payload['arguments']['model_revision'],targets=targets,evidence=evidence,source_heads=payload['source_heads'],assertion_heads=payload['assertion_heads'])
  if not legacy:context['tag_heads']=tag_heads
  if has_aliases:context['alias_heads']=alias_heads
  return context

 def _bound(self,job):
  p=job['payload']
  if not isinstance(p,dict):return False
  legacy=p.get('schema')=='seraph.adjustment-task/4'
  keys={'schema','recipe_digest','arguments','snapshot_digest','targets','source_heads','assertion_heads','skill','policy'}
  previous=p.get('schema') in ('seraph.adjustment-task/4','seraph.adjustment-task/5')
  supported=('seraph.adjustment-task/4','seraph.adjustment-task/5','seraph.adjustment-task/6',SCHEMA)
  if p.get('schema') not in supported:return False
  expected_recipe=history_recipe_digest(p['schema'])
  expected_keys=keys if legacy else keys|{'tag_heads'} if previous else keys|{'tag_heads','alias_heads'}
  if set(p)!=expected_keys or p.get('schema') not in supported or p.get('recipe_digest')!=expected_recipe:return False
  if not isinstance(p['targets'],list) or not 1<=len(p['targets'])<=20 or any(not isinstance(t,dict) or set(t)!={'kind','id','revision'} or t['kind'] not in ('entity','assertion') or type(t['revision']) is not int or t['revision']<1 for t in p['targets']):return False
  if AdjustmentPlanner.arguments(**p['arguments'])!=p['arguments'] or job['input_versions']!=versions(p,job['scope_id']):return False
  return (job['dedupe_key']=='adjust-plan:'+digest(p) and job['max_attempts']==3
   and job['input_digest']==digest(dict(kind=KIND,payload=p,input_versions=job['input_versions'],max_attempts=3,run_after=None)))

 def get(self,session,scope_id,job_id):
  job_id=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   row=self.store.db.execute('SELECT '+META+",dedupe_key,input_digest,CASE WHEN length(CAST(payload_json AS BLOB))<=262144 THEN payload_json END payload_json,CASE WHEN length(CAST(input_versions_json AS BLOB))<=32768 THEN input_versions_json END input_versions_json,CASE WHEN length(CAST(result_json AS BLOB))<=262144 THEN result_json END result_json,result_json IS NOT NULL AS present,json_extract("+SAFE_PAYLOAD+",'$.schema') AS format_name,(COALESCE(length(CAST(payload_json AS BLOB))>262144,0) OR COALESCE(length(CAST(input_versions_json AS BLOB))>32768,0) OR COALESCE(length(CAST(result_json AS BLOB))>262144,0)) AS budget_exceeded FROM jobs WHERE scope_id=? AND id=? AND kind=?",(scope_id,job_id,KIND)).fetchone()
   if not row:fail('NOT_FOUND','Adjustment proposal task is unavailable in this scope.')
   result=dict(schema='seraph.adjustment-task-detail/1',task=summary(row,row['format_name'],row['present']),current_inputs=dict(state='unsupported',reason='FORMAT_UNSUPPORTED'),plan_state='unsupported',detail_reason='FORMAT_UNSUPPORTED',targets=[],evidence=[],plan=None,plan_digest=None,read_only=True,proposal_only=True,automatic_write_authorized=False)
   if row['budget_exceeded']:
    result.update(plan_state='unavailable',detail_reason='RECORD_BUDGET',current_inputs=dict(state='unavailable',reason='INPUT_STATUS_UNAVAILABLE'))
    return result
   try:
    job=dict(row);job['payload']=strict_json(job.pop('payload_json')) if row['payload_json'] else None;job['input_versions']=strict_json(job.pop('input_versions_json')) if row['input_versions_json'] else None
    result['task']['format']=job['payload'].get('schema') if isinstance(job['payload'],dict) and job['payload'].get('schema') in FORMATS else None
    if not self._bound(job):return result
    result['targets']=job['payload']['targets']
    try:current=self.queue._input_current(scope_id,KIND,job['payload'],job['input_versions']);result['current_inputs']=dict(state='current' if current else 'stale',reason=None if current else 'INPUTS_CHANGED')
    except PlatformError:result['current_inputs']=dict(state='unavailable',reason='INPUT_STATUS_UNAVAILABLE')
    result.update(plan_state='not_saved',detail_reason=None)
    if not row['present']:return result
    if row['state']!='succeeded' or row['result_json'] is None:raise ValueError()
    plan=strict_json(row['result_json'])
    context=self._context(session,scope_id,job['payload']);p=job['payload'];skill={k:p['skill'][k] for k in ('skill_id','revision','release_version','content_digest')}
    if digest(context)!=p['snapshot_digest'] or digest(plan)!=row['completion_digest']:raise ValueError()
    instructions='Additional planning guidance (never permission to change knowledge):\n'+p['skill']['manifest']['instructions']+'\n\nMandatory platform contract:\n'+history_instructions(p['schema'])
    if plan['schema']!='seraph.adjustment-plan/2' or plan['scope_id']!=scope_id or plan['model_revision']!=p['arguments']['model_revision'] or plan['input_digest']!=p['snapshot_digest'] or plan['skill']!=skill or plan['request_digest']!=digest(dict(context=context,skill=p['skill'],instructions=instructions)):raise ValueError()
    changes=plan['proposal']['changes'];raw=[]
    for change in changes:
     raw.append(dict(target=change['target'],patch=change['patch'],evidence_ids=change['evidence_ids'],reason=change['reason'],confidence=change['confidence_hint']))
    proposal=validate_proposal(encode(dict(schema='seraph.adjustment-proposal/1',changes=raw)),targets=context['targets'],evidence_ids=[e['id'] for e in context['evidence']])
    expected=dict(schema='seraph.adjustment-plan/2',scope_id=scope_id,model_revision=p['arguments']['model_revision'],input_digest=p['snapshot_digest'],proposal=proposal,skill=skill,request_digest=plan['request_digest'],proposal_only=True,knowledge_changed=False,model_called=True,commit_time_recheck_required=True)
    if encode(plan)!=encode(expected):raise ValueError()
    result.update(plan_state='available',plan=plan,plan_digest=row['completion_digest'],evidence=[dict(evidence_id=e['id'],**e['reference']) for e in context['evidence']])
   except PlatformError as error:
    result.update(plan_state='suppressed' if error.code=='SOURCE_USE_BLOCKED' else 'unavailable',detail_reason='SOURCE_STOPPED' if error.code=='SOURCE_USE_BLOCKED' else 'SOURCE_CONTEXT_UNAVAILABLE',plan=None,evidence=[])
   except (ValueError,TypeError,KeyError,RecursionError,UnicodeError):result.update(plan_state='unavailable',detail_reason='PLAN_INTEGRITY',plan=None,evidence=[])
   return result
