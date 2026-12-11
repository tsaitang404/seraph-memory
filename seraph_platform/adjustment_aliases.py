"""Exact native name-alias dependencies, not identity proof or evidence."""
from .core import digest, PlatformError
from .entity_aliases import EntityAliases, SYSTEM, decode


def row(store, scope, key):
    return store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?', (scope, SYSTEM, key)).fetchone()


def snapshot(store, session, scope, entities, *, heads=None):
    if heads is not None:
        if (not isinstance(heads, list) or len(heads)!=len(entities)
            or any(not isinstance(h, dict) or set(h)!={'entity_id','source_id','revision','content_digest'} for h in heads)
            or {h['entity_id'] for h in heads}!=set(entities)): raise ValueError()
    captured=[]; values={}; api=EntityAliases(store)
    for key in sorted(entities):
        head=next(h for h in heads if h['entity_id']==key) if heads is not None else None
        if head is not None and (type(head['revision']) is not int or not 0<=head['revision']<2**63): raise ValueError()
        value=api.get(session, scope, entity_id=key, aliases_revision=head['revision'] if head else None)
        source=row(store, scope, key)
        item=dict(entity_id=key, source_id=source['id'] if value['revision'] else None, revision=value['revision'], content_digest=digest(value['aliases']))
        if head is not None and item!=head: raise ValueError()
        captured.append(item); values[key]=[a['display_alias'] for a in value['aliases']]
    return captured, values


def current(store, scope, heads, entities):
    try:
        if (not isinstance(heads, list) or len(heads)!=len(entities) or len(heads)>20
            or any(not isinstance(h, dict) or set(h)!={'entity_id','source_id','revision','content_digest'} for h in heads)
            or {h['entity_id'] for h in heads}!=set(entities)): return False
        for head in heads:
            if type(head['revision']) is not int or not 0<=head['revision']<2**63: return False
            source=row(store, scope, head['entity_id'])
            if head['revision']==0:
                if source is not None or head['source_id'] is not None or head['content_digest']!=digest([]): return False
            else:
                if not source or head['source_id']!=source['id'] or source['current_revision']!=head['revision']: return False
                if digest(decode(store._source(scope, source['id'], head['revision'])))!=head['content_digest']: return False
        return True
    except (ValueError, TypeError, KeyError, RecursionError, PlatformError): return False
