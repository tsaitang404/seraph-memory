"""Closed advisory observations, not edits, approvals, confidence or model text."""
NAME='adjustment_assessment_get'
EXECUTION_NAME='adjustment_execution_get'
LIST_NAME='adjustment_children_list'


def schemas(obj):
 key={'type':'string','minLength':1};count={'type':'integer','minimum':0};boolean={'type':'boolean'}
 const=lambda value:{'type':'boolean','enum':[value]}
 nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 meta=obj(dict(id=key,scope_id=key,kind={'type':'string','enum':['knowledge.adjust-assess']},state={'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']},attempts=count,max_attempts={'type':'integer','minimum':1,'maximum':100},fencing_token=count,run_after={'type':'number'},lease_until=nullable({'type':'number'}),error_code=nullable({'type':'string'}),created_at={'type':'number'},updated_at={'type':'number'},format=nullable({'type':'string','enum':['seraph.adjustment-assessment-task/1','seraph.adjustment-assessment-task/2']}),stored_result_present=boolean))
 observation=obj(dict(change_index=count,verdict={'type':'string','enum':['supported','unsupported','uncertain']},meaning={'type':'string','enum':['equivalent','changed','uncertain']},evidence_count={'type':'integer','minimum':0,'maximum':10}))
 result={NAME:obj(dict(schema={'type':'string','enum':['seraph.adjustment-assessment-detail/1']},task=meta,parent_plan_job_id=nullable(key),input_status={'type':'string','enum':['current','stale','unavailable','unsupported']},result_state={'type':'string','enum':['available','not_saved','suppressed','unavailable','unsupported']},reason=nullable({'type':'string','enum':['FORMAT_UNSUPPORTED','RECORD_BUDGET','SOURCE_STOPPED','PARENT_PLAN_UNAVAILABLE','STAGE_INTEGRITY']}),observations={'type':'array','maxItems':50,'items':observation},read_only=const(True),model_called=const(False),knowledge_changed=const(False),automatic_write_authorized=const(False)))}
 from copy import deepcopy
 from .tool_output_adjustment_execution import REASONS
 execution_meta=deepcopy(meta);execution_meta['properties']['kind']['enum']=['knowledge.adjust-execute'];execution_meta['properties']['format']['anyOf'][1]['enum']=['seraph.adjustment-execution-task/'+str(i) for i in range(1,5)]
 target=obj(dict(kind={'type':'string','enum':['entity','assertion']},id=key,revision={'type':'integer','minimum':1}))
 disposition=obj(dict(change_index={'type':'integer','minimum':0,'maximum':19},target=target,action={'type':'string','enum':['applied','held','no_change']},reason=nullable({'type':'string','enum':list(REASONS)}),written_revision=nullable({'type':'integer','minimum':2}),tags_added_count={'type':'integer','minimum':0,'maximum':32},aliases_added_count={'type':'integer','minimum':0,'maximum':32}))
 result[EXECUTION_NAME]=obj(dict(schema={'type':'string','enum':['seraph.adjustment-execution-detail/1']},task=execution_meta,parent_assessment_job_id=nullable(key),parent_plan_job_id=nullable(key),parent_assessment_state={'type':'string','enum':['available','not_saved','suppressed','unavailable','unsupported']},input_status={'type':'string','enum':['current','stale','unavailable','unsupported']},result_state={'type':'string','enum':['available','not_saved','unavailable','unsupported']},reason=nullable({'type':'string','enum':['FORMAT_UNSUPPORTED','RECORD_BUDGET','STAGE_INTEGRITY']}),dispositions={'type':'array','maxItems':20,'items':disposition},recorded_effects=nullable(obj(dict(knowledge_changed=boolean,labels_changed=boolean,aliases_changed=boolean))),read_only=const(True),model_called=const(False),knowledge_changed=const(False),automatic_write_authorized=const(False)))
 result[LIST_NAME]=obj(dict(schema={'type':'string','enum':['seraph.adjustment-children/1']},scope_id=key,parent_kind={'type':'string','enum':['plan','assessment']},parent_job_id=key,child_phase={'type':'string','enum':['assessment','execution']},items={'type':'array','maxItems':100,'items':{'anyOf':[deepcopy(meta),deepcopy(execution_meta)]}},has_more=boolean,next_after=nullable(key),ordering={'type':'string','enum':['id_ascending']},relation={'type':'string','enum':['stored_parent_reference']},relation_verified=const(False),current_inputs_checked=const(False),complete_graph_proven=const(False),coverage={'type':'string','enum':['bounded_valid_json_text_references']},excluded_payloads={'type':'string','enum':['oversized_invalid_or_nontext_references']},read_only=const(True),automatic_write_authorized=const(False)))
 return result


