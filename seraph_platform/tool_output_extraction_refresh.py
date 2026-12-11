"""Only scheduling metadata; no old aliases, prompts or evidence bodies."""
WRITES=frozenset({'extraction_refresh_dispatch','extraction_refresh_run_one'})
NAMES=WRITES|{'extraction_refresh_get'}
STATES=['queued','running','retry_wait','succeeded','failed','cancelled','superseded']


def schemas(obj):
    key={'type':'string','minLength':1};null={'type':'null'};false={'type':'boolean','enum':[False]}
    nullable=lambda value:{'anyOf':[null,value]}
    code={'type':'string','pattern':'^[A-Z0-9_]{1,80}$'}
    identity=dict(original_job_id=key)
    item={'anyOf':[obj(dict(identity,state={'type':'string','enum':['current']})),obj(dict(identity,state={'type':'string','enum':['held']},reason=code)),
        obj(dict(identity,state={'type':'string','enum':['scheduled','existing']},job_id=key,job_state={'type':'string','enum':STATES}))]}
    status=obj(dict(schema={'type':'string','enum':['seraph.extraction-refresh-status/1']},state={'type':'string','enum':['idle',*STATES]},job_id=nullable(key),attempts={'type':'integer','minimum':0,'maximum':3},error_code=nullable(code),processed={'type':'integer','minimum':0,'maximum':25},
        items={'type':'array','maxItems':25,'items':item},next_job_id=nullable(key),knowledge_changed=false,model_called=false))
    dispatched=obj(dict(schema={'type':'string','enum':['seraph.extraction-refresh-dispatch/1']},state={'type':'string','enum':['idle','blocked','dispatched']},job_id=nullable(key),job_state=nullable({'type':'string','enum':STATES}),reason=nullable(code),knowledge_changed=false,model_called=false))
    return dict(extraction_refresh_dispatch=dispatched,extraction_refresh_run_one=status,extraction_refresh_get=status)


def consistent(name,value,arguments):
    if name=='extraction_refresh_dispatch':
        return ((value['state']=='dispatched')==(value['job_id'] is not None and value['job_state'] is not None)
            and (value['state']=='blocked')==(value['reason'] is not None)
            and (value['state']=='dispatched' or value['job_id'] is None and value['job_state'] is None))
    if value['state']=='idle':return name!='extraction_refresh_get' and value['job_id'] is None and value['attempts']==0 and value['error_code'] is None and value['processed']==0 and value['items']==[] and value['next_job_id'] is None
    if value['job_id'] is None:return False
    if value['state']!='succeeded' and (value['processed'] or value['items'] or value['next_job_id'] is not None):return False
    if value['state']=='succeeded' and (value['processed']!=len(value['items']) or value['attempts']<1):return False
    ids=[item['original_job_id'] for item in value['items']]
    if ids!=sorted(set(ids)):return False
    if any(item['state']=='scheduled' and item['job_state'] not in ('queued','retry_wait','running') or item['state']=='existing' and item['job_state'] in ('queued','retry_wait','running') for item in value['items']):return False
    if arguments is None:return True
    if name=='extraction_refresh_get':return value['job_id']==arguments['job_id'].strip()
    return value['processed']<=arguments.get('limit',25)
