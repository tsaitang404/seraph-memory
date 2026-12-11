"""Stored caller-private choices and live eligible fixed knowledge are distinct reads."""
from copy import deepcopy


def schemas(obj,search):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};count={'type':'integer','minimum':0}
    true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]}
    reference=obj({'assertion_id':key,'assertion_revision':rev,'acceptance_revision':rev})
    references={'type':'array','maxItems':20,'items':reference}
    fields={'revision':count,'references':references,'read_only':true,'current_eligibility_checked':false}
    empty=obj(dict(fields,revision={'type':'integer','enum':[0]},references={'type':'array','maxItems':0,'items':reference}))
    recorded=obj(dict(fields,revision=rev,reason=key,created_at={'type':'number'}))
    properties=search['properties']['items']['items']['properties']
    item=obj({'reference':reference,'text':key,'confidence':deepcopy(properties['confidence']),'current_revision':rev,
        'entity_resolution':deepcopy(properties['entity_resolution']),'requires_identity_review':true},
        optional=('entity_resolution','requires_identity_review'))
    omitted=obj({'section':{'type':'string','enum':['L3']},'ref':obj({'assertion_id':key,'revision':rev}),
        'reason':{'type':'string','enum':['PIN_STALE_OR_UNAVAILABLE']}})
    inspect=obj({'schema':{'type':'string','enum':['seraph.context-pins/1']},'scope_id':key,'revision':count,'references':references,
        'items':{'type':'array','maxItems':20,'items':item},'omitted':{'type':'array','maxItems':20,'items':omitted},
        'read_only':true,'current_eligibility_checked':true,'knowledge_changed':false,'host_files_changed':false})
    saved=obj({'revision':rev,'references':references,'selection_recorded':true,'knowledge_changed':false,'host_files_changed':false})
    return {'context_pins_get':{'type':'object','anyOf':[empty,recorded]},'context_pins_inspect':inspect,'context_pins_set':saved}


def consistent(name,value,arguments):
    refs=value['references'];ids=[r['assertion_id'] for r in refs]
    if len(ids)!=len(set(ids)) or value['revision']==0 and refs:return False
    if name=='context_pins_set':
        return arguments is None or (value['revision']==arguments['expected_revision']+1 and refs==[
            dict(ref,assertion_id=ref['assertion_id'].strip()) for ref in arguments['references']])
    if name=='context_pins_get':
        return arguments is None or arguments.get('selection_revision') is None or value['revision']==arguments['selection_revision']
    if arguments is not None and value['scope_id']!=arguments['scope_id']:return False
    from .tool_output_context import identity_consistent
    index={r['assertion_id']:(i,r) for i,r in enumerate(refs)};seen=set();ordered=[]
    for item in value['items']:
        ref=item['reference'];key=ref['assertion_id']
        if key not in index or key in seen or ref!=index[key][1]:return False
        if item['current_revision']<ref['assertion_revision']:return False
        if ('entity_resolution' in item)!=('requires_identity_review' in item):return False
        if 'entity_resolution' in item and not identity_consistent(item['entity_resolution']):return False
        seen.add(key);ordered.append(index[key][0])
    if ordered!=sorted(ordered):return False
    ordered=[]
    for item in value['omitted']:
        ref=item['ref'];key=ref['assertion_id']
        if key not in index or key in seen or ref['revision']!=index[key][1]['assertion_revision']:return False
        seen.add(key);ordered.append(index[key][0])
    return ordered==sorted(ordered) and seen==set(ids)
