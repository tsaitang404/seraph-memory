"""Private refresh preferences do not prove model execution or host delivery."""
from copy import deepcopy
from .resident_policy import DEFAULTS

READ='resident_policy_get'
WRITE='resident_policy_configure'


def schemas(obj):
    key={'type':'string','minLength':1};number={'type':'number'};null={'type':'null'}
    false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]}
    values=obj({'enabled':{'type':'boolean'},'min_interval_seconds':{'type':'integer','minimum':0,'maximum':86400}})
    fields={'schema':{'type':'string','enum':['seraph.resident-policy/1']},'scope_id':key,
        'revision':{'type':'integer','minimum':0},'values':values,'reason':{'anyOf':[null,key]},
        'created_at':{'anyOf':[null,number]},'read_only':true,'host_files_changed':false}
    saved=obj({'revision':{'type':'integer','minimum':1},'values':deepcopy(values),
        'policy_recorded':true,'model_called':false,'host_files_changed':false})
    return {READ:obj(fields),WRITE:saved}


def consistent(name,value,arguments):
    if name==WRITE:
        from .core import encode
        return arguments is None or (value['revision']==arguments['expected_revision']+1
            and encode(value['values'])==encode(arguments['values']))
    if value['revision']==0:
        if value['values']!=DEFAULTS or value['reason'] is not None or value['created_at'] is not None:return False
    elif value['reason'] is None or value['created_at'] is None:return False
    return arguments is None or (value['scope_id']==arguments['scope_id'] and
        (arguments.get('policy_revision') is None or value['revision']==arguments['policy_revision']))
