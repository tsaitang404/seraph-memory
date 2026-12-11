"""Compression budget snapshots and receipts, never model execution or cache edits."""
from .compression_policy import DEFAULTS,SCHEMA
from .core import encode

READ='cache_compression_policy_get'
WRITE='cache_compression_policy_configure'


def values_schema(obj):
    return obj({'target_ratio':{'type':'number','minimum':.1,'maximum':.9},
        'cooldown_seconds':{'type':'integer','minimum':0,'maximum':86400},
        'min_growth_chars':{'type':'integer','minimum':0,'maximum':100000}})


def schemas(obj):
    false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]}
    fields={'schema':{'type':'string','enum':[SCHEMA]},'cache_id':{'type':'string','minLength':1},
        'revision':{'type':'integer','minimum':0},'values':values_schema(obj),
        'reason':{'anyOf':[{'type':'null'},{'type':'string','minLength':1,'maxLength':1500}]}}
    read=obj(dict(fields,read_only=true))
    write=obj(dict(fields,revision={'type':'integer','minimum':1},reason={'type':'string','minLength':1,'maxLength':1500},
        policy_recorded=true,cache_content_changed=false,model_called=false))
    return {READ:read,WRITE:write}


def consistent(name,value,arguments):
    if value['revision']==0:
        if value['values']!=DEFAULTS or value['reason'] is not None:return False
    elif value['reason'] is None:return False
    if arguments is None:return True
    if value['cache_id']!=arguments['cache_id'].strip():return False
    if name==READ:return arguments.get('policy_revision') is None or value['revision']==arguments['policy_revision']
    return (value['revision'] in (arguments['expected_revision'],arguments['expected_revision']+1)
        and encode(value['values'])==encode(arguments['values']) and value['reason']==arguments['reason'].strip())
