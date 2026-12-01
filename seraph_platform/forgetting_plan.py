"""Ephemeral signed metadata review, never a deletion permission or execution API."""
import hashlib
import hmac
import json
import math
import secrets
from .core import fail,digest,encode,identifier
from .source_lineage import SourceLineage

TARGETS='''WITH targets AS (SELECT json_extract(value,'$.source_id') source_id,
 json_extract(value,'$.source_revision') source_revision FROM json_each(:targets)),
 refs AS (SELECT a.assertion_id,a.revision assertion_revision FROM assertion_revisions a JOIN targets t
 ON t.source_id=a.source_id AND t.source_revision=a.source_revision WHERE a.scope_id=:scope
 UNION SELECT a.assertion_id,a.assertion_revision FROM assertion_evidence a JOIN targets t
 ON t.source_id=a.source_id AND t.source_revision=a.source_revision WHERE a.scope_id=:scope) '''


class ForgettingPlans:
    TTL=300
    ASSERTION_LIMIT=500
    def __init__(self,store):self.store=store;self._key=secrets.token_bytes(32)
    def _snapshot(self,session,scope,source):
        graph=SourceLineage(self.store).descendants(session,scope,source_id=source)
        targets=sorted(({'source_id':n['source_id'],'source_revision':n['source_revision']} for n in graph['nodes']),key=lambda n:(n['source_id'],n['source_revision']))
        graph['nodes']=sorted(graph['nodes'],key=lambda n:(n['source_id'],n['source_revision']))
        graph['edges']=sorted(graph['edges'],key=lambda e:(e['parent_source_id'],e['parent_source_revision'],e['child_source_id'],e['child_source_revision'],e['kind']))
        args={'scope':scope,'targets':encode(targets),'limit':self.ASSERTION_LIMIT+1}
        total=self.store.db.execute(TARGETS+'SELECT count(DISTINCT assertion_id) FROM refs',args).fetchone()[0]
        assertions=[dict(r) for r in self.store.db.execute(TARGETS+'''SELECT a.id assertion_id,a.current_revision,
            c.accepted_revision,c.revision acceptance_revision,c.status acceptance_status,count(*) affected_revisions,
            max(r.assertion_revision=a.current_revision) affects_current,
            max(CASE WHEN r.assertion_revision=c.accepted_revision THEN 1 ELSE 0 END) affects_accepted
            FROM refs r JOIN assertions a ON a.id=r.assertion_id AND a.scope_id=:scope
            LEFT JOIN acceptances c ON c.assertion_id=a.id AND c.scope_id=:scope
            GROUP BY a.id ORDER BY a.id LIMIT :limit''',args)]
        for item in assertions[:self.ASSERTION_LIMIT]:
            item['other_source_revision_links']=self.store.db.execute(TARGETS+''', links AS (
                SELECT a.source_id,a.source_revision FROM assertion_revisions a JOIN refs r
                    ON r.assertion_id=a.assertion_id AND r.assertion_revision=a.revision
                    WHERE a.scope_id=:scope AND a.assertion_id=:assertion
                UNION SELECT a.source_id,a.source_revision FROM assertion_evidence a JOIN refs r
                    ON r.assertion_id=a.assertion_id AND r.assertion_revision=a.assertion_revision
                    WHERE a.scope_id=:scope AND a.assertion_id=:assertion)
                SELECT count(*) FROM links l WHERE NOT EXISTS(SELECT 1 FROM targets t
                    WHERE t.source_id=l.source_id AND t.source_revision=l.source_revision)''',dict(args,assertion=item['assertion_id'])).fetchone()[0]
        vectors=self.store.db.execute(TARGETS+'''SELECT count(*) FROM assertion_vectors v JOIN refs r
            ON v.assertion_id=r.assertion_id AND v.assertion_revision=r.assertion_revision WHERE v.scope_id=:scope''',args).fetchone()[0]
        caches=[dict(r) for r in self.store.db.execute(TARGETS+'''SELECT DISTINCT m.id cache_id,m.current_revision,
            EXISTS(SELECT 1 FROM cache_revisions current JOIN targets t ON t.source_id=current.source_id
                AND t.source_revision=current.source_revision WHERE current.scope_id=:scope
                AND current.cache_id=m.id AND current.revision=m.current_revision) affects_current
            FROM memory_caches m WHERE m.scope_id=:scope AND (m.id IN (
                SELECT c.cache_id FROM cache_revisions c JOIN targets t ON t.source_id=c.source_id
                    AND t.source_revision=c.source_revision WHERE c.scope_id=:scope)
                OR m.id IN (SELECT c.cache_id FROM cache_compressions c JOIN targets t
                    ON t.source_id=c.archived_source_id AND t.source_revision=1 WHERE c.scope_id=:scope))
            ORDER BY m.id LIMIT 501''',args)]
        # Maps are potential sync impacts, not proof that remote text contains a target.
        maps=[dict(r) for r in self.store.db.execute(TARGETS+'''SELECT m.id mapping_id,m.revision FROM trilium_sync_maps m
            WHERE m.scope_id=:scope AND (m.id IN (SELECT s.mapping_id FROM trilium_sync_sources s JOIN targets t
                ON t.source_id=s.source_id WHERE s.scope_id=:scope) OR m.entity_id IN (
                SELECT json_extract(a.body_json,'$.subject_id') FROM assertion_revisions a JOIN refs r
                    ON a.assertion_id=r.assertion_id AND a.revision=r.assertion_revision WHERE a.scope_id=:scope
                UNION SELECT json_extract(a.body_json,'$.object_entity_id') FROM assertion_revisions a JOIN refs r
                    ON a.assertion_id=r.assertion_id AND a.revision=r.assertion_revision WHERE a.scope_id=:scope))
            ORDER BY m.id LIMIT 501''',args)]
        blocked=[]
        if graph['truncated']:blocked.append('LINEAGE_INCOMPLETE')
        if total>self.ASSERTION_LIMIT:blocked.append('ASSERTION_LIMIT')
        if len(caches)>500:blocked.append('CACHE_LIMIT')
        if len(maps)>500:blocked.append('MAPPING_LIMIT')
        watermark=self.store.db.execute('SELECT coalesce(max(sequence),0) FROM outbox WHERE scope_id=? AND event_type NOT IN ("forgetting.request.recorded","forgetting.request.cancelled")',(scope,)).fetchone()[0]
        return {'scope_id':scope,'source_id':source,'targets':targets,'lineage':graph,'scope_event_watermark':watermark,
            'total_assertions':total,'assertions':assertions[:self.ASSERTION_LIMIT],
            'source_linked_vectors':vectors,'related_l1_caches':caches[:500],'potential_trilium_mappings':maps[:500],
            'blockers':blocked,'shared_evidence_requires_manual_review':any(a['other_source_revision_links'] for a in assertions[:self.ASSERTION_LIMIT]),
            'proposed_boundary':'exact_listed_source_revisions_in_current_core','entities':'preserve_shared_entities',
            'unresolved':['historical_unrecorded_restores','free_text_copies','agent_contexts','external_mirror_contents','backups','provider_retention'],
            'execution_available':False,'deletion_authorized':False,'physical_deletion_performed':False}
    def _signature(self,review):return hmac.new(self._key,encode(review).encode(),hashlib.sha256).hexdigest()
    def preview(self,session,scope_id,*,source_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'maintenance')
            snapshot=self._snapshot(session,scope_id,source_id);now=self.store.clock()
            review={'schema':'seraph.forgetting-review/1','review_id':identifier(),'principal_id':session.principal_id,
                'scope_id':scope_id,'source_id':source_id,'observed_at':now,'expires_at':now+self.TTL,
                'snapshot':snapshot,'snapshot_digest':digest(snapshot),'authorization_semantics':'metadata_review_only_not_deletion'}
            return dict(review,review_signature=self._signature(review))
    def check(self,session,scope_id,*,review):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'maintenance')
            try:
                if not isinstance(review,dict) or len(encode(review))>500000:raise ValueError()
                signed=dict(review);signature=signed.pop('review_signature')
                if not isinstance(signature,str) or not hmac.compare_digest(signature,self._signature(signed)):raise ValueError()
                if signed['scope_id']!=scope_id or signed['principal_id']!=session.principal_id or signed['schema']!='seraph.forgetting-review/1':raise ValueError()
                observed,expires=signed['observed_at'],signed['expires_at'];now=self.store.clock()
                if any(type(v) not in (float,int) or not math.isfinite(v) for v in (observed,expires)):raise ValueError()
                if expires-observed!=self.TTL or now<observed:raise ValueError()
            except (ValueError,TypeError,KeyError,RecursionError):fail('FORGETTING_REVIEW_INVALID','Use the original metadata review from this service process and identity')
            if now>=expires:fail('FORGETTING_REVIEW_EXPIRED','Review expired; preview the current metadata again')
            current=self._snapshot(session,scope_id,signed['source_id'])
            matches=hmac.compare_digest(digest(current),signed['snapshot_digest'])
            return {'review_id':signed['review_id'],'matches_current_metadata':matches,
                'reason':'UNCHANGED' if matches else 'METADATA_CHANGED','current_blockers':current['blockers'],
                'execution_available':False,'deletion_authorized':False,'writes_performed':False,'network_request_made':False}
