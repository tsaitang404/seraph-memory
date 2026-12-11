"""Exact lock metadata, not an edit approval or access permission."""
READ='knowledge_lock_get'
WRITE='knowledge_lock_set'


def schemas(obj):
 identity={'type':'string','minLength':1};null={'type':'null'};boolean={'type':'boolean'}
 fields=dict(schema={'type':'string','enum':['seraph.knowledge-lock/1']},scope_id=identity,target_kind={'type':'string','enum':['entity','assertion']},target_id=identity,revision={'type':'integer','minimum':0},source_id={'anyOf':[null,identity]},locked=boolean,reason={'anyOf':[null,{'type':'string','minLength':1,'maxLength':1500}]})
 return {READ:obj(dict(fields,read_only={'type':'boolean','enum':[True]})),WRITE:obj(dict(fields,revision={'type':'integer','minimum':1},source_id=identity,reason={'type':'string','minLength':1,'maxLength':1500},read_only={'type':'boolean','enum':[False]},lock_recorded={'type':'boolean','enum':[True]},knowledge_changed={'type':'boolean','enum':[False]},model_called={'type':'boolean','enum':[False]}))}


def consistent(name,value,arguments):
 if value['revision']==0:
  if value['source_id'] is not None or value['reason'] is not None or value['locked']:return False
 elif value['source_id'] is None or value['reason'] is None:return False
 if arguments is None:return True
 if any(value[k]!=arguments[k].strip() for k in ('scope_id','target_kind','target_id')):return False
 if name==READ:return arguments.get('lock_revision') is None or value['revision']==arguments['lock_revision']
 return value['revision']==arguments['expected_revision']+1 and value['locked'] is arguments['locked'] and value['reason']==arguments['reason'].strip()
