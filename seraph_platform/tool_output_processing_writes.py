"""L1 workflows distinguish original-source jobs from a completed caller-supplied summary."""
from copy import deepcopy

NAMES=frozenset({'cache_workbench_process','cache_manual_summary'})


def schemas(obj,cache_create):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1}
    return {'cache_workbench_process':{'type':'object',**deepcopy(cache_create['properties']['compression'])},
        'cache_manual_summary':obj({'state':{'type':'string','enum':['queued','succeeded','superseded']},'job_id':key,
            'cache_revision':rev,'extraction_job_id':key})}


def consistent(name,value,arguments):
    if name=='cache_workbench_process':
        from .tool_output_cache_writes import compression_consistent
        return compression_consistent(value)
    return value['job_id']!=value['extraction_job_id'] and (arguments is None or value['cache_revision']==arguments['expected_revision']+1)