def consistent(value,arguments):
 if arguments is not None and (value['task']['id']!=arguments['job_id'].strip() or value['task']['scope_id']!=arguments['scope_id'].strip()):return False
 state=value['result_state'];items=value['observations'];parent=value['parent_plan_job_id']
 if state=='available':
  return (value['task']['state']=='succeeded' and value['task']['stored_result_present'] and parent is not None and value['reason'] is None and value['input_status']!='unsupported'
   and [i['change_index'] for i in items]==list(range(len(items))) and all(i['verdict']!='supported' or i['evidence_count']>0 for i in items))
 if items:return False
 if state=='not_saved':return parent is not None and value['reason'] is None and not value['task']['stored_result_present'] and value['input_status']!='unsupported'
 if state=='unsupported':return parent is None and value['reason']=='FORMAT_UNSUPPORTED' and value['input_status']=='unsupported'
 if state=='suppressed':return parent is None and value['reason']=='SOURCE_STOPPED' and value['input_status']=='unavailable'
 return value['reason'] in ('RECORD_BUDGET','PARENT_PLAN_UNAVAILABLE','STAGE_INTEGRITY')


def execution_consistent(value,arguments):
 if arguments is not None and (value['task']['id']!=arguments['job_id'].strip() or value['task']['scope_id']!=arguments['scope_id'].strip()):return False
 if value['parent_assessment_state']=='available' and (value['parent_assessment_job_id'] is None or value['parent_plan_job_id'] is None):return False
 if value['parent_plan_job_id'] is not None and value['parent_assessment_state']!='available':return False
 state=value['result_state'];items=value['dispositions'];effects=value['recorded_effects']
 if state=='available':
  if value['task']['state']!='succeeded' or not value['task']['stored_result_present'] or value['parent_assessment_job_id'] is None or effects is None or value['reason'] is not None or value['input_status']=='unsupported':return False
  if [i['change_index'] for i in items]!=list(range(len(items))):return False
  for i in items:
   changed=i['written_revision'] is not None or i['tags_added_count']>0 or i['aliases_added_count']>0
   if i['action']=='applied':
    if not changed or i['target']['kind']!='entity' or i['reason'] is not None:return False
    if i['written_revision'] is not None and i['written_revision']!=i['target']['revision']+1:return False
   elif changed or (i['action']=='held')!=(i['reason'] is not None):return False
  return effects==dict(knowledge_changed=any(i['written_revision'] is not None for i in items),labels_changed=any(i['tags_added_count']>0 for i in items),aliases_changed=any(i['aliases_added_count']>0 for i in items))
 if items or effects is not None:return False
 if state=='not_saved':return value['parent_assessment_job_id'] is not None and not value['task']['stored_result_present'] and value['reason'] is None and value['input_status']!='unsupported'
 if state=='unsupported':return value['parent_assessment_job_id'] is None and value['reason']=='FORMAT_UNSUPPORTED' and value['input_status']=='unsupported'
 return value['reason'] in ('RECORD_BUDGET','STAGE_INTEGRITY')


def children_consistent(value,arguments):
 rows=value['items'];kind,phase={'plan':('knowledge.adjust-assess','assessment'),'assessment':('knowledge.adjust-execute','execution')}[value['parent_kind']]
 if value['child_phase']!=phase or any(r['scope_id']!=value['scope_id'] or r['kind']!=kind for r in rows):return False
 ids=[r['id'] for r in rows]
 if ids!=sorted(set(ids)) or value['has_more']!=(value['next_after'] is not None):return False
 if value['has_more'] and (not ids or value['next_after']!=ids[-1]):return False
 if arguments is None:return True
 if value['scope_id']!=arguments['scope_id'].strip() or value['parent_kind']!=arguments['parent_kind'] or value['parent_job_id']!=arguments['parent_job_id'].strip():return False
 limit=arguments.get('limit',25)
 return len(rows)<=limit and (not value['has_more'] or len(rows)==limit) and all(k>(arguments.get('after') or '').strip() for k in ids)
