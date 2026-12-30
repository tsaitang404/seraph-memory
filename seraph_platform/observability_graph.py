"""Bounded graph change events for the wholly visible source cohort.

These are retained revision events, not a reconstruction of historical recall
or historical ownership. No names, assertion bodies, or operation reasons leave
this module.
"""
import json
from collections import Counter

from .core import fail
from .observability_quality import visible_candidate_ids


def snapshot(store, scope_id, candidate_ids, source_versions, *, start=None, end=None):
    ids = visible_candidate_ids(store, scope_id, candidate_ids, source_versions)
    if len(ids) > 500:
        fail('LIMIT_EXCEEDED', 'Narrow the source cohort for graph history.')
    events = []
    entity_ids = set()

    def in_period(at):
        return (start is None or at >= start) and (end is None or at < end)

    for aid in sorted(ids):
        revisions = store.db.execute('''SELECT revision,body_json,recorded_at FROM assertion_revisions
            WHERE scope_id=? AND assertion_id=? ORDER BY revision LIMIT 501''', (scope_id, aid)).fetchall()
        if len(revisions) > 500:
            fail('LIMIT_EXCEEDED', 'Too many graph revisions for one candidate.')
        relations = []
        for revision in revisions:
            body = json.loads(revision['body_json'])
            subject, target = body.get('subject_id'), body.get('object_entity_id')
            if not (subject and target and body.get('predicate')):
                continue
            relations.append(revision)
            entity_ids.update((subject, target))
            if in_period(revision['recorded_at']):
                events.append({'kind': 'relation_revision', 'layer': 'L2', 'id': aid,
                               'revision': revision['revision'], 'at': revision['recorded_at'],
                               'change': 'added' if len(relations) == 1 else 'updated'})
        # Acceptance history is an event stream, rather than the current L3
        # state. Only relations at an exact accepted assertion revision qualify.
        relation_revisions = {row['revision'] for row in relations}
        if relation_revisions:
            history = store.db.execute('''SELECT revision,accepted_revision,status,recorded_at
                FROM acceptance_history WHERE scope_id=? AND assertion_id=?
                ORDER BY revision LIMIT 501''', (scope_id, aid)).fetchall()
            if len(history) > 500:
                fail('LIMIT_EXCEEDED', 'Too much acceptance history for graph history.')
            for row in history:
                if row['accepted_revision'] in relation_revisions and in_period(row['recorded_at']):
                    events.append({'kind': 'relation_acceptance', 'layer': 'L3', 'id': aid,
                                   'revision': row['revision'], 'at': row['recorded_at'],
                                   'change': row['status']})
    if len(entity_ids) > 1000:
        fail('LIMIT_EXCEEDED', 'Too many graph endpoints for this cohort.')
    for eid in sorted(entity_ids):
        rows = store.db.execute('''SELECT revision,recorded_at FROM entity_revisions
            WHERE scope_id=? AND entity_id=? ORDER BY revision LIMIT 501''', (scope_id, eid)).fetchall()
        if len(rows) > 500:
            fail('LIMIT_EXCEEDED', 'Too much entity history for this cohort.')
        for row in rows:
            if in_period(row['recorded_at']):
                events.append({'kind': 'entity_revision', 'layer': None, 'id': eid,
                               'revision': row['revision'], 'at': row['recorded_at'],
                               'change': 'added' if row['revision'] == 1 else 'updated'})
    if len(events) > 5000:
        fail('LIMIT_EXCEEDED', 'Narrow the time range for graph events.')
    events.sort(key=lambda e: (e['at'], e['kind'], e['id'], e['revision']))
    counts = Counter((event['kind'], event['change']) for event in events)
    return {'events': events, 'event_counts': [
        {'kind': kind, 'change': change, 'count': count}
        for (kind, change), count in sorted(counts.items())],
        'period': {'start': start, 'end': end},
        'definition': 'Retained entity revisions, relation assertion revisions and relation acceptance events in [start,end), linked to candidates whose complete retained evidence is visible now. Shared IDs are counted once. Current instance bindings restrict visibility; historical ownership, withdrawn evidence membership and historical recall state cannot be reconstructed.'}
