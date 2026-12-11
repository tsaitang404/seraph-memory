"""Profile configuration is scoped user content, never knowledge or delivery proof."""
from .profiles import canonical
import json,re

NAMES=frozenset({'profile_selection_get','profile_file_get','profile_context','profile_preset_list','profile_preset_get','profile_file_history'})


def schemas(obj):
    key={'type':'string','minLength':1};string={'type':'string'};rev={'type':'integer','minimum':1};count={'type':'integer','minimum':0}
    nullable=lambda value:{'anyOf':[{'type':'null'},value]}
    selection=obj({'preset_id':nullable(key),'revision':count})
    preset=obj({'preset_id':key,'scope_id':key,'revision':rev,'name':key,'description':string,'reason':string,
        'principal_id':key,'operation_id':key,'created_at':{'type':'number'},'name_key':key})
    file=obj({'id':key,'scope_id':key,'preset_id':key,'owner_id':nullable(key),'path':key,'path_key':key,
        'category':{'type':'string','enum':['identity','user','other']},'revision':rev,'file_id':key,'content':string,
        'enabled':{'type':'boolean'},'load_order':{'type':'integer','minimum':0,'maximum':999},'copied_from_json':nullable(string),
        'reason':string,'principal_id':key,'operation_id':key,'created_at':{'type':'number'},'current_revision':rev,
        'visibility':{'type':'string','enum':['private','shared']},'copied_from':nullable(obj({'file_id':key,'revision':rev}))})
    empty=obj({'selection':selection,'preset':{'type':'null'},'files':{'type':'array','maxItems':0,'items':file},
        'host_delivery':{'type':'string','enum':['not_verified']}})
    populated=obj({'selection':selection,'preset':preset,'files':{'type':'array','maxItems':1000,'items':file},
        'host_delivery':{'type':'string','enum':['not_verified','delivery_status_required']},
        'delivery_requests':{'type':'array','items':key},'agent_load_confirmed':{'type':'boolean','enum':[False]}})
    listing=obj({'items':{'type':'array','maxItems':100,'items':preset},'next_after':nullable(key)})
    history=obj({'items':{'type':'array','maxItems':100,'items':obj({'revision':rev,
        'enabled':{'type':'integer','enum':[0,1]},'load_order':{'type':'integer','minimum':0,'maximum':999},
        'reason':string,'principal_id':key,'created_at':{'type':'number'}})},'next_before':nullable(rev)})
    return {'profile_selection_get':selection,'profile_file_get':file,'profile_context':{'type':'object','anyOf':[empty,populated]},
        'profile_preset_list':listing,'profile_preset_get':obj({'preset':preset,'files':{'type':'array','maxItems':1000,'items':file}}),
        'profile_file_history':history}


def selection_consistent(value):return (value['preset_id'] is None)==(value['revision']==0)


def file_consistent(value,arguments=None):
    if value['id']!=value['file_id'] or value['revision']>value['current_revision']:return False
    if value['path_key']!=canonical(value['path']):return False
    if len(value['path'])>128 or '..' in value['path'] or not re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*\.md',value['path'],re.I):return False
    if (value['copied_from_json'] is None)!=(value['copied_from'] is None):return False
    if (value['owner_id'] is None)!=(value['visibility']=='shared'):return False
    try:copied=None if value['copied_from_json'] is None else json.loads(value['copied_from_json'])
    except (ValueError,RecursionError):return False
    if copied!=value['copied_from']:return False
    if arguments is not None and (value['scope_id']!=arguments['scope_id'] or value['file_id']!=arguments['file_id'] or
            value['revision']!=(arguments.get('file_revision') or value['current_revision'])):return False
    return True


def consistent(name,value,arguments):
    if name=='profile_preset_list':
        rows=value['items'];keys=[r['preset_id'] for r in rows];cursor=value['next_after']
        if keys!=sorted(set(keys)):return False
        if cursor is not None and (not rows or cursor!=keys[-1]):return False
        if arguments is not None:
            limit=arguments.get('limit',50)
            if len(rows)>limit or cursor is not None and len(rows)!=limit:return False
            if any(k<=arguments.get('after','') for k in keys):return False
        return all(preset_consistent(row,arguments) for row in rows)
    if name=='profile_preset_get':
        preset=value['preset'];files=value['files']
        if not preset_consistent(preset,arguments):return False
        if arguments is not None and preset['preset_id']!=arguments['preset_id']:return False
        ids=[f['id'] for f in files];order=[(f['path_key'],f['id']) for f in files]
        if len(ids)!=len(set(ids)) or order!=sorted(order):return False
        return all(file_consistent(f) and f['preset_id']==preset['preset_id'] and f['scope_id']==preset['scope_id']
            and f['revision']==f['current_revision'] for f in files)
    if name=='profile_file_history':
        from .tool_output_workbench import consistent as history_consistent
        return history_consistent('cache_workbench_history',value,arguments)
    if name=='profile_selection_get':return selection_consistent(value)
    if name=='profile_file_get':return file_consistent(value,arguments)
    if not selection_consistent(value['selection']):return False
    preset=value['preset'];files=value['files']
    if preset is None:return value['selection']['preset_id'] is None and (arguments is None or arguments.get('preset_id') is None)
    if preset['name_key']!=canonical(preset['name']):return False
    if arguments is not None:
        if preset['scope_id']!=arguments['scope_id']:return False
        expected=arguments.get('preset_id')
        if preset['preset_id']!=(expected.strip() if expected is not None else value['selection']['preset_id']):return False
    keys=[f['path_key'] for f in files];ids=[f['id'] for f in files]
    if len(keys)!=len(set(keys)) or len(ids)!=len(set(ids)):return False
    ordering=[(f['load_order'],f['path_key']) for f in files]
    if ordering!=sorted(ordering):return False
    for file in files:
        if not file_consistent(file) or not file['enabled'] or file['revision']!=file['current_revision']:return False
        if file['scope_id']!=preset['scope_id'] or file['preset_id']!=preset['preset_id']:return False
    deliveries=value['delivery_requests']
    if deliveries!=sorted(set(deliveries)):return False
    return value['host_delivery']==('delivery_status_required' if deliveries else 'not_verified')


def preset_consistent(value,arguments):
    return value['name_key']==canonical(value['name']) and (arguments is None or value['scope_id']==arguments['scope_id'])
