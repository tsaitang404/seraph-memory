"""Frozen weak name hints for extraction, never an expansion of entity authority."""
import re
import hashlib
from .core import digest, encode, fail, PlatformError
from .entity_aliases import SYSTEM, EntityAliases, decode
from .source_alias_candidates import SourceAliasCandidates

RECIPE='evidence-segments-usable-alias-hints-v4'
PREVIOUS='evidence-segments-alias-hints-v3'
LEGACY='evidence-segments-v2'
CONTEXT='seraph.extraction-alias-context/2'
RECIPES=(LEGACY,PREVIOUS,RECIPE)
MAX_HEADS=5000
MAX_INVENTORY_BYTES=1048576


def inventory(store,scope):
    from .alias_inventory import stamp
    return stamp(store,scope,max_heads=MAX_HEADS,max_bytes=MAX_INVENTORY_BYTES)


def hint_limit(entity_ids):return min(80,(100-2-len(entity_ids))//2)


def capture(store,session,scope,source,version,entity_ids):
    hints=SourceAliasCandidates(store).get(session,scope,source_id=source,source_revision=version,limit=hint_limit(entity_ids))
    value=dict(schema=CONTEXT,inventory_digest=inventory(store,scope),candidates=hints)
    if len(encode(value).encode())>262144:fail('ALIAS_INVENTORY_LIMIT','Frozen extraction alias hints exceed their complete payload budget.')
    return value


def references(payload,scope):
    refs=[dict(type='source',id=payload['source_id'],revision=payload['source_revision']),dict(type='model_configuration',id=scope,revision=payload['model_revision'])]
    # Native explicit entity versions are supplied by enqueue/historical callers.
    return refs


def additional_refs(payload,explicit_refs):
    result=list(explicit_refs);known={(r['type'],r['id']):r['revision'] for r in result}
    proposed=[]
    for hint in payload['alias_context']['candidates']['items']:
        proposed.extend((dict(type='entity',id=hint['entity_id'],revision=hint['entity_revision']),dict(type='source',id=hint['alias_source_id'],revision=hint['aliases_revision'])))
    for ref in sorted(proposed,key=lambda r:(r['type'],r['id'])):
        key=(ref['type'],ref['id'])
        if key in known:
            if known[key]!=ref['revision']:fail('IMPORT_INTEGRITY','Extraction context has conflicting native revisions.')
        else:known[key]=ref['revision'];result.append(ref)
    if len(result)>100:fail('ALIAS_INVENTORY_LIMIT','Explicit entities and weak hints exceed native task references.')
    return result


def historical_shape(payload,scope,refs):
    """Validate immutable shape, not whether the old inventory is still current."""
    base=references(payload,scope);ids=payload['entity_ids']
    if not isinstance(ids,list) or len(ids)>80 or any(not isinstance(i,str) for i in ids) or ids!=sorted(set(ids)):return False
    explicit=refs[2:2+len(ids)]
    if refs[:2]!=base or [r.get('id') for r in explicit]!=ids or any(set(r)!={'type','id','revision'} or r['type']!='entity' or type(r['revision']) is not int or r['revision']<1 for r in explicit):return False
    if payload['recipe']==LEGACY:return 'alias_context' not in payload and len(refs)==len(ids)+2
    if payload['recipe'] not in (PREVIOUS,RECIPE) or set(payload)!={'source_id','source_revision','source_digest','model_revision','entity_ids','recipe','skill','alias_context'}:return False
    context=payload['alias_context']
    if not isinstance(context,dict) or set(context)!={'schema','inventory_digest','candidates'} or context['schema']!=('seraph.extraction-alias-context/1' if payload['recipe']==PREVIOUS else CONTEXT) or not isinstance(context['inventory_digest'],str) or not re.fullmatch('[0-9a-f]{64}',context['inventory_digest']):return False
    from .tool_outputs import validate
    validate('entity_source_alias_candidates',context['candidates'],arguments=dict(source_id=payload['source_id'],source_revision=payload['source_revision'],limit=hint_limit(ids)))
    expected_format='seraph.source-alias-candidates/1' if payload['recipe']==PREVIOUS else 'seraph.source-alias-candidates/2'
    if context['candidates']['schema']!=expected_format or context['candidates']['source_digest']!=payload['source_digest']:return False
    return refs==additional_refs(payload,base+explicit)


def visible(store,session,scope,payload):
    if payload.get('recipe') not in (PREVIOUS,RECIPE):return
    seen={}
    for hint in payload['alias_context']['candidates']['items']:
        key=(hint['entity_id'],hint['aliases_revision'])
        if key not in seen:
            if session is not None:seen[key]=EntityAliases(store).get(session,scope,entity_id=key[0],aliases_revision=key[1])
            else:
                row=store.db.execute('SELECT id FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,SYSTEM,key[0])).fetchone()
                if row is None:fail('IMPORT_INTEGRITY','Alias hint source is unavailable.')
                seen[key]=dict(aliases=decode(store._source(scope,row['id'],key[1])))
        value=seen[key]
        source=store.db.execute('SELECT id FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,SYSTEM,key[0])).fetchone()
        if not source or source['id']!=hint['alias_source_id'] or digest(value['aliases'])!=hint['aliases_digest'] or dict(display_alias=hint['display_alias'],normalized_alias=hint['normalized_alias']) not in value['aliases']:
            fail('IMPORT_INTEGRITY','Frozen alias hint differs from its exact historical native source.')


def current(store,scope,payload,refs):
    try:
        if not isinstance(payload,dict) or payload.get('recipe')!=RECIPE or not historical_shape(payload,scope,refs):return False
        if payload['alias_context']['inventory_digest']!=inventory(store,scope):return False
        source=store._source(scope,payload['source_id'],payload['source_revision'])
        if source['content_hash']!=payload['source_digest'] or hashlib.sha256(source['content'].encode()).hexdigest()!=payload['source_digest']:return False
        from .privacy import mask_credential_lines
        masked=mask_credential_lines(source['content'])
        for hint in payload['alias_context']['candidates']['items']:
            if source['content'][hint['start']:hint['end']]!=hint['quote'] or masked[hint['start']:hint['end']]!=hint['quote']:return False
        visible(store,None,scope,payload)
        # The complete snapshot is metadata-only; claim does not rerun discovery
        # or turn a candidate into a verified endpoint.
        return True
    except (ValueError,TypeError,KeyError,RecursionError,PlatformError):return False
