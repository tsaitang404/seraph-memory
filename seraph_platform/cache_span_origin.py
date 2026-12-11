"""Read-only provenance of one exact cache interval, never a trust decision."""
import hashlib
from .core import fail,revision,text
from .trust import EvidenceTrust


def classify(api,session,scope_id,*,source_id,source_revision,start,end):
    source_id=text(source_id,'source_id');revision(source_revision)
    if type(start) is not int or type(end) is not int or not 0<=start<end:
        fail('INPUT_INVALID','Use a nonempty Unicode code-point interval.')
    store=api.store
    with store.transaction():
        store._authorize(session,scope_id,'read')
        original=store.get_source(session,scope_id,source_id,source_revision)['content']
        if end>len(original):fail('INPUT_INVALID','Evidence interval exceeds the exact source revision.')
        sid,version=source_id,source_revision
        archive=store.db.execute('SELECT source_id,source_revision FROM l1_archives WHERE scope_id=? AND archived_source_id=?',(scope_id,sid)).fetchone()
        if archive:
            if version!=1:fail('IMPORT_INTEGRITY','Cache archives have one immutable source revision.')
            sid,version=archive['source_id'],archive['source_revision']
            if store.get_source(session,scope_id,sid,version)['content']!=original:
                fail('IMPORT_INTEGRITY','Archive differs from its exact cache source.')
        if not store.db.execute('SELECT 1 FROM cache_revisions WHERE scope_id=? AND source_id=? AND source_revision=?',(scope_id,sid,version)).fetchone():
            fail('INPUT_INVALID','Use an existing cache source or its immutable archive.')
        trust=EvidenceTrust(store);lineage=trust.lineage(scope_id,source_id,source_revision)
        result=dict(schema='seraph.cache-evidence-span/1',source_id=source_id,source_revision=source_revision,start=start,end=end,
            characters=end-start,quote_sha256=hashlib.sha256(original[start:end].encode()).hexdigest(),
            source_model_derived=lineage['derived'],source_lineage_valid=not lineage['invalid_ancestor'],
            append_boundary_verified=False,read_only=True,model_called=False,verification_performed=False,promotion_performed=False)
        def finish(origin,derived):
            return {**result,'span_origin':origin,'span_model_derived':derived,'origin_source_id':sid,'origin_source_revision':version}
        if lineage['invalid_ancestor']:return finish('unresolved',None)
        visited=set()
        for _ in range(40):
            if (sid,version) in visited:fail('PROVENANCE_CYCLE','Cyclic cache append provenance.')
            visited.add((sid,version))
            span=api.get(session,scope_id,source_id=sid,source_revision=version)
            if span is None:
                derived=trust.lineage(scope_id,sid,version)['derived']
                return finish('model_derived' if derived else 'source_text',derived)
            result['append_boundary_verified']=True
            if start>=span['start']:return finish('agent_append',False)
            if end>span['start']:return finish('mixed',None)
            version=span['parent_source_revision']
        fail('PROVENANCE_LIMIT','Cache interval provenance exceeds the bounded review depth.')
