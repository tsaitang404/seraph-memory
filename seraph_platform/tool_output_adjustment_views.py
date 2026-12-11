"""Closed adjustment history packets remain proposals, never action authorization."""
from copy import deepcopy
from .core import digest
from .adjustment_views import STATES,FORMATS
from .adjustment_proposals import ENTITY_FIELDS,ASSERTION_FIELDS,HIGH_ENTITY,_field_value
NAMES=frozenset({'adjustment_task_list','adjustment_task_get'})


def schemas(obj,json_defs):
 key={'type':'string','minLength':1};count={'type':'integer','minimum':0};rev={'type':'integer','minimum':1};sha={'type':'string','pattern':'^[0-9a-f]{64}$'}
 true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]};null={'type':'null'}
 nullable=lambda value:{'anyOf':[null,value]};const=lambda value:{'type':'string','enum':[value]}
 target=obj({'kind':{'type':'string','enum':['entity','assertion']},'id':key,'revision':rev})
 meta=obj({'id':key,'scope_id':key,'kind':const('knowledge.adjust-plan'),'state':{'type':'string','enum':list(STATES)},'attempts':count,'max_attempts':{'type':'integer','minimum':1,'maximum':100},'fencing_token':count,'run_after':{'type':'number'},'lease_until':nullable({'type':'number'}),'error_code':nullable({'type':'string'}),'created_at':{'type':'number'},'updated_at':{'type':'number'},'format':nullable({'type':'string','enum':list(FORMATS)}),'stored_result_present':{'type':'boolean'}})
 patch=obj({field:{'$ref':'#/$defs/jsonValue'} for field in ENTITY_FIELDS|ASSERTION_FIELDS},optional=ENTITY_FIELDS|ASSERTION_FIELDS)
 change=obj({'target':target,'patch':patch,'evidence_ids':{'type':'array','maxItems':10,'items':key},'reason':{'type':'string','minLength':1,'maxLength':1500},'confidence_hint':{'type':'number','minimum':0,'maximum':1},'state':{'type':'string','enum':['no_change','low_impact_proposal','high_impact_proposal']},'requires_semantic_check':{'type':'boolean'},'automatic_write_authorized':false})
 proposal=obj({'schema':const('seraph.adjustment-proposal/1'),'changes':{'type':'array','maxItems':50,'items':change},'snapshot_digest':sha,'proposal_only':true,'knowledge_changed':false,'model_confidence_is_authority':false})
 skill=obj({'skill_id':key,'revision':count,'release_version':key,'content_digest':sha})
 plan=obj({'schema':const('seraph.adjustment-plan/2'),'scope_id':key,'model_revision':rev,'input_digest':sha,'proposal':proposal,'skill':skill,'request_digest':sha,'proposal_only':true,'knowledge_changed':false,'model_called':true,'commit_time_recheck_required':true})
 evidence=obj({'evidence_id':sha,'source_id':key,'source_revision':rev,'start':count,'end':rev,'source_digest':sha,'quote_sha256':sha})
 listing=obj({'schema':const('seraph.adjustment-task-list/1'),'items':{'type':'array','maxItems':100,'items':meta},'has_more':{'type':'boolean'},'next_after':nullable(key),'ordering':const('id_ascending'),'current_inputs_checked':false,'read_only':true,'automatic_write_authorized':false})
 detail=obj({'schema':const('seraph.adjustment-task-detail/1'),'task':meta,'current_inputs':obj({'state':{'type':'string','enum':['current','stale','unavailable','unsupported']},'reason':nullable({'type':'string','enum':['FORMAT_UNSUPPORTED','INPUTS_CHANGED','INPUT_STATUS_UNAVAILABLE']})}),'plan_state':{'type':'string','enum':['available','not_saved','suppressed','unavailable','unsupported']},'detail_reason':nullable({'type':'string','enum':['FORMAT_UNSUPPORTED','SOURCE_STOPPED','SOURCE_CONTEXT_UNAVAILABLE','PLAN_INTEGRITY','RECORD_BUDGET']}),'targets':{'type':'array','maxItems':20,'items':target},'evidence':{'type':'array','maxItems':10,'items':evidence},'plan':nullable(plan),'plan_digest':nullable(sha),'read_only':true,'proposal_only':true,'automatic_write_authorized':false})
 detail['$defs']=deepcopy(json_defs)
 return {'adjustment_task_list':listing,'adjustment_task_get':detail}


def consistent(name,value,arguments):
 if name=='adjustment_task_list':
  rows=value['items'];ids=[r['id'] for r in rows]
  if ids!=sorted(set(ids)) or value['has_more']!=(value['next_after'] is not None):return False
  if value['has_more'] and (not ids or value['next_after']!=ids[-1]):return False
  if arguments is not None:
   if len(rows)>arguments.get('limit',25) or any(r['scope_id']!=arguments['scope_id'] or r['id']<=(arguments.get('after') or '').strip() or (arguments.get('state') is not None and r['state']!=arguments['state']) for r in rows):return False
  return True
 task=value['task'];plan=value['plan'];state=value['plan_state'];current=value['current_inputs']
 if arguments is not None and (task['id']!=arguments['job_id'].strip() or task['scope_id']!=arguments['scope_id']):return False
 if (current['state']=='current')!=(current['reason'] is None):return False
 if (state=='available')!=(plan is not None):return False
 if state!='available':return value['plan_digest'] is None and not value['evidence'] and (value['detail_reason'] is None if state=='not_saved' else value['detail_reason'] is not None)
 if value['detail_reason'] is not None or task['state']!='succeeded' or not task['stored_result_present'] or digest(plan)!=value['plan_digest'] or plan['scope_id']!=task['scope_id']:return False
 entities={t['id'] for t in value['targets'] if t['kind']=='entity'}
 targets={(t['kind'],t['id'],t['revision']) for t in value['targets']};refs={e['evidence_id'] for e in value['evidence']};seen=set()
 if len(targets)!=len(value['targets']) or len(refs)!=len(value['evidence']) or any(e['start']>=e['end'] for e in value['evidence']):return False
 for change in plan['proposal']['changes']:
  target=change['target'];identity=(target['kind'],target['id'],target['revision']);patch=change['patch'];allowed=ENTITY_FIELDS if target['kind']=='entity' else ASSERTION_FIELDS
  if identity not in targets or identity in seen or set(patch)-allowed or len(set(change['evidence_ids']))!=len(change['evidence_ids']) or not set(change['evidence_ids'])<=refs:return False
  seen.add(identity)
  high=bool(set(patch)&HIGH_ENTITY) if target['kind']=='entity' else bool(patch)
  expected='no_change' if not patch else ('high_impact_proposal' if high else 'low_impact_proposal')
  if change['state']!=expected or change['requires_semantic_check']!=bool(patch) or (patch and not change['evidence_ids']):return False
  for field,item in patch.items():
   if field in ('add_aliases','add_tags','split_into_ids'):
    if not isinstance(item,list) or not item or any(not isinstance(i,str) or not i.strip() for i in item) or len(set(item))!=len(item):return False
    if field=='split_into_ids' and (not 2<=len(item)<=20 or len(patch)!=1 or any(i not in entities or i==target['id'] for i in item)):return False
   elif field=='merge_into_id':
    if not isinstance(item,str) or item not in entities or item==target['id'] or len(patch)!=1:return False
   elif not _field_value(field,item):return False
   elif field in ('subject_id','object_entity_id') and item not in entities:return False
 return True
