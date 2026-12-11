"""L1 mutation receipts report queue decisions, never model generation or delivery."""
NAMES=frozenset({'memory_cache_create','memory_cache_write','memory_cache_append','memory_cache_configure','memory_cache_restore','cache_workbench_edit'})


def schemas(obj):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1}
    compression={'anyOf':[
        obj({'state':{'type':'string','enum':['not_needed']}}),
        obj({'state':{'type':'string','enum':['blocked']},'reason':{'type':'string','enum':['PROFILE_CONFIGURATION','MODEL_UNCONFIGURED','COMPRESSION_BASELINE_UNAVAILABLE','COMPRESSION_POLICY_UNAVAILABLE']}}),
        obj({'state':{'type':'string','enum':['deferred']},'reason':{'type':'string','enum':['COMPRESSION_MIN_GROWTH']},
            'policy_revision':{'type':'integer','minimum':0},'required_growth_chars':rev,'observed_growth_chars':{'type':'integer','minimum':0}}),
        obj({'state':{'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']},'job_id':key})]}
    return {name:obj({'cache_id':key,'revision':rev,'source_revision':rev,'compression':compression}) for name in NAMES}


def consistent(name,value,arguments):
    if not compression_consistent(value['compression']):return False
    if name=='memory_cache_create':return value['revision']==1 and value['source_revision']==1
    return arguments is None or value['cache_id']==arguments['cache_id'] and value['revision']==arguments['expected_revision']+1


def compression_consistent(value):
    return value['state']!='deferred' or value['observed_growth_chars']<value['required_growth_chars']
