"""Read-only, metadata-only dependency inventory. No deletion authorization."""
from .core import fail,text

# Include both primary provenance and supplemental evidence, including history.
REFS='''WITH refs AS (
 SELECT assertion_id,revision assertion_revision FROM assertion_revisions WHERE scope_id=:scope AND source_id=:source
 UNION SELECT assertion_id,assertion_revision FROM assertion_evidence WHERE scope_id=:scope AND source_id=:source
) '''


class Forgetting:
    def __init__(self,store):self.store=store
    def source_impact(self,session,scope_id,*,source_id,after='',limit=25):
        source_id=text(source_id,'source_id')
        if not isinstance(after,str) or len(after)>200 or type(limit) is not int or not 1<=limit<=100:
            fail('INPUT_INVALID','Use an assertion cursor and a page size from 1 to 100')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'maintenance')
            source=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope_id,source_id)).fetchone()
            if source is None:fail('NOT_FOUND','Source is unavailable in this space')
            params={'scope':scope_id,'source':source_id,'after':after,'limit':limit+1}
            def scalar(sql):return self.store.db.execute(REFS+sql,params).fetchone()[0]
            total=scalar('SELECT count(DISTINCT assertion_id) FROM refs')
            rows=self.store.db.execute(REFS+'''SELECT a.id assertion_id,a.current_revision,
                c.accepted_revision,c.revision acceptance_revision,c.status acceptance_status,
                count(*) referenced_revisions,
                max(r.assertion_revision=a.current_revision) current_revision_references_source,
                max(CASE WHEN c.accepted_revision=r.assertion_revision THEN 1 ELSE 0 END) accepted_revision_references_source
                FROM refs r JOIN assertions a ON a.id=r.assertion_id AND a.scope_id=:scope
                LEFT JOIN acceptances c ON c.assertion_id=a.id AND c.scope_id=:scope
                WHERE a.id>:after GROUP BY a.id ORDER BY a.id LIMIT :limit''',params).fetchall()
            items=[]
            for row in rows[:limit]:
                item=dict(row)
                # Distinct source IDs are links, not independent provenance roots.
                item['other_source_links']=self.store.db.execute('''SELECT count(DISTINCT source_id) FROM (
                    SELECT source_id FROM assertion_revisions WHERE scope_id=? AND assertion_id=?
                    UNION SELECT source_id FROM assertion_evidence WHERE scope_id=? AND assertion_id=?) WHERE source_id<>?''',
                    (scope_id,row['assertion_id'],scope_id,row['assertion_id'],source_id)).fetchone()[0]
                items.append(item)
            vectors=scalar('''SELECT count(*) FROM assertion_vectors v JOIN refs r ON r.assertion_id=v.assertion_id
                AND r.assertion_revision=v.assertion_revision WHERE v.scope_id=:scope''')
            maps=scalar('''SELECT count(DISTINCT m.id) FROM trilium_sync_maps m WHERE m.scope_id=:scope AND (
                m.id IN (SELECT mapping_id FROM trilium_sync_sources WHERE scope_id=:scope AND source_id=:source)
                OR m.entity_id IN (SELECT json_extract(a.body_json,'$.subject_id') FROM assertion_revisions a JOIN refs r
                    ON a.assertion_id=r.assertion_id AND a.revision=r.assertion_revision WHERE a.scope_id=:scope
                    UNION SELECT json_extract(a.body_json,'$.object_entity_id') FROM assertion_revisions a JOIN refs r
                    ON a.assertion_id=r.assertion_id AND a.revision=r.assertion_revision WHERE a.scope_id=:scope))''')
            caches=self.store.db.execute('''SELECT count(DISTINCT cache_id) FROM (
                SELECT cache_id FROM cache_revisions WHERE scope_id=? AND source_id=?
                UNION SELECT cache_id FROM cache_compressions WHERE scope_id=? AND archived_source_id=?)''',
                (scope_id,source_id,scope_id,source_id)).fetchone()[0]
            return {'schema':'seraph.source-forgetting-impact/1','source_id':source_id,'current_source_revision':source[0],
                'source_revision_count':self.store.db.execute('SELECT count(*) FROM source_revisions WHERE scope_id=? AND source_id=?',(scope_id,source_id)).fetchone()[0],
                'total_assertions':total,'items':items,'next_after':items[-1]['assertion_id'] if len(rows)>limit else None,
                'known_source_linked_vectors':vectors,'known_related_trilium_mappings':maps,'known_related_l1_caches':caches,
                'coverage':{'direct_core_references':True,'historical_revisions':True,'transitive_lineage':'not_traversed',
                    'free_text_copies':'unknown','agent_contexts':'unknown','plugin_mirror_content':'not_inspected',
                    'backups':'not_inspected','model_provider_retention':'unknown','shared_external_readers':'unknown'},
                'snapshot_semantics':'current_observation_per_page','deletion_plan':False,'deletion_authorized':False,
                'writes_performed':False,'network_request_made':False,'physical_deletion_performed':False}
