"""Explicit lexical evaluations and online samples, with no persisted query text.

Only the recorder writes. Normal retrieval and metric reads never create samples.
Each run is private to its original caller (or the scope administrator). Current
instance ownership and complete retained evidence visibility are rechecked on read.
"""
import json
import re
from datetime import datetime, timezone
from typing import Any

from .core import PlatformError, digest, encode, fail, identifier, text
from .observability_quality import visible_candidate_ids
from .privacy import credential_like, credential_like_json
from .retrieval import Retrieval

MAX_RUNS = 2000
MAX_SAMPLES = 50


def _private_body(serialized):
    return credential_like_json(json.loads(serialized), serialized)


def _privacy_visible(store, scope, ids):
    return {aid for aid in ids if not any(_private_body(row[0]) for row in store.db.execute(
        'SELECT body_json FROM assertion_revisions WHERE scope_id=? AND assertion_id=?', (scope, aid)))}


def _visible_ids(store, scope, ids, sources):
    return _privacy_visible(store, scope, visible_candidate_ids(store, scope, ids, sources))


def _cohort(store, session, scope, instance):
    # Reuse the exact scope/instance/source authorization fence as the dashboard.
    # Its nested metric reader takes an already resolved cohort and cannot record.
    from .observability import snapshot
    return _privacy_visible(store, scope, set(snapshot(store, session, scope,
        instance_id=instance, include_recall_observations=False, _cohort_only=True)['l2_candidate_ids']))


def _instance(store, session, scope, instance):
    principal = store._authorize(session, scope, 'read')
    if instance is not None:
        row = store.db.execute('SELECT principal_id,status FROM hermes_instances WHERE scope_id=? AND id=?',
                               (scope, instance)).fetchone()
        if row is None or row['status'] != 'active' or (not principal['admin'] and row['principal_id'] != session.principal_id):
            fail('ACCESS_DENIED', 'Instance unavailable.')
    return principal


def _rank(store, session, scope, query, layer, k, visible):
    # The surrounding recorder owns the writer lock, but has changed no native
    # knowledge. Borrow a committed read-only connection so native routing
    # proofs remain valid, and filter the observation cohort before routing/K.
    from contextlib import closing
    from .retrieval import normalized
    from .coalescence_routing import CoalescenceRouting
    if not visible:
        return []
    with closing(store.open_reader()) as reader, reader.transaction(read_only=True):
        reader.verify_reader_identity()
        api = Retrieval(reader)
        terms = list(dict.fromkeys(normalized(query).split()))
        found: list[dict[str, Any]] = api._eligible(session, scope, layer, None, terms,
                              _assertion_ids=tuple(sorted(visible)))
        if layer == 'L2':
            found = CoalescenceRouting(reader).filter_l2(session, scope, found)
        found.sort(key=lambda row: (-row['score'], row['assertion_id']))
        return list(dict.fromkeys(row['assertion_id'] for row in found))[:k]

