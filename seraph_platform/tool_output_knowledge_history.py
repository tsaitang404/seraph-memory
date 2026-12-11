"""History exposes independently recorded effects, never current permission."""
from copy import deepcopy
from .tool_output_adjustment_knowledge import WRITE,consistent as result_consistent
NAME='adjustment_knowledge_get'


def schema(obj,meta,result):
 key={'type':'string','minLength':1};false={'type':'boolean','enum':[False]};boolean={'type':'boolean'}
 nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 meta=deepcopy(meta);meta['properties']['kind']={'type':'string','enum':['knowledge.adjust-revision']};meta['properties']['format']=nullable({'type':'string','enum':['seraph.adjustment-knowledge-task/1']})
 old=obj(dict(schema={'type':'string','enum':['seraph.adjustment-knowledge-detail/1']},task=meta,parent_assessment_job_id=nullable(key),parent_reference_verified=boolean,input_status={'type':'string','enum':['current','stale','unavailable','unsupported']},result_state={'type':'string','enum':['available','not_saved','unavailable','unsupported']},reason=nullable({'type':'string','enum':['FORMAT_UNSUPPORTED','RECORD_BUDGET','STAGE_INTEGRITY']}),recorded_state=nullable({'type':'string','enum':['candidates_created','held','no_change']}),items=deepcopy(result['properties']['items']),recorded_effects=nullable(obj({k:boolean for k in ('knowledge_changed','candidate_creation_only','independent_review_required','confidence_transferred','acceptance_changed','model_called')})),read_only={'type':'boolean','enum':[True]},knowledge_changed=false,model_called=false,automatic_write_authorized=false,complete_graph_proven=false,verification_completion_proven=false,acceptance_changed=false))

 mixed=deepcopy(old);props=mixed['properties']
 props['schema']={'type':'string','enum':['seraph.adjustment-knowledge-detail/2']}
 props['task']['properties']['format']={'type':'string','enum':['seraph.adjustment-knowledge-task/2']}
 props['recorded_state']=nullable({'type':'string','enum':['completed','held']})
 from .tool_output_adjustment_composite import schemas,WRITE as ENTITY_WRITE
 props['entity_items']=deepcopy(schemas(obj)[ENTITY_WRITE]['properties']['items']);mixed['required'].append('entity_items')
 fields=('knowledge_changed','candidate_creation_only','independent_review_required','confidence_transferred','acceptance_changed','model_called','entity_metadata_changed','entity_revisions_changed','labels_changed','aliases_changed','candidate_revisions_created')
 props['recorded_effects']=nullable(obj({k:boolean for k in fields}))
 return {'type':'object','anyOf':[old,mixed]}


def consistent(value,args):
 if args is not None and (value['task']['scope_id']!=args['scope_id'].strip() or value['task']['id']!=args['job_id'].strip()):return False
 mixed=value['schema']=='seraph.adjustment-knowledge-detail/2'
 state=value['result_state'];parent=value['parent_assessment_job_id'];items=value['items'];effects=value['recorded_effects']
 if state=='available':
  if value['task']['format']!=('seraph.adjustment-knowledge-task/2' if mixed else 'seraph.adjustment-knowledge-task/1') or value['task']['state']!='succeeded' or not value['task']['stored_result_present'] or not value['parent_reference_verified'] or parent is None or value['reason'] is not None or value['input_status']=='unsupported' or effects is None or value['recorded_state'] is None:return False
  if effects['candidate_creation_only'] is not (not mixed) or effects['independent_review_required'] is not True or any(effects[k] for k in ('confidence_transferred','acceptance_changed','model_called')):return False
  if mixed:
   from .adjustment_mixed import validate_result
   from .core import PlatformError
   root={k:v for k,v in effects.items() if k!='candidate_creation_only'}
   root.update(schema='seraph.adjustment-mixed-result/1',scope_id=value['task']['scope_id'],assessment_job_id=parent,input_digest='0'*64,state=value['recorded_state'],entity_items=value['entity_items'],candidate_items=items)
   try:validate_result(root,None)
   except (PlatformError,TypeError,ValueError,KeyError):return False
   return True
  return result_consistent(WRITE,dict(state=value['recorded_state'],items=items,**effects),None)
 if mixed and value['entity_items']:return False
 if items or effects is not None or value['recorded_state'] is not None or value['parent_reference_verified']:return False
 if state=='not_saved':return parent is not None and value['reason'] is None and not value['task']['stored_result_present'] and value['input_status']!='unsupported'
 if parent is not None:return False
 return value['reason'] in ('STAGE_INTEGRITY','RECORD_BUDGET') if state=='unavailable' else value['reason']=='FORMAT_UNSUPPORTED' and value['input_status']=='unsupported'


LIST_NAME='adjustment_knowledge_children_list'

def list_schema(obj,meta):
 from .tool_output_entity_history import list_schema as metadata_list_schema
 meta=deepcopy(meta);meta['properties']['kind']={'type':'string','enum':['knowledge.adjust-revision']};meta['properties']['format']={'anyOf':[{'type':'null'},{'type':'string','enum':['seraph.adjustment-knowledge-task/1','seraph.adjustment-knowledge-task/2']}]}
 value=metadata_list_schema(obj,meta)
 value['properties']['schema']={'type':'string','enum':['seraph.adjustment-knowledge-children/1']}
 return value

from .tool_output_entity_history import list_consistent
