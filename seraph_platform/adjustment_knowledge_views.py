"""Bounded read-only knowledge-candidate history; original effects are not edit authority."""
import re
from .core import text,PlatformError
from .models import strict_json
from .adjustment_stage_views import AdjustmentStageViews
from .adjustment_views import META
from .adjustment_knowledge_tasks import AdjustmentKnowledgeTasks,KIND,bound,SUPPORTED_RECIPES,SCHEMA,MIXED_SCHEMA
from .queue import JobQueue


class AdjustmentKnowledgeViews:
 def __init__(self,store):self.store=store
 def get(self,session,scope_id,job_id):
  key=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read');row=AdjustmentStageViews(self.store)._load(scope_id,key,KIND)
   meta={k:row[k] for k in META.split(',') if k!='completion_digest'}
   if meta['error_code'] is not None and not re.fullmatch('[A-Z0-9_]{1,80}',meta['error_code']):meta['error_code']='UNKNOWN_TASK_ERROR'
   meta.update(format=None,stored_result_present=bool(row['present']))
   out=dict(schema='seraph.adjustment-knowledge-detail/1',task=meta,parent_assessment_job_id=None,parent_reference_verified=False,input_status='unsupported',result_state='unsupported',reason='FORMAT_UNSUPPORTED',recorded_state=None,items=[],recorded_effects=None,read_only=True,knowledge_changed=False,model_called=False,automatic_write_authorized=False,complete_graph_proven=False,verification_completion_proven=False,acceptance_changed=False)
   if row['budget_exceeded']:out.update(input_status='unavailable',result_state='unavailable',reason='RECORD_BUDGET');return out
   try:
    p=strict_json(row['payload_json']) if row['payload_json'] else None
    if not isinstance(p,dict) or p.get('schema') not in SUPPORTED_RECIPES:return out
    if p['schema']==MIXED_SCHEMA:out.update(schema='seraph.adjustment-knowledge-detail/2',entity_items=[])
    meta['format']=p['schema']
    if set(p)!={'schema','recipe_digest','assessment_job_id','assessment_digest','expected_digest','protection_digest'} or p['recipe_digest']!=SUPPORTED_RECIPES[p['schema']]:raise ValueError()
    job=dict(row,payload=p,input_versions=strict_json(row['input_versions_json']))
    if not bound(job):raise ValueError()
    parent=text(p['assessment_job_id'],'assessment_job_id')
    try:out['input_status']='current' if JobQueue(self.store)._input_current(scope_id,KIND,p,job['input_versions']) else 'stale'
    except PlatformError:out['input_status']='unavailable'
    out.update(parent_assessment_job_id=parent,result_state='not_saved',reason=None)
    if not row['present']:return out
    if row['state']!='succeeded':raise ValueError()
    saved=AdjustmentKnowledgeTasks(self.store).get(session,scope_id,key)['result']
    if p['schema']==MIXED_SCHEMA:
     effects={k:saved[k] for k in ('knowledge_changed','independent_review_required','confidence_transferred','acceptance_changed','model_called','entity_metadata_changed','entity_revisions_changed','labels_changed','aliases_changed','candidate_revisions_created')}
     out.update(result_state='available',parent_reference_verified=True,recorded_state=saved['state'],items=saved['candidate_items'],entity_items=saved['entity_items'],recorded_effects=dict(effects,candidate_creation_only=False))
    else:
     out.update(result_state='available',parent_reference_verified=True,recorded_state=saved['state'],items=saved['items'],recorded_effects={k:saved[k] for k in ('knowledge_changed','candidate_creation_only','independent_review_required','confidence_transferred','acceptance_changed','model_called')})
   except (PlatformError,ValueError,TypeError,KeyError,RecursionError,UnicodeError):
    if out['input_status']=='unsupported':out['input_status']='unavailable'
    if 'entity_items' in out:out['entity_items']=[]
    out.update(result_state='unavailable',reason='STAGE_INTEGRITY',parent_assessment_job_id=None,parent_reference_verified=False,recorded_state=None,items=[],recorded_effects=None)
   return out


 def children(self,session,scope_id,*,parent_assessment_job_id,after=None,limit=25):
  from .core import fail
  from .adjustment_links import knowledge_statement
  parent=text(parent_assessment_job_id,'parent_assessment_job_id');after=text(after,'after') if after is not None else ''
  if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','List 1 to 100 stored knowledge-candidate references.')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   if not self.store.db.execute("SELECT 1 FROM jobs WHERE scope_id=? AND id=? AND kind='knowledge.adjust-assess'",(scope_id,parent)).fetchone():fail('NOT_FOUND','Parent assessment is unavailable in this scope.')
   rows=self.store.db.execute(knowledge_statement(),(scope_id,parent,after,limit+1)).fetchall();items=[]
   for row in rows[:limit]:
    meta={k:row[k] for k in META.split(',') if k!='completion_digest'}
    if meta['error_code'] is not None and not re.fullmatch('[A-Z0-9_]{1,80}',meta['error_code']):meta['error_code']='UNKNOWN_TASK_ERROR'
    meta.update(format=row['format_name'] if row['format_name'] in SUPPORTED_RECIPES else None,stored_result_present=bool(row['present']));items.append(meta)
   return dict(schema='seraph.adjustment-knowledge-children/1',scope_id=scope_id,parent_assessment_job_id=parent,items=items,has_more=len(rows)>limit,next_after=rows[limit-1]['id'] if len(rows)>limit else None,ordering='id_ascending',relation='stored_parent_reference',relation_verified=False,current_inputs_checked=False,complete_graph_proven=False,coverage='bounded_valid_json_text_references',excluded_payloads='oversized_invalid_or_nontext_references',read_only=True,automatic_write_authorized=False)
