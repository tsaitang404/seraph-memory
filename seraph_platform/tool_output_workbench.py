"""L1 workbench reads preserve full content, fixed recipes and separate job state."""
from copy import deepcopy
from .core import digest

NAMES=frozenset({'cache_workbench_get','cache_workbench_history','cache_processing_get'})


def schemas(obj,cache):
    key={'type':'string','minLength':1};string={'type':'string'};rev={'type':'integer','minimum':1}
    count={'type':'integer','minimum':0};boolean={'type':'boolean'};number={'type':'number'}
    nullable=lambda value:{'anyOf':[{'type':'null'},value]}
    manifest=obj({'purpose':{'type':'string','enum':['compress','extract']},'instructions':string,
        'input_contract':{'type':'string','enum':['archived-source/1']},
        'output_contract':{'type':'string','enum':['seraph.compression/1','seraph.extraction/1']}})
    release=obj({'skill_id':key,'revision':count,'release_version':key,'manifest':manifest,
        'content_digest':{'type':'string','pattern':'^[0-9a-f]{64}$'}})
    bindings=obj({'cache_id':key,'revision':count,'fixed':boolean,'skills':obj({'compress':release,'extract':release})})
    history=obj({'items':{'type':'array','maxItems':100,'items':obj({'revision':rev,'source_revision':rev,
        'reason':string,'created_at':number})},'next_before':nullable(rev)})
    job=obj({'id':key,'kind':key,'state':{'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']},
        'error_code':nullable(string),'attempts':count,'created_at':number,'updated_at':number,'run_after':number,
        'skill':nullable(obj({'skill_id':key,'revision':count,'release_version':key})),
        'cache_revision':nullable(rev),'summary':{'$ref':'#/$defs/jsonValue'}})
    workbench=obj({'cache':deepcopy(cache),'bindings':bindings,
        'files':{'type':'array','items':obj({'id':key,'profile_id':key,'relative_path':key,'note_id':nullable(key),
            'state':{'type':'string','enum':['synced','adopt_local','conflict']}})},
        'jobs':{'type':'array','maxItems':30,'items':job},'model_revision':count,'model_configured':boolean})
    ref={'$ref':'#/$defs/jsonValue'}
    workbench['$defs']={'jsonValue':{'anyOf':[{'type':'null'},boolean,string,number,
        {'type':'array','items':ref},{'type':'object','additionalProperties':ref}]}}
    return {'cache_workbench_get':workbench,'cache_workbench_history':history,'cache_processing_get':bindings}


def bindings_consistent(value,arguments):
    if value['fixed']!=(value['revision']>0):return False
    if arguments is not None and value['cache_id']!=arguments['cache_id']:return False
    for purpose,release in value['skills'].items():
        manifest=release['manifest']
        if manifest['purpose']!=purpose or release['content_digest']!=digest(manifest):return False
        if manifest['output_contract']!=('seraph.compression/1' if purpose=='compress' else 'seraph.extraction/1'):return False
        if release['revision']==0 and (release['skill_id']!='memory.'+purpose or release['release_version']!='builtin-v1'):return False
    return True


def binding_write_consistent(value,arguments):
    if not value['fixed'] or not bindings_consistent(value,arguments):return False
    if arguments is None:return True
    expected=arguments['expected_revision']
    if value['revision'] not in (expected,expected+1):return False
    return all({'skill_id':release['skill_id'],'revision':release['revision']}==arguments['document'][purpose]
        for purpose,release in value['skills'].items())


def consistent(name,value,arguments):
    if name=='cache_processing_get':return bindings_consistent(value,arguments)
    if name=='cache_workbench_history':
        rows=value['items'];versions=[r['revision'] for r in rows];cursor=value['next_before']
        if versions!=sorted(set(versions),reverse=True):return False
        if cursor is not None and (not rows or cursor!=versions[-1]):return False
        if arguments is not None:
            if len(rows)>arguments.get('limit',25):return False
            before=arguments.get('before_revision')
            if before is not None and any(r>=before for r in versions):return False
            if cursor is not None and len(rows)!=arguments.get('limit',25):return False
        return True
    from .tool_outputs import validate
    cache=value['cache'];validate('memory_cache_get',cache,arguments=arguments)
    if cache['revision']!=cache['current_revision'] or not bindings_consistent(value['bindings'],{'cache_id':cache['cache_id']}):return False
    if value['model_configured']!=(value['model_revision']>0):return False
    for field in ('files','jobs'):
        ids=[r['id'] for r in value[field]]
        if len(ids)!=len(set(ids)):return False
    jobs=value['jobs'];order=[(r['created_at'],r['id']) for r in jobs]
    if order!=sorted(order,reverse=True):return False
    return all(r['summary'] is None for r in jobs if r['state']!='succeeded')
