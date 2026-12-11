"""Labels and personal layout are scoped metadata, never evidence or identity approval."""
from copy import deepcopy
import unicodedata
from .core import encode

READS=frozenset({'graph_tags_get','graph_view_get','entity_aliases_get','entity_alias_candidates','entity_source_alias_candidates'})
WRITES=frozenset({'graph_tags_set','graph_tags_append','graph_view_set','graph_entity_edit','entity_aliases_set','entity_aliases_append'})


def schemas(obj,entity):
    key={'type':'string','minLength':1};count={'type':'integer','minimum':0}
    coordinate={'type':'number','minimum':-100000,'maximum':100000}
    tags=obj({'entity_id':key,'revision':count,'tags':{'type':'array','maxItems':32,'items':key}})
    document=obj({'version':{'type':'integer','enum':[1]},'layout':{'type':'string','enum':['auto','manual']},
        'positions':{'type':'array','maxItems':10000,'items':obj({'id':key,'x':coordinate,'y':coordinate})},
        'regions':{'type':'array','maxItems':128,'items':obj({'tag':key,'x':coordinate,'y':coordinate,
            'radius':{'type':'number','minimum':150,'maximum':900},'visible':{'type':'boolean'}})},
        'viewport':obj({'zoom':{'type':'number','minimum':.35,'maximum':2.5},'x':coordinate,'y':coordinate})})
    view=obj({'revision':count,'value':{'anyOf':[{'type':'null'},document]}})
    from .tool_output_entity_aliases import schemas as alias_schemas
    return {**alias_schemas(obj),'graph_tags_get':tags,'graph_tags_set':deepcopy(tags),'graph_tags_append':obj(dict(deepcopy(tags['properties']),previous_revision=count,previous_tags={'type':'array','maxItems':32,'items':key},added_tags={'type':'array','maxItems':32,'items':key},changed={'type':'boolean'})),'graph_view_get':view,'graph_view_set':deepcopy(view),
        'graph_entity_edit':obj({'entity':deepcopy(entity),'tags':deepcopy(tags)})}


def tags_consistent(value):
    return value['tags']==sorted(set(value['tags'])) and (value['revision']>0 or not value['tags'])


def view_consistent(value):
    doc=value['value']
    if (doc is None)!=(value['revision']==0):return False
    if doc is None:return True
    ids=[p['id'] for p in doc['positions']];labels=[r['tag'] for r in doc['regions']]
    return len(ids)==len(set(ids)) and len(labels)==len(set(labels)) and all(len(t)<=128 for t in labels) and len(encode(doc).encode())<=200000


def consistent(name,value,arguments):
    if name.startswith('entity_alias') or name=='entity_source_alias_candidates':
        from .tool_output_entity_aliases import consistent as alias_consistent
        return alias_consistent(name,value,arguments)
    if name in ('graph_view_get','graph_view_set'):
        if not view_consistent(value):return False
        if name=='graph_view_get' or arguments is None:return True
        return value['value']==arguments['document'] and value['revision'] in (arguments['expected_revision'],arguments['expected_revision']+1)
    if name=='graph_tags_append':
        if not tags_consistent(value) or value['previous_tags']!=sorted(set(value['previous_tags'])) or value['added_tags']!=sorted(set(value['added_tags'])):return False
        if value['previous_revision']==0 and value['previous_tags']:return False
        if value['changed']!=bool(value['added_tags']) or value['revision']!=value['previous_revision']+int(value['changed']):return False
        equivalent=lambda tag:unicodedata.normalize('NFD',unicodedata.normalize('NFKC',tag).casefold())
        known={equivalent(tag) for tag in value['previous_tags']};added=[]
        proposed=value['added_tags'] if arguments is None else sorted(set(unicodedata.normalize('NFKC',tag.strip()).casefold() for tag in arguments['tags']))
        for tag in proposed:
            token=equivalent(tag)
            if token not in known:known.add(token);added.append(tag)
        if value['added_tags']!=added or value['tags']!=sorted(value['previous_tags']+added):return False
        return arguments is None or value['entity_id']==arguments['entity_id'] and value['previous_revision']==arguments['expected_revision']
    tags=value['tags'] if name=='graph_entity_edit' else value
    if not tags_consistent(tags):return False
    if name=='graph_entity_edit':
        from .tool_output_knowledge import consistent as entity_consistent
        entity=value['entity']
        if not entity_consistent('entity_get',entity,None) or entity['revision']!=entity['current_revision'] or tags['entity_id']!=entity['entity_id']:return False
        if arguments is not None:
            if entity['scope_id']!=arguments['scope_id'] or entity['entity_id']!=arguments['entity_id']:return False
            if not arguments['expected_revision']<=entity['revision']<=arguments['expected_revision']+2:return False
    if arguments is None:return True
    if tags['entity_id']!=arguments['entity_id']:return False
    if name=='graph_tags_get':return arguments.get('tags_revision') is None or tags['revision']==arguments['tags_revision']
    expected=arguments['expected_tags_revision'] if name=='graph_entity_edit' else arguments['expected_revision']
    normalized=sorted(set(unicodedata.normalize('NFKC',t.strip()).casefold() for t in arguments['tags']))
    return tags['tags']==normalized and tags['revision'] in (expected,expected+1)
