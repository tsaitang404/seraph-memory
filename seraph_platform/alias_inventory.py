"""Bounded usable alias heads. Stopped content is never read or disclosed."""
from .core import digest, fail
from .entity_aliases import SYSTEM, decode


def stamp(store,scope,*,max_heads=5000,max_bytes=1048576):
    rows=store.db.execute('''SELECT s.id,s.external_id,s.current_revision,e.id AS entity_id,
        EXISTS(SELECT 1 FROM forgetting_source_blocks b WHERE b.scope_id=s.scope_id AND b.source_id=s.id AND b.source_revision=s.current_revision) AS stopped
        FROM sources s LEFT JOIN entities e ON e.scope_id=s.scope_id AND e.id=s.external_id
        WHERE s.scope_id=? AND s.system=? ORDER BY s.id LIMIT ?''',(scope,SYSTEM,max_heads+1)).fetchall()
    if len(rows)>max_heads:fail('ALIAS_INVENTORY_LIMIT','Complete alias head inventory exceeds the bounded scan.')
    heads=[];used=0
    for row in rows:
        stopped=bool(row['stopped'])
        # Retain a metadata-only negative baseline for stops. A stopped source
        # must invalidate older work without blocking fresh unrelated sources.
        if not stopped:
            if row['entity_id'] is None:fail('IMPORT_INTEGRITY','Usable alias source has no scoped native entity.')
            source=store._source(scope,row['id'],row['current_revision'])
            used+=len(source['content'].encode())
            if used>max_bytes:fail('ALIAS_INVENTORY_LIMIT','Complete usable alias validation exceeds the byte budget.')
            decode(source)
        heads.append(dict(id=row['id'],entity_id=row['external_id'],revision=row['current_revision'],stopped=stopped))
    return digest(dict(policy='usable-alias-heads/1',heads=heads))
