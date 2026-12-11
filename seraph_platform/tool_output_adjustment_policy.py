"""Closed native adjustment planning policy metadata, not knowledge approval."""
from .adjustment_policy import SCHEMA,DEFAULTS,HIGH_IMPACT_DEFAULTS
from .core import encode
READ='adjustment_policy_get'
WRITE='adjustment_policy_configure'


def values_schema(obj):
 fields={'enabled':{'type':'boolean'},'skill_id':{'type':'string','minLength':1,'maxLength':128,'pattern':'^[a-z][a-z0-9._-]*$'}}
 execution=obj({'adjust_at':{'type':'number','minimum':0,'maximum':1},'auto_description':{'type':'boolean'},'auto_aliases':{'type':'boolean'},'auto_tags':{'type':'boolean'}})
 result=obj(dict(fields,execution=execution,high_impact=obj({k:{'type':'boolean'} for k in HIGH_IMPACT_DEFAULTS})));result['required']=list(fields)
 return result


def schemas(obj):
 true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]}
 fields={'schema':{'type':'string','enum':[SCHEMA]},'revision':{'type':'integer','minimum':0},'source_id':{'anyOf':[{'type':'null'},{'type':'string','minLength':1}]},'values':values_schema(obj),'reason':{'anyOf':[{'type':'null'},{'type':'string','minLength':1,'maxLength':1500}]}}
 return {READ:obj(dict(fields,read_only=true)),WRITE:obj(dict(fields,revision={'type':'integer','minimum':1},source_id={'type':'string','minLength':1},reason={'type':'string','minLength':1,'maxLength':1500},read_only=false,policy_recorded=true,knowledge_changed=false,model_called=false))}


def consistent(name,value,arguments):
 if value['revision']==0:
  if value['source_id'] is not None or value['reason'] is not None or encode(value['values'])!=encode(DEFAULTS):return False
 elif value['source_id'] is None or value['reason'] is None:return False
 if arguments is None:return True
 if name==READ:return arguments.get('policy_revision') is None or value['revision']==arguments['policy_revision']
 requested=dict(arguments['values']);requested['skill_id']=requested['skill_id'].strip()
 return value['revision']==arguments['expected_revision']+1 and value['reason']==arguments['reason'].strip() and encode(value['values'])==encode(requested)