def record(store, session, scope, *, kind, samples, operation_id, instance_id=None,
           dataset_version=None, k=20, layer='L2'):
    # Validate before any filesystem effects, following the native command rule.
    if not isinstance(operation_id, str) or operation_id != operation_id.strip():
        fail('INPUT_INVALID', 'Operation ID must not contain surrounding whitespace.')
    text(operation_id, 'operation_id')
    if kind not in ('evaluation', 'online') or type(k) is not int or not 1 <= k <= 100 or layer not in ('L2', 'L3'):
        fail('INPUT_INVALID', 'Invalid observation kind, layer or K.')
    if not isinstance(samples, list) or not 1 <= len(samples) <= MAX_SAMPLES or (kind == 'online' and len(samples) != 1):
        fail('INPUT_INVALID', 'Use one online query or 1..50 evaluation queries.')
    if kind == 'evaluation':
        if not isinstance(dataset_version, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', dataset_version) or credential_like(dataset_version):
            fail('INPUT_INVALID', 'Use a short dataset version identifier, without private text.')
    elif dataset_version is not None:
        fail('INPUT_INVALID', 'An online sample is not an evaluation dataset.')
    cleaned = []
    for sample in samples:
        keys = {'query', 'expected_ids'} if kind == 'evaluation' else {'query'}
        if not isinstance(sample, dict) or set(sample) != keys:
            fail('INPUT_INVALID', 'Use query and, for evaluations, expected_ids.')
        query = sample['query']
        if not isinstance(query, str) or not query.strip() or len(query) > 500 or credential_like(query):
            fail('INPUT_INVALID', 'Use a nonempty query without credentials, at most 500 characters.')
        expected = sample.get('expected_ids')
        if kind == 'evaluation' and (not isinstance(expected, list) or len(expected) > 100 or any(
                not isinstance(aid, str) or not re.fullmatch(r'[0-9a-f-]{36}', aid) for aid in expected)):
            fail('INPUT_INVALID', 'Use at most 100 assertion UUIDs as labels.')
        cleaned.append({'query': query, 'expected_ids': sorted(set(expected)) if expected is not None else None})
    manifest = None
    key_id = None
    payload = dict(kind=kind, samples=cleaned, instance_id=instance_id, dataset_version=dataset_version, k=k, layer=layer)

    def action():
        _instance(store, session, scope, instance_id)
        visible = _cohort(store, session, scope, instance_id)
        expected_population = visible if layer == 'L2' else visible & {
            row[0] for row in store.db.execute(
                "SELECT assertion_id FROM acceptances WHERE scope_id=? AND status='accepted'", (scope,))}
        if kind == 'evaluation':
            prior = store.db.execute('''SELECT manifest_digest FROM recall_observation_runs
                WHERE scope_id=? AND principal_id=? AND instance_id IS ? AND dataset_version=? LIMIT 1''',
                (scope, session.principal_id, instance_id, dataset_version)).fetchone()
            # Pre-keyed immutable records remain readable. Comparing an old
            # commitment creates no new unkeyed query fingerprint.
            expected_manifest = manifest if prior and prior[0].startswith('keyed-query/1:') else digest(cleaned)
            if prior and prior[0] != expected_manifest:
                fail('DATASET_VERSION_CONFLICT', 'Labels or queries changed; use a new dataset version.')
        key = identifier()
        store.db.execute('INSERT INTO recall_observation_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
            (key, scope, session.principal_id, instance_id, kind, dataset_version, manifest, k, layer, store.clock(), operation_id, 'workbench'))
        for ordinal, sample in enumerate(cleaned):
            # Never silently remove unauthorized labels: doing so shrinks the
            # denominator and can turn an incomplete dataset into a high score.
            # Layer membership is independent of query matches/eligibility.
            if kind == 'evaluation' and not set(sample['expected_ids']) <= visible:
                fail('INPUT_INVALID', 'Evaluation labels must belong to the authorized knowledge set.')
            expected = sorted(set(sample['expected_ids']) & expected_population) if kind == 'evaluation' else None
            ranked = _rank(store, session, scope, sample['query'], layer, k, visible)
            store.db.execute('INSERT INTO recall_observation_samples VALUES (?,?,?,?,?)',
                (key, scope, ordinal, encode(expected) if expected is not None else None, encode(ranked)))
        # The private receipt marker binds the external secret to this database.
        # Neither the marker nor the query commitment is sent to the browser.
        return {'run_id': key, 'kind': kind, 'sample_count': len(cleaned), 'recorded_at': store.clock(),
                '_observation_key_id': key_id}

    with store.transaction():
        if store._depth != 1:
            fail('OBSERVATION_CONTEXT', 'Record observations outside an existing transaction.')
        _instance(store, session, scope, instance_id)
        principal = store._authorize(session, scope, 'write', _fresh=True)
        # Preserve exact pre-keyed retries without adding/replacing their receipt.
        # A different payload still reaches the native OPERATION_REUSED guard.
        prior = store.db.execute('''SELECT input_digest,result_json FROM operations
            WHERE workspace_id=? AND principal_id=? AND operation_id=?''',
            (principal['workspace_id'], session.principal_id, operation_id)).fetchone() if isinstance(operation_id, str) else None
        if prior and '_observation_key_id' not in json.loads(prior['result_json']) and prior['input_digest'] == digest(
                dict(kind='recall.observation', scope_id=scope, payload=payload)):
            return store._command(session, scope, 'write', operation_id, 'recall.observation', payload, action)
        from .observation_privacy import load_key, commitment
        secret, key_id = load_key(store)
        def commit(purpose):
            return commitment(secret, principal_id=session.principal_id, scope_id=scope,
                              instance_id=instance_id, purpose=purpose, value=cleaned)
        manifest = commit('dataset') if kind == 'evaluation' else None
        private_payload = dict(payload, samples=commit('command'))
        result = store._command(session, scope, 'write', operation_id, 'recall.observation', private_payload, action)
        return {key: value for key, value in result.items() if key != '_observation_key_id'}


def feedback(store, session, scope, *, run_id, useful, operation_id):
    if type(useful) is not bool:
        fail('INPUT_INVALID', 'Choose useful or not useful explicitly.')
    def action():
        row = store.db.execute('SELECT * FROM recall_observation_runs WHERE scope_id=? AND id=?', (scope, run_id)).fetchone()
        # Feedback means this caller rated their own original query, not a
        # knowledge-confidence vote or an administrator rating another caller.
        if row is None or row['principal_id'] != session.principal_id or row['kind'] != 'online':
            fail('NOT_FOUND', 'Online query unavailable.')
        _instance(store, session, scope, row['instance_id'])
        visible = _cohort(store, session, scope, row['instance_id'])
        sample = store.db.execute('SELECT ranked_ids_json FROM recall_observation_samples WHERE run_id=? AND ordinal=0', (run_id,)).fetchone()
        if not set(json.loads(sample[0])) <= visible:
            fail('NOT_FOUND', 'Online query unavailable.')
        if store.db.execute('SELECT 1 FROM recall_observation_feedback WHERE run_id=?', (run_id,)).fetchone():
            fail('FEEDBACK_RECORDED', 'This query already has feedback.')
        store.db.execute('INSERT INTO recall_observation_feedback VALUES (?,?,?,?,?,?)',
            (run_id, scope, session.principal_id, int(useful), store.clock(), operation_id))
        return {'run_id': run_id, 'feedback_recorded': True}
    return store._command(session, scope, 'write', operation_id, 'recall.feedback',
                          dict(run_id=run_id, useful=useful), action)


def _ratio(numerator, denominator):
    return dict(numerator=numerator, denominator=denominator, value=numerator / denominator if denominator else None)


def snapshot(store, session, scope, ids, sources, allowed_instances, *, instance_id=None, start=None, end=None):
    principal = store._authorize(session, scope, 'read')
    can_write = True
    try:
        store._authorize(session, scope, 'write')
    except PlatformError as error:
        if error.code not in ('NOT_FOUND', 'FORBIDDEN', 'INSUFFICIENT_SCOPE', 'SCOPE_FROZEN'):
            raise
        can_write = False
    visible = _visible_ids(store, scope, ids, sources)
    now = store.clock()
    previous = start - (end - start) if start is not None and end is not None else None
    # Apply authority before LIMIT. Hidden history must not consume the visible
    # quota or change a panel into an unavailable state. JSON membership keeps
    # the bound parameter count fixed even for a large permitted cohort.
    def read_period(lower, upper):
        return store.db.execute('''WITH visible(id) AS (SELECT value FROM json_each(?))
        SELECT r.* FROM recall_observation_runs r WHERE r.scope_id=?
        AND (?=1 OR r.principal_id=?) AND (? IS NULL OR r.instance_id=?)
        AND (r.instance_id IS NULL OR r.instance_id IN (SELECT value FROM json_each(?)))
        AND r.created_at<=? AND (? IS NULL OR r.created_at>=?) AND (? IS NULL OR r.created_at<?)
        AND EXISTS (SELECT 1 FROM recall_observation_samples s WHERE s.scope_id=r.scope_id AND s.run_id=r.id)
        AND NOT EXISTS (
            SELECT 1 FROM recall_observation_samples s WHERE s.scope_id=r.scope_id AND s.run_id=r.id
            AND (EXISTS (SELECT 1 FROM json_each(s.ranked_ids_json) j
                         WHERE j.value NOT IN (SELECT id FROM visible))
                 OR EXISTS (SELECT 1 FROM json_each(COALESCE(s.expected_ids_json,'[]')) j
                            WHERE j.value NOT IN (SELECT id FROM visible))))
        ORDER BY r.created_at,r.id LIMIT ?''',
        (encode(sorted(visible)), scope, principal['admin'], session.principal_id, instance_id, instance_id,
         encode(sorted(allowed_instances)), now,
         lower, lower, upper, upper, MAX_RUNS+1)).fetchall()
    rows = read_period(start, end)
    if len(rows) > MAX_RUNS:
        fail('LIMIT_EXCEEDED', 'Narrow the observation period.')
    previous_unavailable = None
    if previous is not None:
        prior_rows = read_period(previous, start)
        if len(prior_rows) > MAX_RUNS:
            previous_unavailable = 'too_many_observations'
        else:
            rows += prior_rows
    online, evaluations = [], []
    for row in rows:
        # Current ownership can change. Old instance selectors never retain a
        # stale owner's access. Unknown-instance observations remain unassigned.
        if row['instance_id'] is not None and row['instance_id'] not in allowed_instances:
            continue
        samples = store.db.execute('SELECT * FROM recall_observation_samples WHERE scope_id=? AND run_id=? ORDER BY ordinal LIMIT 51',
                                   (scope, row['id'])).fetchall()
        if not samples or len(samples) > MAX_SAMPLES:
            fail('OBSERVATION_INVALID', 'Observation metadata is incomplete.')
        points = []
        for sample in samples:
            expected = json.loads(sample['expected_ids_json']) if sample['expected_ids_json'] is not None else None
            ranked = json.loads(sample['ranked_ids_json'])
            # Drop a whole run rather than let hidden samples influence totals,
            # omissions, previous-period comparisons or even the sample count.
            if not set((expected or []) + ranked) <= visible:
                break
            if expected:
                hits = set(ranked[:row['k']]) & set(expected)
                points.append(dict(ordinal=sample['ordinal'], **_ratio(len(hits), len(expected)),
                                   missing_ids=sorted(set(expected)-hits), hit_ids=sorted(hits)))
        else:
            item = dict(run_id=row['id'], as_of=row['created_at'], instance_id=row['instance_id'],
                        layer=row['layer'], k=row['k'], origin=row['origin'])
            if row['kind'] == 'online':
                vote = store.db.execute('SELECT useful,created_at FROM recall_observation_feedback WHERE scope_id=? AND run_id=?',
                                        (scope, row['id'])).fetchone()
                # Controls use current ownership/authority and the actual vote,
                # even when a historical cutoff hides a later vote from metrics.
                can_feedback = can_write and row['principal_id'] == session.principal_id and vote is None
                # Feedback at a historical point follows the same [start,end)
                # cutoff; current feedback cannot rewrite an old observation.
                vote = vote if vote and vote['created_at'] <= now and (end is None or vote['created_at'] < end) else None
                online.append(dict(item, nonempty=bool(json.loads(samples[0]['ranked_ids_json'])),
                                   useful=bool(vote['useful']) if vote else None,
                                   feedback_at=vote['created_at'] if vote else None,
                                   can_feedback=bool(can_feedback)))
            else:
                evaluations.append(dict(item, dataset_version=row['dataset_version'],
                    sample_count=len(points), omitted_empty_expected=len(samples)-len(points),
                    macro_recall=sum(p['value'] for p in points)/len(points) if points else None, items=points))
    def in_period(row):
        return (start is None or row['as_of'] >= start) and (end is None or row['as_of'] < end)
    def metrics(items):
        total = len(items)
        nonempty = sum(row['nonempty'] for row in items)
        votes = [row['useful'] for row in items if row['useful'] is not None]
        return dict(queries=total, nonempty_rate=_ratio(nonempty, total),
                    zero_result_rate=_ratio(total-nonempty, total), useful_feedback_rate=_ratio(sum(votes), len(votes)),
                    feedback_coverage=_ratio(len(votes), total))
    current = [row for row in online if in_period(row)]
    trend = {}
    for row in current:
        day = datetime.fromtimestamp(row['as_of'], timezone.utc).date().isoformat()
        trend.setdefault(day, []).append(row)
    # Keep distinct evaluation runs: never average across different K, layers,
    # versions, callers or repeated runs and call it one dataset measurement.
    return {'as_of': now, 'online': metrics(current), 'online_items': current,
            'online_by_origin': {origin: metrics([row for row in current if row['origin'] == origin])
                                 for origin in ('workbench','tool')},
            'online_trend_utc': [dict(day_utc=day, **metrics(items)) for day, items in sorted(trend.items())],
            'previous_online': metrics([dict(row, useful=(row['useful'] if row['feedback_at'] is not None and row['feedback_at'] < start else None))
                for row in online if previous <= row['as_of'] < start]) if previous is not None and previous_unavailable is None else None,
            'previous_unavailable': previous_unavailable,
            'evaluations': [row for row in evaluations if in_period(row)],
            'definition': 'Recorded observations only. Workbench lexical samples and host-opted-in successful first-page memory_search, memory_semantic_search and memory_hybrid_search calls are counted separately by origin. Pagination and failed calls are excluded; each repeated first-page invocation is a new query. Tool calls have no inferred instance. Uninstrumented hosts and legacy calls are not measured. Tool traffic aggregates lexical, semantic and hybrid invocations; an internal lexical ranking inside a hybrid call is not a separate query. Tool collection is limited to 10000 tool operations per scope per UTC day; it pauses after the daily budget and resumes on the next UTC day without deleting immutable history. This bounds ingestion rate, not total retention size. Search continues and recorded query counts/rates may be incomplete; check host warning logs for LIMIT_EXCEEDED. Current caller or administrator; current instance ownership and full retained source visibility are rechecked. Online rates use unique recorded operations, with useful votes divided by feedback-bearing queries and feedback coverage separate. Each evaluation run computes the macro average of per-query top-K stable-ID hits divided by its authorized labelled expected set, excluding empty sets. K, layer, dataset version, sample size and missing IDs stay separate per run; unlabelled online nonempty rate is not Recall@K. Queries and knowledge bodies are never retained. Unselected observations have no inferred instance ownership; explicit instance selectors describe the recording operation, not an inferred runtime origin.'}
