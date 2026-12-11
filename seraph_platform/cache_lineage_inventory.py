"""Read-only reverse lookup of legacy hash-keyed restore metadata, with a budget."""
import json
from .core import digest
from .cache_lineage import SYSTEM


def _metadata_object(pairs):
    result=dict(pairs)
    if len(result)!=len(pairs):raise ValueError()
    return result


def restore_edges(store,scope,budget):
    candidates=store.db.execute('''SELECT DISTINCT source_id,source_revision FROM cache_revisions
        WHERE scope_id=? ORDER BY source_id,source_revision LIMIT ?''',(scope,budget+1)).fetchall()
    limited=len(candidates)>budget
    keys={digest([r['source_id'],r['source_revision']]):(r['source_id'],r['source_revision']) for r in candidates[:budget]}
    reverse={};invalid=False
    # Batches keep SQL parameter counts bounded on older SQLite builds too.
    values=list(keys)
    for start in range(0,len(values),200):
        batch=values[start:start+200]
        rows=store.db.execute('''SELECT s.external_id,CASE WHEN length(r.content)<=4000 THEN r.content ELSE NULL END content FROM sources s JOIN source_revisions r
            ON r.source_id=s.id AND r.revision=s.current_revision AND r.scope_id=s.scope_id
            WHERE s.scope_id=? AND s.system=? AND s.external_id IN ('''+','.join('?' for _ in batch)+')',(scope,SYSTEM,*batch)).fetchall()
        for row in rows:
            try:
                if len(row['content'])>4000:raise ValueError()
                metadata=json.loads(row['content'],object_pairs_hook=_metadata_object)
                if not isinstance(metadata,dict) or set(metadata) not in ({'parent_source_id','parent_source_revision'},{'parent_source_id','parent_source_revision','kind'}):raise ValueError()
                if 'kind' in metadata and metadata['kind'] not in ('original','summary','append'):raise ValueError()
                parent=(metadata['parent_source_id'],metadata['parent_source_revision'])
                if not isinstance(parent[0],str) or not 1<=len(parent[0])<=200 or type(parent[1]) is not int or parent[1]<1:raise ValueError()
                if not store.db.execute('SELECT 1 FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,*parent)).fetchone():raise ValueError()
            except (ValueError,TypeError,RecursionError):
                invalid=True;continue
            child=keys[row['external_id']]
            reverse.setdefault(parent,[]).append({'child':child[0],'version':child[1],'kind':'l1_append' if metadata.get('kind')=='append' else 'l1_restore'})
    for edges in reverse.values():edges.sort(key=lambda r:(r['child'],r['version']))
    return reverse,{'cache_revisions_scanned':min(len(candidates),budget),'scan_limit':budget,
        'scan_limited':limited,'invalid_metadata':invalid,'metadata_semantics':'current_controlled_restore_metadata'}
