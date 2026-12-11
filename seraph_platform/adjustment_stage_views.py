"""Read-only historical observations and native effect receipts, never authority."""
from .core import fail,text,digest,encode,PlatformError
from .models import strict_json
from .queue import JobQueue
from .adjustment_views import AdjustmentViews,META
from .adjustment_assessment import INSTRUCTIONS,validate
from .adjustment_assessment_tasks import KIND,SCHEMA,recipe_digest
from .adjustment_tasks import KIND as PLAN_KIND


class AdjustmentStageViews:
 def __init__(self,store):self.store=store

 def _load(self,scope,key,kind):
  row=self.store.db.execute('SELECT '+META+",dedupe_key,input_digest,CASE WHEN length(CAST(payload_json AS BLOB))<=262144 THEN payload_json END payload_json,CASE WHEN length(CAST(input_versions_json AS BLOB))<=32768 THEN input_versions_json END input_versions_json,CASE WHEN length(CAST(result_json AS BLOB))<=262144 THEN result_json END result_json,result_json IS NOT NULL AS present,(COALESCE(length(CAST(payload_json AS BLOB))>262144,0) OR COALESCE(length(CAST(input_versions_json AS BLOB))>32768,0) OR COALESCE(length(CAST(result_json AS BLOB))>262144,0)) AS budget_exceeded FROM jobs WHERE scope_id=? AND id=? AND kind=?",(scope,key,kind)).fetchone()
  if not row:fail('NOT_FOUND','Adjustment stage task is unavailable in this scope.')
  return dict(row)

 def assessment_get(self,session,scope_id,job_id):
  job_id=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read');row=self._load(scope_id,job_id,KIND)
   meta={k:row[k] for k in META.split(',') if k!='completion_digest'}
   meta.update(format=None,stored_result_present=bool(row['present']))
   out=dict(schema='seraph.adjustment-assessment-detail/1',task=meta,parent_plan_job_id=None,input_status='unsupported',result_state='unsupported',reason='FORMAT_UNSUPPORTED',observations=[],read_only=True,model_called=False,knowledge_changed=False,automatic_write_authorized=False)
   if row['budget_exceeded']:
    out.update(input_status='unavailable',result_state='unavailable',reason='RECORD_BUDGET');return out
   try:
    p=strict_json(row['payload_json']) if row['payload_json'] else None
    refs=strict_json(row['input_versions_json']) if row['input_versions_json'] else None
    if isinstance(p,dict) and p.get('schema') in ('seraph.adjustment-assessment-task/1',SCHEMA):meta['format']=p['schema']
    if not isinstance(p,dict) or p.get('schema')!=SCHEMA:return out
    if set(p)!={'schema','recipe_digest','binding'} or p['recipe_digest']!=recipe_digest():raise ValueError()
    binding=p['binding']
    if not isinstance(binding,dict) or set(binding)!={'job_id','plan_digest','context_digest','policy','request_digest'} or not isinstance(binding['job_id'],str) or not binding['job_id'].strip():raise ValueError()
    if row['max_attempts']!=3 or row['dedupe_key']!='adjust-assess:'+digest(p) or row['input_digest']!=digest(dict(kind=KIND,payload=p,input_versions=refs,max_attempts=3,run_after=None)):raise ValueError()
    views=AdjustmentViews(self.store);detail=views.get(session,scope_id,binding['job_id'])
    if detail['plan_state']!='available':
     out.update(input_status='unavailable',result_state='suppressed' if detail['plan_state']=='suppressed' else 'unavailable',reason='SOURCE_STOPPED' if detail['plan_state']=='suppressed' else 'PARENT_PLAN_UNAVAILABLE');return out
    parent=self._load(scope_id,binding['job_id'],PLAN_KIND)
    if parent['budget_exceeded']:raise ValueError()
    original=strict_json(parent['payload_json']);parent_refs=strict_json(parent['input_versions_json'])
    context=views._context(session,scope_id,original)
    request=dict(schema='seraph.adjustment-assessment-context/1',scope_id=scope_id,model_revision=context['model_revision'],targets=context['targets'],evidence=context['evidence'],changes=[dict(target=c['target'],patch=c['patch']) for c in detail['plan']['proposal']['changes']])
    expected_binding=dict(job_id=binding['job_id'],plan_digest=detail['plan_digest'],context_digest=digest(context),policy=original['policy'],request_digest=digest(dict(instructions=INSTRUCTIONS,context=request)))
    if refs!=parent_refs or encode(binding)!=encode(expected_binding) or binding['context_digest']!=original['snapshot_digest']:raise ValueError()
    out['parent_plan_job_id']=binding['job_id']
    try:
     current=JobQueue(self.store)._input_current(scope_id,KIND,p,refs)
     out['input_status']='current' if current else 'stale'
    except PlatformError:out['input_status']='unavailable'
    out.update(result_state='not_saved',reason=None)
    if not row['present']:return out
    result=strict_json(row['result_json'])
    if row['state']!='succeeded' or digest(result)!=row['completion_digest']:raise ValueError()
    raw=[{k:v for k,v in item.items() if k!='automatic_write_authorized'} for item in result['assessments']]
    assessments=validate(encode(dict(schema='seraph.adjustment-assessment-response/2',assessments=raw)),request)
    expected=dict(schema='seraph.adjustment-assessment/2',scope_id=scope_id,**binding,assessments=assessments,model_called=True,knowledge_changed=False,automatic_write_authorized=False,commit_time_recheck_required=True)
    if encode(result)!=encode(expected):raise ValueError()
    out.update(result_state='available',observations=[dict(change_index=a['change_index'],verdict=a['verdict'],meaning=a['meaning'],evidence_count=len(a['evidence_ids'])) for a in assessments]);return out
   except (ValueError,TypeError,KeyError,StopIteration,RecursionError,UnicodeError,PlatformError):
    if out['input_status']=='unsupported':out['input_status']='unavailable'
    out.update(result_state='unavailable',reason='STAGE_INTEGRITY',observations=[]);return out

 def execution_get(self,session,scope_id,job_id):
  from .adjustment_execution_tasks import KIND as EXEC_KIND,SCHEMA as EXEC_SCHEMA,recipe_digest as execution_recipe,bound_job,AdjustmentExecutionTasks
  job_id=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read');row=self._load(scope_id,job_id,EXEC_KIND)
   meta={k:row[k] for k in META.split(',') if k!='completion_digest'}
   meta.update(format=None,stored_result_present=bool(row['present']))
   out=dict(schema='seraph.adjustment-execution-detail/1',task=meta,parent_assessment_job_id=None,parent_plan_job_id=None,parent_assessment_state='unsupported',input_status='unsupported',result_state='unsupported',reason='FORMAT_UNSUPPORTED',dispositions=[],recorded_effects=None,read_only=True,model_called=False,knowledge_changed=False,automatic_write_authorized=False)
   if row['budget_exceeded']:
    out.update(input_status='unavailable',result_state='unavailable',reason='RECORD_BUDGET');return out
   try:
    p=strict_json(row['payload_json']) if row['payload_json'] else None
    refs=strict_json(row['input_versions_json']) if row['input_versions_json'] else None
    known=tuple('seraph.adjustment-execution-task/'+str(i) for i in range(1,5))
    if not isinstance(p,dict) or p.get('schema') not in known:return out
    meta['format']=p['schema']
    # Retain older task formats without silently adopting current execution
    # semantics. Supported historical results still use the original receipt.
    if p['schema']!=EXEC_SCHEMA:return out
    if set(p)!={'schema','recipe_digest','assessment_job_id','assessment_digest','expected_digest','prerequisites'} or p.get('recipe_digest')!=execution_recipe():raise ValueError()
    job=dict(row,payload=p,input_versions=refs)
    if not bound_job(job) or not isinstance(p.get('assessment_job_id'),str) or not p['assessment_job_id'].strip():raise ValueError()
    out.update(parent_assessment_job_id=p['assessment_job_id'],parent_assessment_state='unavailable')
    parent_row=None
    try:
     parent_row=self._load(scope_id,p['assessment_job_id'],KIND)
     if parent_row['budget_exceeded'] or parent_row['state']!='succeeded' or parent_row['completion_digest']!=p['assessment_digest'] or strict_json(parent_row['input_versions_json'])!=refs:raise ValueError()
     parent=self.assessment_get(session,scope_id,p['assessment_job_id'])
     out['parent_assessment_state']=parent['result_state']
     if parent['result_state']=='available':out['parent_plan_job_id']=parent['parent_plan_job_id']
    except (ValueError,TypeError,KeyError,RecursionError,UnicodeError,PlatformError):
     out['parent_assessment_state']='unavailable'
     if row['state']!='succeeded':raise ValueError()
    try:out['input_status']='current' if JobQueue(self.store)._input_current(scope_id,EXEC_KIND,p,refs) else 'stale'
    except PlatformError:out['input_status']='unavailable'
    out.update(result_state='not_saved',reason=None)
    if not row['present']:
     if row['state']=='succeeded':raise ValueError()
     return out
    if row['state']!='succeeded':raise ValueError()
    # This reader checks the bounded row again in this same snapshot; the
    # existing native get verifies the completion marker, ledger, root input
    # fingerprint, exact saved result and its historical typed contract.
    saved=AdjustmentExecutionTasks(self.store).get(session,scope_id,job_id)['result']
    dispositions=[]
    for item in saved['items']:
     dispositions.append(dict(change_index=item['change_index'],target=item['target'],action=item['action'],reason=item['reason'],written_revision=item.get('revision'),tags_added_count=item.get('tag_change',{}).get('added_count',0),aliases_added_count=item.get('alias_change',{}).get('added_count',0)))
    out.update(result_state='available',dispositions=dispositions,recorded_effects=dict(knowledge_changed=saved['knowledge_changed'],labels_changed=saved.get('labels_changed',False),aliases_changed=saved.get('aliases_changed',False)));return out
   except (ValueError,TypeError,KeyError,StopIteration,RecursionError,UnicodeError,PlatformError):
    if out['input_status']=='unsupported':out['input_status']='unavailable'
    out.update(result_state='unavailable',reason='STAGE_INTEGRITY',dispositions=[],recorded_effects=None,parent_assessment_job_id=None,parent_plan_job_id=None,parent_assessment_state='unavailable');return out
