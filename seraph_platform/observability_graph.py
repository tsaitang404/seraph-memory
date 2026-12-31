"""Bounded retained graph structure for a wholly visible source cohort.

Snapshots preserve original assertion endpoints. They do not reconstruct old
recall eligibility, evidence attachment times or canonical identity meanings.
No names, assertion text or operation reasons leave this module.
"""
import json
from collections import Counter

from .core import fail
from .observability_quality import visible_candidate_ids
from .privacy import credential_like, credential_like_json


MAX_IDS = 500
MAX_REVISIONS = 500
MAX_EVENTS = 5000


def _history(store, sql, args):
    rows = store.db.execute(sql + ' LIMIT ?', (*args, MAX_REVISIONS + 1)).fetchall()
    if len(rows) > MAX_REVISIONS:
        fail('LIMIT_EXCEEDED', 'Too much retained graph history; narrow the cohort.')
    return rows


def _relation(row):
    body = json.loads(row['body_json'])
    if credential_like_json(body, row['body_json']):
        return None
    subject, target, predicate = (body.get(key) for key in ('subject_id', 'object_entity_id', 'predicate'))
    if not (subject and target and predicate):
        return None
    return {'revision': row['revision'], 'subject_id': subject,
            'object_entity_id': target, 'type': predicate}


def _type_counts(items):
    counts = Counter(item['type'] for item in items)
    return [{'type': key, 'count': counts[key]} for key in sorted(counts, key=lambda v: v or '')]


def _changes(before, after):
    left, right = ({item['id']: item for item in items} for items in (before, after))
    return {'added': [right[key] for key in sorted(right.keys() - left.keys())],
            'removed': [left[key] for key in sorted(left.keys() - right.keys())],
            'updated': [{'id': key, 'before': left[key], 'after': right[key]}
                        for key in sorted(left.keys() & right.keys()) if left[key] != right[key]],
            'net': len(right) - len(left)}


