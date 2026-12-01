"""Bounded downstream provenance inventory; history is not deletion permission."""
from collections import deque
from .core import fail,text

# Reverse the explicit provenance links. Historical attestations are included
# conservatively even when a later attestation no longer names that parent.
CHILDREN='''SELECT DISTINCT child,version,kind FROM (
 SELECT a.source_id child,a.source_revision version,'attestation' kind
 FROM source_attestations a,json_each(a.parents_json) p WHERE a.scope_id=:scope
 AND json_extract(p.value,'$.source_id')=:source AND json_extract(p.value,'$.source_revision')=:revision
 UNION SELECT archived_source_id,1,'l1_archive' FROM l1_archives
 WHERE scope_id=:scope AND source_id=:source AND source_revision=:revision
 UNION SELECT m.source_id,c.to_source_revision,'l1_compression' FROM cache_compressions c
 JOIN memory_caches m ON m.id=c.cache_id AND m.scope_id=c.scope_id
 WHERE c.scope_id=:scope AND c.archived_source_id=:source AND :revision=1
 UNION SELECT source_id,source_revision,'legacy_ingress' FROM legacy_http_revisions
 WHERE scope_id=:scope AND parent_source_id=:source AND parent_source_revision=:revision
) ORDER BY child,version,kind LIMIT :limit'''


class SourceLineage:
    def __init__(self,store):self.store=store
    def descendants(self,session,scope_id,*,source_id,max_nodes=100,max_edges=300,max_depth=10,max_restore_candidates=1000):
        source_id=text(source_id,'source_id')
        for value,ceiling in ((max_nodes,500),(max_edges,2000),(max_depth,40),(max_restore_candidates,10000)):
            if type(value) is not int or not 1<=value<=ceiling:fail('INPUT_INVALID','Use bounded node, edge and depth limits')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'maintenance')
            if not self.store.db.execute('SELECT 1 FROM sources WHERE id=? AND scope_id=?',(source_id,scope_id)).fetchone():fail('NOT_FOUND','Source is unavailable in this space')
            roots=self.store.db.execute('SELECT revision FROM source_revisions WHERE scope_id=? AND source_id=? ORDER BY revision LIMIT ?',(scope_id,source_id,max_nodes+1)).fetchall()
            from .cache_lineage_inventory import restore_edges
            restored,restore_scan=restore_edges(self.store,scope_id,max_restore_candidates)
            nodes={};edges=[];reasons=set();queue=deque()
            if restore_scan['scan_limited']:reasons.add('restore_scan_limit')
            if restore_scan['invalid_metadata']:reasons.add('invalid_restore_metadata')
            for row in roots[:max_nodes]:
                key=(source_id,row[0]);nodes[key]=0;queue.append(key)
            if len(roots)>max_nodes:reasons.add('root_revision_limit')
            while queue:
                key=queue.popleft();depth=nodes[key]
                rows=self.store.db.execute(CHILDREN,dict(scope=scope_id,source=key[0],revision=key[1],limit=max_edges-len(edges)+1)).fetchall()
                rows=sorted([*rows,*restored.get(key,[])],key=lambda r:(r['child'],r['version'],r['kind']))
                for row in rows:
                    child=(row['child'],row['version'])
                    if len(edges)>=max_edges:reasons.add('edge_limit');break
                    if child not in nodes:
                        if depth>=max_depth:reasons.add('depth_limit');continue
                        if len(nodes)>=max_nodes:reasons.add('node_limit');continue
                        # Broken/cross-space links must never appear as valid descendants.
                        if not self.store.db.execute('SELECT 1 FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope_id,*child)).fetchone():
                            reasons.add('unavailable_link');continue
                        nodes[child]=depth+1;queue.append(child)
                    edges.append({'parent_source_id':key[0],'parent_source_revision':key[1],
                        'child_source_id':child[0],'child_source_revision':child[1],'kind':row['kind']})
                if len(edges)>=max_edges and queue:reasons.add('edge_limit');break
            adjacency={key:set() for key in nodes}
            for edge in edges:adjacency[(edge['parent_source_id'],edge['parent_source_revision'])].add((edge['child_source_id'],edge['child_source_revision']))
            # Iterative DFS distinguishes a diamond/shared child from a cycle.
            colors={};cycle=False
            for start in nodes:
                if colors.get(start):continue
                colors[start]=1;stack=[(start,iter(adjacency[start]))]
                while stack:
                    key,children=stack[-1];child=next(children,None)
                    if child is None:colors[key]=2;stack.pop();continue
                    if colors.get(child)==1:cycle=True
                    elif not colors.get(child):colors[child]=1;stack.append((child,iter(adjacency[child])))
            return {'schema':'seraph.source-descendants/1','source_id':source_id,
                'nodes':[{'source_id':key[0],'source_revision':key[1],'depth':depth} for key,depth in nodes.items()],
                'edges':edges,'truncated':bool(reasons),'truncation_reasons':sorted(reasons),'cycle_detected':cycle,'cycle_detection_scope':'returned_edges_only',
                'coverage':{'explicit_attestation_history':True,'l1_archives':True,'l1_compression':True,'legacy_ingress':True,
                    'cache_restore_links':'bounded_current_metadata_scan','historical_unrecorded_restores':'unknown','historical_restore_metadata':'not_inspected','free_text_copies':'unknown','external_copies':'not_inspected'},
                'restore_inventory':restore_scan,'history_semantics':'any_recorded_parent_link_not_current_validity','snapshot_semantics':'single_core_observation',
                'deletion_plan':False,'deletion_authorized':False,'writes_performed':False,'network_request_made':False}
