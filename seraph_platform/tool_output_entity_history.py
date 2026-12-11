"""Entity task history proves original effects, never current eligibility."""
from copy import deepcopy
NAME='adjustment_entity_get'


def schema(obj,meta,result):
 key={'type':'string','minLength':1};false={'type':'boolean','enum':[False]};boolean={'type':'boolean'}
 nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 meta=deepcopy(meta);meta['properties']['kind']={'type':'string','enum':['knowledge.adjust-entity']};meta['properties']['format']=nullable({'type':'string','enum':['seraph.adjustment-entity-task/1','seraph.adjustment-entity-task/2']})
 return obj(dict(schema={'type':'string','enum':['seraph.entity-change-detail/1']},task=meta,parent_assessment_job_id=nullable(key),parent_reference_verified=boolean,input_status={'type':'string','enum':['current','stale','unavailable','unsupported']},result_state={'type':'string','enum':['available','not_saved','unavailable','unsupported']},reason=nullable({'type':'string','enum':['FORMAT_UNSUPPORTED','RECORD_BUDGET','STAGE_INTEGRITY']}),items=deepcopy(result['properties']['items']),recorded_knowledge_changed=nullable(boolean),read_only={'type':'boolean','enum':[True]},knowledge_changed=false,model_called=false,automatic_write_authorized=false,complete_graph_proven=false))


def consistent(value,args):
 if args is not None and (value['task']['scope_id']!=args['scope_id'].strip() or value['task']['id']!=args['job_id'].strip()):return False
 state=value['result_state'];parent=value['parent_assessment_job_id'];items=value['items'];changed=value['recorded_knowledge_changed']
 if state=='available':
  if value['task']['state']!='succeeded' or not value['task']['stored_result_present'] or not value['parent_reference_verified'] or parent is None or value['reason'] is not None or value['input_status']=='unsupported':return False
  ids=[i['target']['id'] for i in items]
  return len(ids)==len(set(ids)) and changed==any(i['changed'] for i in items) and all(i['revision'] in (i['target']['revision']+1,i['target']['revision']+2) if i['changed'] else i['revision']==i['target']['revision'] for i in items)
 if items or changed is not None or value['parent_reference_verified']:return False
 if state=='not_saved':return parent is not None and value['reason'] is None and not value['task']['stored_result_present'] and value['input_status']!='unsupported'
 if parent is not None:return False
 return value['reason'] in ('STAGE_INTEGRITY','RECORD_BUDGET') if state=='unavailable' else value['reason']=='FORMAT_UNSUPPORTED' and value['input_status']=='unsupported'


LIST_NAME='adjustment_entity_children_list'

def list_schema(obj,meta):
 key={'type':'string','minLength':1};false={'type':'boolean','enum':[False]};const=lambda v:{'type':'string','enum':[v]}
 return obj(dict(schema=const('seraph.entity-change-children/1'),scope_id=key,parent_assessment_job_id=key,items={'type':'array','maxItems':100,'items':deepcopy(meta)},has_more={'type':'boolean'},next_after={'anyOf':[{'type':'null'},key]},ordering=const('id_ascending'),relation=const('stored_parent_reference'),relation_verified=false,current_inputs_checked=false,complete_graph_proven=false,coverage=const('bounded_valid_json_text_references'),excluded_payloads=const('oversized_invalid_or_nontext_references'),read_only={'type':'boolean','enum':[True]},automatic_write_authorized=false))

def list_consistent(value,args):
 ids=[r['id'] for r in value['items']]
 if ids!=sorted(set(ids)) or any(r['scope_id']!=value['scope_id'] for r in value['items']) or value['has_more']!=(value['next_after'] is not None):return False
 if value['has_more'] and (not ids or value['next_after']!=ids[-1]):return False
 if args is not None:
  limit=args.get('limit',25)
  if value['scope_id']!=args['scope_id'].strip() or value['parent_assessment_job_id']!=args['parent_assessment_job_id'].strip() or len(ids)>limit or value['has_more'] and len(ids)!=limit:return False
  if any(key<=(args.get('after') or '').strip() for key in ids):return False
 return True
