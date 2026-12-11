"""Model configuration is metadata and secret references, not provider execution proof."""
from .core import PlatformError,encode
from .models import validate_configuration

READ='model_configuration_get'
WRITE='model_configuration_configure'


def schemas(obj):
    key={'type':'string','minLength':1};integer=lambda low,high:{'type':'integer','minimum':low,'maximum':high}
    common={'endpoint':key,'model':key,'auth':{'type':'string','enum':['bearer','none']},
        'credential_ref':{'type':'string'},'timeout':integer(1,300)}
    language=obj({**common,'protocol':{'type':'string','enum':['chat-completions','responses','codex-responses']},
        'temperature':{'anyOf':[{'type':'null'},{'type':'number','minimum':0,'maximum':2}]},'max_output':integer(1,131072)})
    embedding=obj({**common,'dimensions':integer(1,65536),'batch_size':integer(1,128)})
    packet=obj({'revision':{'type':'integer','minimum':0},'embedding_generation':{'type':'integer','minimum':0},
        'values':{'anyOf':[{'type':'null'},obj({'language':language,'embedding':embedding})]}})
    return {READ:packet,WRITE:packet}


def consistent(name,value,arguments):
    rev=value['revision'];generation=value['embedding_generation'];values=value['values']
    if values is None:return name==READ and rev==generation==0
    if not 1<=generation<=rev:return False
    try:
        if encode(validate_configuration(values))!=encode(values):return False
        if name==WRITE and arguments is not None:
            return rev==arguments['expected_revision']+1 and encode(values)==encode(validate_configuration(arguments['values']))
    except PlatformError:return False
    return True
