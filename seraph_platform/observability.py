"""Read-only, scope-fenced observability over retained L1 source versions.

An instance binding describes the current projection; it does not attest that
historical source changes were performed by that instance.
"""
from .core import fail
from .source_blocks import blocked


def snapshot(store, session, scope_id, *, instance_id=None, start=None, end=None):
    """Return bounded metadata and drilldown, without source or query bodies.

    Interval is [start, end) in Unix seconds. Source version counts exclude
    cache policy-only revisions and count each source revision once per scope.
    """
    if any(type(value) not in (int, float) or not 0 <= value < 1e12
           for value in (start, end) if value is not None):
        fail('INPUT_INVALID', 'Time boundaries must be Unix seconds.')
    if start is not None and end is not None and start >= end:
        fail('INPUT_INVALID', 'Time interval must be increasing.')
    if instance_id is not None and (not isinstance(instance_id, str) or not instance_id or len(instance_id) > 128):
        fail('INPUT_INVALID', 'Invalid instance ID.')
    with store.transaction():
        store._authorize(session, scope_id, 'read')
        if instance_id is not None:
            instance = store.db.execute('SELECT principal_id FROM hermes_instances WHERE scope_id=? AND id=?',
                                        (scope_id, instance_id)).fetchone()
            if instance is None:
                fail('NOT_FOUND', 'Instance unavailable.')
            # Scope grants do not imply access to another instance's private view.
            principal = store._principal(session)
            if not principal['admin'] and instance['principal_id'] != session.principal_id:
                fail('ACCESS_DENIED', 'Instance unavailable.')
        bindings = store.db.execute('''SELECT cache_id,instance_id FROM plugin_documents
            WHERE scope_id=? AND cache_id IS NOT NULL AND instance_id IS NOT NULL''', (scope_id,)).fetchall()
        owners = {}
        for row in bindings:
            owners.setdefault(row['cache_id'], set()).add(row['instance_id'])
        principal = store._principal(session)
        allowed_instances = {row['id'] for row in store.db.execute(
            'SELECT id FROM hermes_instances WHERE scope_id=? AND (?=1 OR principal_id=?)',
            (scope_id, principal['admin'], session.principal_id))}
        selected = {key for key, ids in owners.items() if ids & allowed_instances}
        if instance_id is not None:
            selected = {key for key in selected if instance_id in owners[key]}
        # Unbound caches are visible in a scope-wide view, with no inferred owner.
        caches = store.db.execute('SELECT id,name,source_id,current_revision FROM memory_caches WHERE scope_id=? ORDER BY id',
                                  (scope_id,)).fetchall()
        if len(caches) > 1000:
            fail('LIMIT_EXCEEDED', 'Narrow the scope before requesting observability.')
        items = []
        changes = []
        linked = set()
        for cache in caches:
            cid = cache['id']
            if (instance_id is not None and cid not in selected) or (cid in owners and cid not in selected):
                continue
            head_source = store.db.execute('''SELECT source_revision FROM cache_revisions
                WHERE scope_id=? AND cache_id=? AND revision=?''',
                (scope_id, cid, cache['current_revision'])).fetchone()
            if head_source is None or blocked(store, scope_id, cache['source_id'], head_source['source_revision']):
                continue
            revisions = store.db.execute('''SELECT r.revision,r.source_revision,r.created_at,
                    s.recorded_at,length(s.content) AS characters
                FROM cache_revisions r JOIN source_revisions s
                  ON s.source_id=r.source_id AND s.revision=r.source_revision AND s.scope_id=r.scope_id
                WHERE r.scope_id=? AND r.cache_id=? ORDER BY r.revision''', (scope_id, cid)).fetchall()
            if len(revisions) > 5000:
                fail('LIMIT_EXCEEDED', 'Too many cache revisions for one response.')
            unique = {}
            for row in revisions:
                if not blocked(store, scope_id, cache['source_id'], row['source_revision']):
                    unique.setdefault(row['source_revision'], row)
            ordered = sorted(unique.values(), key=lambda row: row['source_revision'])
            prev = None
            for row in ordered:
                timestamp = row['recorded_at']
                if (start is None or timestamp >= start) and (end is None or timestamp < end):
                    delta = (row['characters'] if row['source_revision'] == 1 else
                             row['characters'] - prev['characters'] if prev and prev['source_revision'] == row['source_revision'] - 1 else None)
                    changes.append({'cache_id': cid, 'source_id': cache['source_id'],
                                    'source_revision': row['source_revision'], 'at': timestamp,
                                    'characters': row['characters'], 'delta_characters': delta})
                    linked.add((cache['source_id'], row['source_revision']))
                prev = row
            items.append({'cache_id': cid, 'name': cache['name'],
                          'current_cache_revision': cache['current_revision'],
                          'current_source_revision': ordered[-1]['source_revision'] if ordered else None,
                          'current_characters': ordered[-1]['characters'] if ordered else None,
                          'bound_instance_ids': sorted(owners.get(cid, set()) & allowed_instances),
                          'attribution': 'current_binding' if cid in owners else 'unattributed'})
        # Each stable L2 ID is counted once, even if multiple source versions
        # contributed evidence or the same cache was bound to two instances.
        assertion_ids = set()
        for source_id, source_revision in linked:
            assertion_ids.update(row['assertion_id'] for row in store.db.execute('''
                SELECT assertion_id FROM assertion_evidence
                WHERE scope_id=? AND source_id=? AND source_revision=?''',
                (scope_id, source_id, source_revision)))
        changes.sort(key=lambda row: (row['at'], row['cache_id'], row['source_revision']))
        return {'scope_id': scope_id, 'instance_id': instance_id,
                'period': {'start': start, 'end': end},
                'attribution_note': 'Instance bindings are current projections, not historical operation attribution.',
                'summary': {'l1_files': len(items), 'source_change_events': len(changes),
                            'distinct_source_versions': len(linked), 'distinct_l2_candidates': len(assertion_ids)},
                'files': items, 'source_changes': changes, 'l2_candidate_ids': sorted(assertion_ids)}
