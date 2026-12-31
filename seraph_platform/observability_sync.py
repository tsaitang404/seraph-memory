"""Metadata-only projection history, fenced by the caller's visible L1 set."""
from .core import fail
from .source_blocks import blocked


def snapshot(store, scope_id, cache_ids, allowed_instances, *, instance_id=None, start=None, end=None,
             unbound_cache_ids=None, admin=False):
    if unbound_cache_ids is None:
        unbound_cache_ids = set()
    def in_period(at):
        return (start is None or at >= start) and (end is None or at < end)

    def visible_owner(owner):
        return (owner is None or owner in allowed_instances) and (instance_id is None or owner == instance_id)

    events = []
    conflicts = set()
    documents = []
    for cache_id in sorted(cache_ids):
        rows = store.db.execute("""SELECT id,source_id,instance_id FROM plugin_documents
            WHERE scope_id=? AND cache_id=? ORDER BY id""", (scope_id, cache_id)).fetchall()
        for doc in rows:
            if not visible_owner(doc['instance_id']):
                continue
            if doc['instance_id'] is None and not admin and cache_id not in unbound_cache_ids:
                continue
            documents.append(doc['id'])
            baselines = store.db.execute("""SELECT revision,state,created_at FROM plugin_document_baselines
                WHERE scope_id=? AND document_id=? ORDER BY revision LIMIT 501""", (scope_id, doc['id'])).fetchall()
            attempts = store.db.execute("""SELECT a.id,a.instance_id,a.platform_source_revision,a.created_at,
                    j.state AS job_state,j.error_code,r.state AS result_state,r.created_at AS result_at
                FROM plugin_sync_attempts a JOIN jobs j ON j.id=a.job_id AND j.scope_id=a.scope_id
                LEFT JOIN plugin_sync_results r ON r.attempt_id=a.id AND r.scope_id=a.scope_id
                WHERE a.scope_id=? AND a.document_id=? ORDER BY a.created_at,a.id LIMIT 501""",
                (scope_id, doc['id'])).fetchall()
            if len(baselines) > 500 or len(attempts) > 500:
                fail('LIMIT_EXCEEDED', 'Too many projection records for one document.')
            for baseline in baselines:
                if not in_period(baseline['created_at']):
                    continue
                if baseline['state'] == 'conflict':
                    conflicts.add(doc['id'])
                events.append({'kind': 'document_baseline', 'document_id': doc['id'], 'cache_id': cache_id,
                               'revision': baseline['revision'], 'state': baseline['state'],
                               'at': baseline['created_at'], 'operation_instance_id': None,
                               'attribution': 'current_document_binding'})
            for attempt in attempts:
                if not visible_owner(attempt['instance_id']) or blocked(store,scope_id,doc['source_id'],attempt['platform_source_revision']):
                    continue
                # A delivery result belongs to its actual observation time;
                # a pending attempt belongs to its launch time. Neither is a source edit.
                at = attempt['result_at'] if attempt['result_state'] else attempt['created_at']
                if not in_period(at):
                    continue
                state = attempt['result_state'] or attempt['job_state']
                if state == 'conflict':
                    conflicts.add(doc['id'])
                events.append({'kind': 'projection_delivery', 'document_id': doc['id'], 'cache_id': cache_id,
                               'attempt_id': attempt['id'], 'source_revision': attempt['platform_source_revision'],
                               'state': state, 'job_state': attempt['job_state'], 'at': at,
                               'operation_instance_id': attempt['instance_id'],
                               'attribution': 'recorded_instance' if attempt['instance_id'] else 'unattributed'})
    if len(events) > 5000:
        fail('LIMIT_EXCEEDED', 'Narrow the projection history period.')
    events.sort(key=lambda e: (e['at'],e['document_id'],e['kind']))
    deliveries = [e for e in events if e['kind'] == 'projection_delivery']
    return {'summary': {'documents': len(set(documents)), 'baseline_events': len(events)-len(deliveries),
                        'delivery_attempts': len(deliveries), 'synced': sum(e['state']=='synced' for e in deliveries),
                        'failed': sum(e['state']=='failed' for e in deliveries),
                        'pending': sum(e['state'] in ('queued','running','retry_wait') for e in deliveries),
                        'conflict_documents': len(conflicts)},
            'events': events,
            'definition': 'Projection records are separate from source changes. Attempts deduplicate by stable attempt ID, not job retries. Result state takes precedence over job state; failed job state remains available. Baselines have current-document attribution only.'}
