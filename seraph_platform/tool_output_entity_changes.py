"""Closed native high-impact metadata preview and atomic result contracts."""
READ='adjustment_entity_preview'
WRITE='adjustment_entity_apply'
REASONS=('ACTION_WORKFLOW_REQUIRED','ACTION_DISABLED','THRESHOLD_ORDER','SEMANTIC_REVIEW_REQUIRED','MANUAL_LOCK','IDENTITY_REVIEW_REQUIRED','METADATA_INVENTORY_UNAVAILABLE','METADATA_CONFLICT','EXACT_NATIVE_FACT_REQUIRED','VERIFIED_ORIGINAL_FACT_REQUIRED')


def schemas(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};false={'type':'boolean','enum':[False]};boolean={'type':'boolean'}
 const=lambda v:{'type':'string','enum':[v]}
 nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 target=obj(dict(kind={'type':'string','enum':['entity','assertion']},id=key,revision=rev))
 support=obj(dict(field={'type':'string','enum':['name','type_key']},assertion_id=key,assertion_revision=rev,review_revision=rev))
 item=obj(dict(change_index={'type':'integer','minimum':0,'maximum':19},target=target,state={'type':'string','enum':['supported','held','no_change']},reason=nullable({'type':'string','enum':list(REASONS)}),supports={'type':'array','maxItems':2,'items':support}))
 common=dict(scope_id=key,assessment_job_id=key,input_digest={'type':'string','pattern':'^[a-f0-9]{64}$'})
 preview=obj(dict(common,schema={'type':'string','enum':['seraph.entity-change-preview/1','seraph.entity-change-preview/2']},state={'type':'string','enum':['ready','held']},items={'type':'array','maxItems':20,'items':item},read_only={'type':'boolean','enum':[True]},knowledge_changed=false,automatic_write_authorized=false))
 entity_target=obj(dict(kind=const('entity'),id=key,revision=rev))
 result=obj(dict(common,schema={'type':'string','enum':['seraph.entity-change-result/1','seraph.entity-change-result/2']},state={'type':'string','enum':['completed','held']},items={'type':'array','maxItems':20,'items':obj(dict(target=entity_target,revision=rev,changed=boolean))},knowledge_changed=boolean,model_called=false))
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
   supported=item['state']=='supported';supports=item['supports'];fields=[s['field'] for s in supports]
   if (item['state']=='held')!=(item['reason'] is not None) or (not supported and supports):return False
   if value['schema'].endswith('/1') and item['state']=='no_change':return False
   if supported and (item['target']['kind']!='entity' or not supports or len(fields)!=len(set(fields))):return False
  return value['state']!='ready' or all(i['state'] in ('supported','no_change') for i in items)
 if value['state']=='held':return not items and not value['knowledge_changed']
 if value['knowledge_changed']!=any(i['changed'] for i in items):return False
 return all(i['revision'] in (i['target']['revision']+1,i['target']['revision']+2) if i['changed'] else i['revision']==i['target']['revision'] for i in items)
