"""Closed candidate-only knowledge adjustment contracts; no inherited approval."""
READ='adjustment_knowledge_preview'
WRITE='adjustment_knowledge_apply'
REASONS=('ACTION_WORKFLOW_REQUIRED','ACTION_DISABLED','THRESHOLD_ORDER','SEMANTIC_REVIEW_REQUIRED','MANUAL_LOCK','MANUAL_OR_ACCEPTANCE_HOLD','NATIVE_REVIEW_REQUIRED','NATIVE_ELIGIBILITY_REQUIRED','REVIEWED_ORIGINAL_EVIDENCE_REQUIRED','PROTECTED_CONTENT','IDENTITY_COLLISION','ENDPOINT_REVIEW_REQUIRED','IDENTITY_REVIEW_REQUIRED','CANDIDATE_BODY_REVIEW_REQUIRED','PLANNED_IDENTITY_COLLISION')


def legacy_schemas(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]}
 const=lambda v:{'type':'string','enum':[v]}
 target=obj(dict(kind={'type':'string','enum':['entity','assertion']},id=key,revision=rev))
 decision=obj(dict(change_index={'type':'integer','minimum':0,'maximum':19},target=target,state={'type':'string','enum':['ready_candidate','held','no_change']},reason={'anyOf':[{'type':'null'},{'type':'string','enum':list(REASONS)}]}))
 common=dict(scope_id=key,assessment_job_id=key,input_digest={'type':'string','pattern':'^[a-f0-9]{64}$'},candidate_creation_only=true,independent_review_required=true,acceptance_changed=false,model_called=false)
 preview=obj(dict(common,schema=const('seraph.adjustment-knowledge-preparation/1'),state={'type':'string','enum':['ready_candidate','held']},items={'type':'array','maxItems':20,'items':decision},read_only=true,knowledge_changed=false,automatic_write_authorized=false))
 item=obj(dict(target=obj(dict(kind=const('assertion'),id=key,revision=rev)),revision=rev,review_revision=rev,verification_job_id=key,review_status=const('needs_review'),confidence={'type':'null'},evidence_count={'type':'integer','minimum':1,'maximum':10}))
 result=obj(dict(common,schema=const('seraph.adjustment-knowledge-result/1'),state={'type':'string','enum':['candidates_created','held','no_change']},items={'type':'array','maxItems':20,'items':item},knowledge_changed={'type':'boolean'},confidence_transferred=false))
 return {READ:preview,WRITE:result}


def schemas(obj):
 from copy import deepcopy
 from .tool_output_adjustment_composite import schemas as entity_schemas,WRITE as ENTITY_WRITE
 from .tool_output_adjustment_execution import REASONS as LOW_REASONS
 from .tool_output_entity_changes import REASONS as HIGH_REASONS
 legacy=legacy_schemas(obj);entity=entity_schemas(obj)[ENTITY_WRITE]
 key={'type':'string','minLength':1};boolean={'type':'boolean'};false={'type':'boolean','enum':[False]};const=lambda v:{'type':'string','enum':[v]}
 common=dict(scope_id=key,assessment_job_id=key,input_digest={'type':'string','pattern':'^[a-f0-9]{64}$'})
 reasons=sorted(set(REASONS)|set(LOW_REASONS)|set(HIGH_REASONS)|{'METADATA_SUPPORT_REVISED'})
 decision=deepcopy(legacy[READ]['properties']['items']['items']);decision['properties']['state']={'type':'string','enum':['ready','held','no_change']};decision['properties']['reason']={'anyOf':[{'type':'null'},{'type':'string','enum':reasons}]}
 preview=obj(dict(common,schema=const('seraph.adjustment-mixed-preparation/1'),state={'type':'string','enum':['ready','held']},items={'type':'array','maxItems':20,'items':decision},read_only={'type':'boolean','enum':[True]},knowledge_changed=false,model_called=false,automatic_write_authorized=false))
 flags={k:boolean for k in ('entity_metadata_changed','entity_revisions_changed','labels_changed','aliases_changed','candidate_revisions_created','knowledge_changed')}
 result=obj(dict(common,schema=const('seraph.adjustment-mixed-result/1'),state={'type':'string','enum':['completed','held']},entity_items=deepcopy(entity['properties']['items']),candidate_items=deepcopy(legacy[WRITE]['properties']['items']),**flags,independent_review_required={'type':'boolean','enum':[True]},confidence_transferred=false,acceptance_changed=false,model_called=false))
 return {READ:{'type':'object','anyOf':[legacy[READ],preview]},WRITE:{'type':'object','anyOf':[legacy[WRITE],result]}}


def consistent(name,value,args):
 if value.get('schema')=='seraph.adjustment-mixed-result/1':
  from .adjustment_mixed import validate_result
  from .core import PlatformError
  try:validate_result(value,args)
  except (PlatformError,TypeError,ValueError,KeyError):return False
  return True
 mixed=value.get('schema')=='seraph.adjustment-mixed-preparation/1'
 if args is not None:
  if value['scope_id']!=args['scope_id'].strip() or value['assessment_job_id']!=args['assessment_job_id'].strip():return False
  if name==WRITE and value['input_digest']!=args['expected_digest']:return False
 items=value['items'];ids=[(i['target']['kind'],i['target']['id']) for i in items]
 if len(ids)!=len(set(ids)):return False
 if name==READ:
  if [i['change_index'] for i in items]!=list(range(len(items))):return False
  if any((i['state']=='held')!=(i['reason'] is not None) or not mixed and i['state']=='ready_candidate' and i['target']['kind']!='assertion' for i in items):return False
  return value['state']!=('ready' if mixed else 'ready_candidate') or not any(i['state']=='held' for i in items)
 if value['knowledge_changed']!=bool(items) or (value['state']=='candidates_created')!=bool(items):return False
 if value['state'] in ('held','no_change'):return not items
 jobs=[i['verification_job_id'] for i in items]
 return len(jobs)==len(set(jobs)) and all(i['revision']==i['target']['revision']+1 for i in items)
