"""Closed execution decisions and receipts; preview never grants edit authority."""
READ='adjustment_execution_preview'
WRITE='adjustment_execution_apply'
REASONS=('ADJUSTMENT_DISABLED','THRESHOLD_ORDER','MANUAL_LOCK','ACTION_WORKFLOW_REQUIRED','ACTION_DISABLED','SEMANTIC_SUPPORT_REQUIRED','MEANING_EQUIVALENCE_REQUIRED','NATIVE_REVIEW_REQUIRED','MANUAL_OR_ACCEPTANCE_HOLD','NATIVE_ELIGIBILITY_REQUIRED','CONFIDENCE_BELOW_THRESHOLD','REVIEWED_ORIGINAL_EVIDENCE_REQUIRED','TAG_CAPACITY_OR_FORMAT','ALIAS_CAPACITY_OR_FORMAT')


def schemas(obj):
 key={'type':'string','minLength':1};sha={'type':'string','pattern':'^[0-9a-f]{64}$'};false={'type':'boolean','enum':[False]}
 target=obj({'kind':{'type':'string','enum':['entity','assertion']},'id':key,'revision':{'type':'integer','minimum':1}})
 fields=dict(change_index={'type':'integer','minimum':0,'maximum':49},target=target,reason={'anyOf':[{'type':'null'},{'type':'string','enum':list(REASONS)}]},confidence={'anyOf':[{'type':'null'},{'type':'number','minimum':0,'maximum':1}]})
 tag_change=obj(dict(previous_revision={'type':'integer','minimum':0},revision={'type':'integer','minimum':0},added_count={'type':'integer','minimum':0,'maximum':32},changed={'type':'boolean'}))
 fields['tag_change']=tag_change
 fields['alias_change']=tag_change
 fields['description_change']={'type':'boolean'}
 before=obj(dict(fields,action={'type':'string','enum':['apply','held','no_change']}),optional=('tag_change','alias_change','description_change'))
 after=obj(dict(fields,action={'type':'string','enum':['applied','held','no_change']},revision={'type':'integer','minimum':2}),optional=('revision','tag_change','alias_change','description_change'))
 common=dict(scope_id=key,assessment_job_id=key,input_digest=sha)
 return {READ:obj(dict(common,schema={'type':'string','enum':['seraph.adjustment-execution-preview/1','seraph.adjustment-execution-preview/2','seraph.adjustment-execution-preview/3','seraph.adjustment-execution-preview/4']},items={'type':'array','maxItems':20,'items':before},read_only={'type':'boolean','enum':[True]},knowledge_changed=false,automatic_write_authorized=false)),WRITE:obj(dict(common,schema={'type':'string','enum':['seraph.adjustment-execution-result/1','seraph.adjustment-execution-result/2','seraph.adjustment-execution-result/3','seraph.adjustment-execution-result/4']},items={'type':'array','maxItems':20,'items':after},knowledge_changed={'type':'boolean'},labels_changed={'type':'boolean'},aliases_changed={'type':'boolean'},model_called=false),optional=('labels_changed','aliases_changed'))}


def consistent(name,value,arguments):
 if value['schema'].endswith('/4'):return current_consistent(name,value,arguments)
 if 'aliases_changed' in value or any('alias_change' in item for item in value['items']):return False
 return legacy_consistent(name,value,arguments)


def legacy_consistent(name,value,arguments):
 items=value['items'];applied=False;labelled=False;seen=set()
 compound=value['schema'].endswith('/3');modern=compound or value['schema'].endswith('/2')
 if not modern and ('labels_changed' in value or any('tag_change' in i for i in items)):return False
 for index,item in enumerate(items):
  if item['change_index']!=index:return False
  target=item['target'];identity=(target['kind'],target['id'])
  if identity in seen:return False
  seen.add(identity);action=item['action'];is_tag='tag_change' in item
  if compound:
   if 'description_change' not in item:return False
   description=item['description_change']
  else:
   if 'description_change' in item:return False
   description=not is_tag
  if is_tag:
   tag=item['tag_change']
   if tag['changed']!=(tag['added_count']>0) or tag['revision']!=tag['previous_revision']+int(tag['changed']) or target['kind']!='entity' or action=='held':return False
   if compound:
    if (action in ('apply','applied'))!=(description or tag['changed']):return False
   elif 'revision' in item or (action in ('apply','applied'))!=tag['changed']:return False
  if action in ('apply','applied'):
   if target['kind']!='entity' or item['reason'] is not None or item['confidence'] is None or not (description or is_tag):return False
   if action=='applied':
    if description:
     if item.get('revision')!=target['revision']+1:return False
     applied=True
    elif 'revision' in item:return False
    if is_tag and item['tag_change']['changed']:labelled=True
  else:
   if 'revision' in item or item['confidence'] is not None:return False
   if (action=='held')!=(item['reason'] is not None):return False
   if compound and action=='no_change' and description:return False
 if name==WRITE:
  if value['knowledge_changed']!=applied:return False
  if modern and value.get('labels_changed') is not labelled:return False
 if arguments is None:return True
 if value['scope_id']!=arguments['scope_id'] or value['assessment_job_id']!=arguments['assessment_job_id'].strip():return False
 return name!=WRITE or value['input_digest']==arguments['expected_digest']



def current_consistent(name,value,arguments):
 seen=set();described=False;labelled=False;aliased=False
 for index,item in enumerate(value['items']):
  if item['change_index']!=index or 'description_change' not in item:return False
  target=item['target'];identity=(target['kind'],target['id'])
  if identity in seen:return False
  seen.add(identity);action=item['action'];description=item['description_change'];changed=description
  for key in ('tag_change','alias_change'):
   if key not in item:continue
   part=item[key]
   if (target['kind']!='entity' or action=='held' or part['changed']!=(part['added_count']>0)
    or part['revision']!=part['previous_revision']+int(part['changed'])):return False
   changed=changed or part['changed']
  if action in ('apply','applied'):
   if not changed or target['kind']!='entity' or item['reason'] is not None or item['confidence'] is None:return False
   if action=='applied':
    if description:
     if item.get('revision')!=target['revision']+1:return False
     described=True
    elif 'revision' in item:return False
    labelled=labelled or item.get('tag_change',{}).get('changed',False)
    aliased=aliased or item.get('alias_change',{}).get('changed',False)
  else:
   if 'revision' in item or item['confidence'] is not None or (action=='held')!=(item['reason'] is not None):return False
   if action=='no_change' and changed:return False
 if name==WRITE and (value['knowledge_changed']!=described or value.get('labels_changed') is not labelled or value.get('aliases_changed') is not aliased):return False
 if arguments is None:return True
 if value['scope_id']!=arguments['scope_id'] or value['assessment_job_id']!=arguments['assessment_job_id'].strip():return False
 return name!=WRITE or value['input_digest']==arguments['expected_digest']
