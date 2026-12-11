"""Closed alias metadata receipts and bounded nonunique candidate pages."""
from copy import deepcopy
from .entity_aliases import normalize, normalize_many


def schemas(obj):
    key = {'type':'string','minLength':1}
    revision = {'type':'integer','minimum':0}
    item = obj({'normalized_alias':dict(key,maxLength=4096),'display_alias':dict(key,maxLength=200)})
    aliases = {'type':'array','maxItems':128,'items':item}
    read = obj(dict(entity_id=key,revision=revision,aliases=aliases))
    write = obj(dict(deepcopy(read['properties']),previous_revision=revision,previous_aliases=aliases,changed={'type':'boolean'}))
    candidates = obj(dict(normalized_alias=key,items={'type':'array','maxItems':100,'items':obj(dict(entity_id=key,aliases_revision={'type':'integer','minimum':1}))},
        has_more={'type':'boolean'},next_after={'anyOf':[{'type':'null'},key]},candidate_only={'type':'boolean','enum':[True]},identity_proven={'type':'boolean','enum':[False]}))
    sha={'type':'string','pattern':'^[0-9a-f]{64}$'}
    true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]}
    source_item=obj(dict(entity_id=key,entity_revision={'type':'integer','minimum':1},alias_source_id=key,aliases_revision={'type':'integer','minimum':1},aliases_digest=sha,
        display_alias=dict(key,maxLength=200),normalized_alias=dict(key,maxLength=4096),start=revision,end={'type':'integer','minimum':1},quote=dict(key,maxLength=200),requires_identity_review=true))
    source=obj(dict(schema={'type':'string','enum':['seraph.source-alias-candidates/1','seraph.source-alias-candidates/2']},source_id=key,source_revision={'type':'integer','minimum':1},source_digest=sha,
        items={'type':'array','maxItems':80,'items':source_item},matched_candidate_count=revision,truncated={'type':'boolean'},examined_alias_count={'type':'integer','minimum':0,'maximum':5000},inventory_scan_complete=true,
        rule={'type':'string','enum':['exact-casefold-source-alias-mentions/1']},candidate_only=true,identity_proven=false,automatic_changes=false,absence_proves_distinct_identity=false,normalization_recall_complete=false,inventory_scope={'type':'string','enum':['usable_alias_sources']}),optional=('inventory_scope',))
    return dict(entity_source_alias_candidates=source,entity_aliases_get=read,entity_aliases_set=write,entity_aliases_append=deepcopy(write),entity_alias_candidates=candidates)


def canonical(items):
    return all(normalize(item['display_alias'])==item for item in items) and [item['normalized_alias'] for item in items]==sorted(set(item['normalized_alias'] for item in items))


def consistent(name,value,arguments):
    if name=='entity_source_alias_candidates':return source_consistent(value,arguments)
    if name=='entity_alias_candidates':
        ids=[item['entity_id'] for item in value['items']]
        if ids!=sorted(set(ids)) or value['has_more']!=(value['next_after'] is not None):return False
        if value['has_more'] and (not ids or value['next_after']!=ids[-1]):return False
        if arguments is None:return True
        limit=arguments.get('limit',25)
        return (value['normalized_alias']==normalize(arguments['alias'])['normalized_alias'] and len(ids)<=limit
            and (not value['has_more'] or len(ids)==limit) and all(key>(arguments.get('after_entity_id') or '') for key in ids))
    if not canonical(value['aliases']) or value['revision']==0 and value['aliases']:return False
    if arguments is not None and value['entity_id']!=arguments['entity_id']:return False
    if name=='entity_aliases_get':return arguments is None or arguments.get('aliases_revision') is None or value['revision']==arguments['aliases_revision']
    previous=value['previous_aliases']
    if not canonical(previous) or value['previous_revision']==0 and previous:return False
    if value['changed']!=(previous!=value['aliases']) or value['revision']!=value['previous_revision']+int(value['changed']):return False
    if name=='entity_aliases_append':
        before={a['normalized_alias']:a for a in previous};after={a['normalized_alias']:a for a in value['aliases']}
        if any(after.get(key)!=item for key,item in before.items()):return False
    if arguments is None:return True
    if value['previous_revision']!=arguments['expected_revision']:return False
    proposed=normalize_many(arguments['aliases'],append=name=='entity_aliases_append')
    if name=='entity_aliases_append':
        combined={a['normalized_alias']:a for a in previous}
        for item in proposed:combined.setdefault(item['normalized_alias'],item)
        proposed=[combined[key] for key in sorted(combined)]
    return value['aliases']==proposed



def source_consistent(value,arguments):
    if value['schema']=='seraph.source-alias-candidates/2':
        if value.get('inventory_scope')!='usable_alias_sources':return False
    elif 'inventory_scope' in value:return False
    items=value['items'];count=value['matched_candidate_count'];seen=set()
    if not len(items)<=count<=value['examined_alias_count'] or value['truncated']!=(len(items)<count):return False
    if [(i['start'],i['end'],i['entity_id'],i['normalized_alias']) for i in items]!=sorted((i['start'],i['end'],i['entity_id'],i['normalized_alias']) for i in items):return False
    for item in items:
        identity=(item['entity_id'],item['normalized_alias'])
        if identity in seen or item['end']-item['start']!=len(item['quote']) or not 0<len(item['quote'])<=200:return False
        seen.add(identity)
        if normalize(item['display_alias'])['normalized_alias']!=item['normalized_alias'] or normalize(item['quote'])['normalized_alias']!=item['normalized_alias']:return False
    if arguments is None:return True
    limit=arguments.get('limit',80)
    return (value['source_id']==arguments['source_id'].strip() and value['source_revision']==arguments['source_revision'] and len(items)<=limit and (not value['truncated'] or len(items)==limit))
