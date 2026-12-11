"""History exposes independently recorded effects, never current permission."""
from copy import deepcopy
from .tool_output_adjustment_composite import WRITE,consistent as result_consistent
NAME='adjustment_composite_get'


def schema(obj,meta,result):
 key={'type':'string','minLength':1};false={'type':'boolean','enum':[False]};boolean={'type':'boolean'}
 nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 meta=deepcopy(meta);meta['properties']['kind']={'type':'string','enum':['knowledge.adjust-composite']};meta['properties']['format']=nullable({'type':'string','enum':['seraph.adjustment-composite-task/1']})
 return obj(dict(schema={'type':'string','enum':['seraph.adjustment-composite-detail/1']},task=meta,parent_assessment_job_id=nullable(key),parent_reference_verified=boolean,input_status={'type':'string','enum':['current','stale','unavailable','unsupported']},result_state={'type':'string','enum':['available','not_saved','unavailable','unsupported']},reason=nullable({'type':'string','enum':['FORMAT_UNSUPPORTED','RECORD_BUDGET','STAGE_INTEGRITY']}),recorded_state=nullable({'type':'string','enum':['completed','held']}),items=deepcopy(result['properties']['items']),recorded_effects=nullable(obj({k:boolean for k in ('knowledge_changed','labels_changed','aliases_changed')})),read_only={'type':'boolean','enum':[True]},knowledge_changed=false,model_called=false,automatic_write_authorized=false,complete_graph_proven=false))


def consistent(value,args):
 if args is not None and (value['task']['scope_id']!=args['scope_id'].strip() or value['task']['id']!=args['job_id'].strip()):return False
 state=value['result_state'];parent=value['parent_assessment_job_id'];items=value['items'];effects=value['recorded_effects']
 if state=='available':
  if value['task']['format']!='seraph.adjustment-composite-task/1' or value['task']['state']!='succeeded' or not value['task']['stored_result_present'] or not value['parent_reference_verified'] or parent is None or value['reason'] is not None or value['input_status']=='unsupported' or effects is None or value['recorded_state'] is None:return False
  return result_consistent(WRITE,dict(state=value['recorded_state'],items=items,**effects),None)
 if items or effects is not None or value['recorded_state'] is not None or value['parent_reference_verified']:return False
 if state=='not_saved':return parent is not None and value['reason'] is None and not value['task']['stored_result_present'] and value['input_status']!='unsupported'
 if parent is not None:return False
 return value['reason'] in ('STAGE_INTEGRITY','RECORD_BUDGET') if state=='unavailable' else value['reason']=='FORMAT_UNSUPPORTED' and value['input_status']=='unsupported'


LIST_NAME='adjustment_composite_children_list'


def list_schema(obj,meta):
 from .tool_output_entity_history import list_schema as metadata_list_schema
 value=metadata_list_schema(obj,meta)
 value['properties']['schema']={'type':'string','enum':['seraph.adjustment-composite-children/1']}
 return value


from .tool_output_entity_history import list_consistent