def snapshot(store, scope_id, candidate_ids, source_versions, *, start=None, end=None):
    ids = visible_candidate_ids(store, scope_id, candidate_ids, source_versions)
    now = store.clock()
    events, entity_ids, assertions, acceptances = [], set(), {}, {}

    def in_period(at):
        return at <= now and (start is None or at >= start) and (end is None or at < end)

    def append(event):
        if len(events) >= MAX_EVENTS:
            fail('LIMIT_EXCEEDED', 'Narrow the time range for graph events.')
        events.append(event)

    for aid in sorted(ids):
        revisions = _history(store, '''SELECT revision,body_json,recorded_at FROM assertion_revisions
            WHERE scope_id=? AND assertion_id=? ORDER BY revision''', (scope_id, aid))
        # Match native graph privacy handling. Do not expose protected predicates
        # or derive removals/acceptance counts from a protected body.
        if any(credential_like_json(json.loads(row['body_json']), row['body_json']) for row in revisions):
            continue
        # Text-only candidates never consume the graph relation budget. Keep
        # histories that once had a relation so later removals remain visible.
        if not any(_relation(row) for row in revisions):
            continue
        if len(assertions) >= MAX_IDS:
            fail('LIMIT_EXCEEDED', 'Narrow the source cohort for graph history.')
        assertions[aid] = revisions
        previous = None
        by_revision = {}
        for row in revisions:
            relation = _relation(row)
            by_revision[row['revision']] = relation
            if relation:
                entity_ids.update((relation['subject_id'], relation['object_entity_id']))
            if in_period(row['recorded_at']) and (relation or previous):
                append({'kind': 'relation_revision', 'layer': 'L2', 'id': aid,
                        'revision': row['revision'], 'at': row['recorded_at'],
                        'type': relation['type'] if relation else previous['type'] if previous else None,
                        'change': 'removed' if relation is None else 'added' if previous is None else 'updated'})
            previous = relation
        if any(by_revision.values()):
            history = _history(store, '''SELECT revision,accepted_revision,status,recorded_at
                FROM acceptance_history WHERE scope_id=? AND assertion_id=? ORDER BY revision''', (scope_id, aid))
            acceptances[aid] = history
            for row in history:
                relation = by_revision.get(row['accepted_revision'])
                if relation and in_period(row['recorded_at']):
                    append({'kind': 'relation_acceptance', 'layer': 'L3', 'id': aid,
                            'revision': row['revision'], 'at': row['recorded_at'],
                            'type': relation['type'], 'change': row['status']})
    if len(entity_ids) > 1000:
        fail('LIMIT_EXCEEDED', 'Too many graph endpoints for this cohort.')
    entities = {}
    for eid in sorted(entity_ids):
        rows = _history(store, '''SELECT r.revision,r.recorded_at,
            (SELECT t.type_key FROM entity_type_revisions t WHERE t.scope_id=r.scope_id
             AND t.entity_id=r.entity_id AND t.revision<=r.revision ORDER BY t.revision DESC LIMIT 1) AS type_key
            FROM entity_revisions r WHERE r.scope_id=? AND r.entity_id=? ORDER BY r.revision''', (scope_id, eid))
        entities[eid] = rows
        for row in rows:
            if in_period(row['recorded_at']):
                append({'kind': 'entity_revision', 'layer': None, 'id': eid,
                        'revision': row['revision'], 'at': row['recorded_at'],
                        'type': _safe_type(row['type_key']),
                        'change': 'added' if row['revision'] == 1 else 'updated'})
        redirects = _history(store, '''SELECT revision,target_id,state,created_at FROM entity_redirect_revisions
            WHERE scope_id=? AND source_id=? ORDER BY revision''', (scope_id, eid))
        prior_target = None
        for row in redirects:
            target = row['target_id'] if row['state'] == 'active' else prior_target
            # A redirect alone never authorizes revealing a target from another
            # instance. Do not expand the endpoint cohort through redirect paths.
            if target in entity_ids and in_period(row['created_at']):
                append({'kind': 'entity_redirect', 'layer': None, 'id': eid, 'target_id': target,
                        'revision': row['revision'], 'at': row['created_at'], 'type': None,
                        'change': row['state']})
            prior_target = row['target_id']

    def at_point(cutoff, exclusive):
        def observed(at):
            return at < cutoff if exclusive else at <= cutoff

        layers = {}
        for layer in ('L2', 'L3'):
            edges = []
            for aid, revisions in sorted(assertions.items()):
                accepted = next((r for r in reversed(acceptances.get(aid, []))
                                 if observed(r['recorded_at'])), None)
                if layer == 'L2':
                    row = (next((row for row in reversed(revisions) if observed(row['recorded_at'])), None)
                           if not accepted or accepted['status'] != 'retracted' else None)
                else:
                    row = (next((r for r in revisions if r['revision'] == accepted['accepted_revision']
                                 and observed(r['recorded_at'])), None)
                           if accepted and accepted['status'] == 'accepted' else None)
                relation = _relation(row) if row else None
                if relation:
                    edges.append(dict(id=aid, **relation))
            nodes = []
            endpoint_ids = {edge[key] for edge in edges for key in ('subject_id', 'object_entity_id')}
            for eid in sorted(endpoint_ids):
                row = next((r for r in reversed(entities[eid]) if observed(r['recorded_at'])), None)
                if row is not None:
                    nodes.append({'id': eid, 'revision': row['revision'], 'type': _safe_type(row['type_key'])})
            # Incomplete retained endpoint history cannot substantiate an edge.
            present = {row['id'] for row in nodes}
            edges = [row for row in edges if {row['subject_id'], row['object_entity_id']} <= present]
            layers[layer] = {'nodes': nodes, 'edges': edges, 'node_count': len(nodes), 'edge_count': len(edges),
                             'node_type_counts': _type_counts(nodes), 'relation_type_counts': _type_counts(edges)}
        return {'as_of': cutoff, 'exclusive': exclusive, 'layers': layers}

    finish = at_point(min(now, end) if end is not None else now, end is not None and end <= now)
    beginning = at_point(start, True) if start is not None and start <= now else None
    difference = None
    if beginning is not None:
        difference = {layer: {kind: _changes(beginning['layers'][layer][kind], finish['layers'][layer][kind])
                              for kind in ('nodes', 'edges')} for layer in ('L2', 'L3')}
    events.sort(key=lambda e: (e['at'], e['kind'], e['id'], e['revision']))
    counts = Counter((event['kind'], event['change']) for event in events)
    types = Counter((event['kind'], event['layer'], event['type'], event['change']) for event in events)
    return {'events': events, 'event_counts': [
        {'kind': kind, 'change': change, 'count': count}
        for (kind, change), count in sorted(counts.items())],
        'type_event_counts': [dict(kind=kind, layer=layer, type=key, change=change, count=count)
                              for (kind, layer, key, change), count in sorted(types.items(), key=lambda v: tuple(x or '' for x in v[0]))],
        'snapshots': {'start': beginning, 'end': finish}, 'difference': difference,
        'period': {'start': start, 'end': end},
        'definition': 'Retained structure within candidates whose complete retained evidence is visible now. L2 uses the latest assertion version at the cutoff unless its last acceptance state is retracted; L3 uses the last accepted status and its exact assertion version. Nodes are original endpoints incident to those relations, not all entities or canonical merged identities. Start and historical end cutoffs exclude boundary events; live end includes now. Shared stable IDs count once. Differences compare versions, types and original endpoints, not recall eligibility. Redirect events require both endpoints in the visible cohort and do not prove a completed merge. Current instance bindings restrict visibility; historical ownership, withdrawn evidence membership, expiry and historical recall state cannot be reconstructed.'}


def _safe_type(value):
    return None if value is None or credential_like(value) else value
