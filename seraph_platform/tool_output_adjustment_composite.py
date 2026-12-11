"""Closed atomic composite contracts; observations never grant write authority."""
from .tool_output_adjustment_execution import REASONS as LOW_REASONS
from .tool_output_entity_changes import REASONS as HIGH_REASONS
READ='adjustment_composite_preview'
WRITE='adjustment_composite_apply'


def schemas(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};boolean={'type':'boolean'};false={'type':'boolean','enum':[False]}
 const=lambda v:{'type':'string','enum':[v]}
 target=obj(dict(kind={'type':'string','enum':['entity','assertion']},id=key,revision=rev))
 reasons=sorted(set(LOW_REASONS)|set(HIGH_REASONS))
 decision=obj(dict(change_index={'type':'integer','minimum':0,'maximum':19},target=target,state={'type':'string','enum':['ready','held','no_change']},reason={'anyOf':[{'type':'null'},{'type':'string','enum':reasons}]},metadata_state={'type':'string','enum':['supported','held','no_change']},low_impact_action={'type':'string','enum':['apply','held','no_change']}))
 common=dict(scope_id=key,assessment_job_id=key,input_digest={'type':'string','pattern':'^[a-f0-9]{64}$'})
 preview=obj(dict(common,schema=const('seraph.adjustment-composite-preparation/1'),state={'type':'string','enum':['ready','held']},items={'type':'array','maxItems':20,'items':decision},read_only={'type':'boolean','enum':[True]},knowledge_changed=false,model_called=false,automatic_write_authorized=false,commit_time_recheck_required={'type':'boolean','enum':[True]}))
 part=obj(dict(previous_revision={'type':'integer','minimum':0},revision={'type':'integer','minimum':0},added_count={'type':'integer','minimum':0,'maximum':32},changed=boolean))
 item=obj(dict(target=obj(dict(kind=const('entity'),id=key,revision=rev)),revision=rev,changed=boolean,tag_change=part,alias_change=part),optional=('tag_change','alias_change'))
 result=obj(dict(common,schema=const('seraph.adjustment-composite-result/1'),state={'type':'string','enum':['completed','held']},items={'type':'array','maxItems':20,'items':item},knowledge_changed=boolean,labels_changed=boolean,aliases_changed=boolean,model_called=false))
 return {READ:preview,WRITE:result}


def consistent(name,value,arguments):
 if arguments is not None:
  if value['scope_id']!=arguments['scope_id'].strip() or value['assessment_job_id']!=arguments['assessment_job_id'].strip():return False
  if name==WRITE and value['input_digest']!=arguments['expected_digest']:return False
 items=value['items'];ids=[(i['target']['kind'],i['target']['id']) for i in items]
 if len(ids)!=len(set(ids)):return False
 if name==READ:
  if [i['change_index'] for i in items]!=list(range(len(items))):return False
  for item in items:
   held=item['metadata_state']=='held' or item['low_impact_action']=='held'
   unchanged=item['metadata_state']=='no_change' and item['low_impact_action']=='no_change'
   if item['state']!=('held' if held else 'no_change' if unchanged else 'ready') or (item['reason'] is not None)!=held:return False
   if item['state']=='ready' and item['target']['kind']!='entity':return False
  return value['state']!='ready' or not any(i['state']=='held' for i in items)
 if value['state']=='held':return not items and not any(value[k] for k in ('knowledge_changed','labels_changed','aliases_changed'))
 for item in items:
  if item['revision'] not in (item['target']['revision'],item['target']['revision']+1,item['target']['revision']+2) or item['changed']!=(item['revision']>item['target']['revision']):return False
  for key in ('tag_change','alias_change'):
   if key not in item:continue
   part=item[key]
   if part['changed']!=(part['added_count']>0) or part['revision']!=part['previous_revision']+int(part['changed']):return False
 return value['knowledge_changed']==any(i['changed'] for i in items) and value['labels_changed']==any(i.get('tag_change',{}).get('changed',False) for i in items) and value['aliases_changed']==any(i.get('alias_change',{}).get('changed',False) for i in items)
