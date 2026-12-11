"""Native cache-span snapshots keyed by the extraction producer's exact ordinal."""
import hashlib
from .cache_append_spans import CacheAppendSpans
from .core import fail


def cache_origins(store,session,scope,payload,proposals):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Inspect extraction origins in the native commit snapshot.')
    store._authorize(session,scope,'read')
    source,version=payload['source_id'],payload['source_revision']
    direct=store.db.execute('SELECT 1 FROM cache_revisions WHERE scope_id=? AND source_id=? AND source_revision=? LIMIT 1',
        (scope,source,version)).fetchone()
    archived=store.db.execute('''SELECT 1 FROM l1_archives a JOIN cache_revisions r
        ON r.scope_id=a.scope_id AND r.source_id=a.source_id AND r.source_revision=a.source_revision
        WHERE a.scope_id=? AND a.archived_source_id=? AND ?=1 LIMIT 1''',(scope,source,version)).fetchone()
    if not direct and not archived:return None
    api=CacheAppendSpans(store)
    items=[]
    for ordinal,proposal in enumerate(proposals):
        evidence=proposal['evidence']
        origin=api.classify(session,scope,source_id=source,source_revision=version,start=evidence['start'],end=evidence['end'])
        if origin['quote_sha256']!=hashlib.sha256(evidence['quote'].encode()).hexdigest():
            fail('IMPORT_INTEGRITY','Extraction quote differs from its exact provenance interval.')
        items.append({'ordinal':ordinal,'origin':origin})
    return dict(schema='seraph.extraction-evidence-origins/1',source_id=source,source_revision=version,items=items,
        verification_performed=False,promotion_performed=False,current_truth_assessed=False)
