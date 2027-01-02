"""Read-only, scope-fenced observability over retained L1 source versions.

An instance binding describes the current projection; it does not attest that
historical source changes were performed by that instance.
"""
from datetime import datetime, timezone

from .core import fail
from .source_blocks import blocked

MAX_VISIBLE_CACHES = 1000


def snapshot(store, session, scope_id, *, instance_id=None, start=None, end=None, include_recall_observations=True, _cohort_only=False):
    """Return bounded metadata and drilldown, without source or query bodies.

    Interval is [start, end) in Unix seconds. Source version counts exclude
    cache policy-only revisions and count each source revision once per scope.
    """
    if any(type(value) not in (int, float) or not 0 <= value < 1e12
           for value in (start, end) if value is not None):
        fail('INPUT_INVALID', 'Time boundaries must be Unix seconds.')
    if start is not None and end is not None and start >= end:
        fail('INPUT_INVALID', 'Time interval must be increasing.')
    if start is not None and end is not None and end - start > 366 * 86400:
        fail('INPUT_INVALID', 'Time interval exceeds 366 days.')
    previous_start = start - (end - start) if start is not None and end is not None else None
    if instance_id is not None and (not isinstance(instance_id, str) or not instance_id or len(instance_id) > 128):
        fail('INPUT_INVALID', 'Invalid instance ID.')
    with store.transaction(read_only=True):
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
        items = []
        changes = []
        linked = set()
        visible_source_versions = set()
        previous_versions = set()
        previous_file_events = set()
        for cache in caches:
            cid = cache['id']
            if (instance_id is not None and cid not in selected) or (cid in owners and cid not in selected):
                continue
            head_source = store.db.execute('''SELECT source_revision FROM cache_revisions
                WHERE scope_id=? AND cache_id=? AND revision=?''',
                (scope_id, cid, cache['current_revision'])).fetchone()
            if head_source is None or blocked(store, scope_id, cache['source_id'], head_source['source_revision']):
                continue
            # Invisible or stopped caches must not change response availability.
            if len(items) >= MAX_VISIBLE_CACHES:
                fail('LIMIT_EXCEEDED', 'Narrow the scope before requesting observability.')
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
            visible_source_versions.update((cache['source_id'], row['source_revision']) for row in ordered)
            prev = None
            period_source_versions = 0
            for row in ordered:
                timestamp = row['recorded_at']
                if previous_start is not None and previous_start <= timestamp < start:
                    previous_versions.add((cache['source_id'], row['source_revision']))
                    previous_file_events.add((cid, row['source_revision']))
                if (start is None or timestamp >= start) and (end is None or timestamp < end):
                    delta = (row['characters'] if row['source_revision'] == 1 else
                             row['characters'] - prev['characters'] if prev and prev['source_revision'] == row['source_revision'] - 1 else None)
                    period_source_versions += 1
                    changes.append({'cache_id': cid, 'source_id': cache['source_id'],
                                    'source_revision': row['source_revision'], 'at': timestamp,
                                    'characters': row['characters'], 'delta_characters': delta,
                                    'change': 'created' if row['source_revision'] == 1 else 'modified',
                                    'operation_instance_id': None})
                    linked.add((cache['source_id'], row['source_revision']))
                prev = row
            items.append({'cache_id': cid, 'name': cache['name'],
                          'current_cache_revision': cache['current_revision'],
                          'current_source_revision': ordered[-1]['source_revision'] if ordered else None,
                          'current_characters': ordered[-1]['characters'] if ordered else None,
                          'last_source_change_at': max((r['recorded_at'] for r in ordered), default=None),
                          'period_source_versions': period_source_versions,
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
        from .observability_quality import visible_candidate_ids
        assertion_ids = visible_candidate_ids(store, scope_id, assertion_ids, visible_source_versions)
        # Authorization is independent of the selected source-event period and
        # of every optional metric's history/size budget. Query recording must
        # never compute graph, review or recall metrics merely to fence IDs.
        all_candidates = set()
        for sid, rev in visible_source_versions:
            all_candidates.update(row['assertion_id'] for row in store.db.execute(
                'SELECT assertion_id FROM assertion_evidence WHERE scope_id=? AND source_id=? AND source_revision=?',
                (scope_id, sid, rev)))
        all_candidates = visible_candidate_ids(store, scope_id, all_candidates, visible_source_versions)
        if _cohort_only:
            return {'l2_candidate_ids': sorted(all_candidates)}
        for change in changes:
            change['candidate_ids'] = sorted(assertion_ids & {r[0] for r in store.db.execute(
                'SELECT assertion_id FROM assertion_evidence WHERE scope_id=? AND source_id=? AND source_revision=?',
                (scope_id, change['source_id'], change['source_revision']))})
        # Resolve jobs through the exact visible source revision. Never scan a
        # principal's other jobs: a principal can operate several instances.
        extraction_jobs = []
        job_candidates = set()
        for source_id, source_revision in sorted(linked):
            rows = store.db.execute('''SELECT id,state,attempts,created_at,updated_at,error_code,
                    CASE WHEN state='succeeded' AND completion_digest IS NOT NULL
                        AND json_valid(result_json) THEN
                        json_type(result_json,'$.ingested')='array' AND json_array_length(result_json,'$.ingested')=0
                        AND json_type(result_json,'$.review')='array' AND json_array_length(result_json,'$.review')=0
                        AND (json_type(result_json,'$.coalescence_routes') IS NULL OR
                            (json_type(result_json,'$.coalescence_routes')='array'
                             AND json_array_length(result_json,'$.coalescence_routes')=0))
                        ELSE 0 END AS empty_report
                FROM jobs WHERE scope_id=? AND kind='knowledge.extract'
                  AND json_valid(payload_json)
                  AND json_extract(payload_json,'$.source_id')=?
                  AND json_extract(payload_json,'$.source_revision')=?
                ORDER BY created_at,id LIMIT 501''', (scope_id, source_id, source_revision)).fetchall()
            if len(rows) > 500:
                fail('LIMIT_EXCEEDED', 'Too many extraction tasks for one source version.')
            for row in rows:
                claims = store.db.execute('''SELECT DISTINCT assertion_id FROM extraction_claims
                    WHERE scope_id=? AND job_id=? ORDER BY assertion_id''',
                    (scope_id, row['id'])).fetchall()
                ids = sorted(visible_candidate_ids(store, scope_id,
                    {claim['assertion_id'] for claim in claims}, visible_source_versions))
                job_candidates.update(ids)
                events = store.db.execute('''SELECT sequence,event,attempt,at,error_code
                    FROM extraction_job_events WHERE scope_id=? AND job_id=?
                    ORDER BY sequence LIMIT 501''', (scope_id, row['id'])).fetchall()
                if len(events) > 500:
                    fail('LIMIT_EXCEEDED', 'Too many extraction events for one task.')
                history = [{'sequence': event['sequence'], 'event': event['event'],
                            'attempt': event['attempt'], 'at': event['at'],
                            'error_code': event['error_code']} for event in events]
                complete_history = bool(history and history[0]['event'] == 'created'
                                        and history[0]['attempt'] == 0)
                started = {}
                for event in history:
                    if event['event'] == 'claim':
                        event['end_observed'] = False
                        started[event['attempt']] = event
                    elif event['event'] in ('retry_wait','succeeded','failed','cancelled','superseded'):
                        claim = started.pop(event['attempt'], None)
                        if claim is not None:
                            claim['end_observed'] = True
                        elapsed = event['at'] - claim['at'] if claim is not None else None
                        event['duration_seconds'] = elapsed if elapsed is not None and elapsed >= 0 else None
                extraction_jobs.append({
                    'job_id': row['id'], 'source_id': source_id, 'source_revision': source_revision,
                    'state': row['state'], 'attempts_total': row['attempts'],
                    'queued_at': row['created_at'], 'last_updated_at': row['updated_at'],
                    'error_code': row['error_code'], 'review_count': None,
                    'ingested_count': None, 'candidate_ids': ids,
                    'outcome': 'empty' if row['empty_report'] and not claims else
                               'visible_candidates' if ids else 'unclassified',
                    'result_counts_note': 'Raw report counts cannot be fenced to visible candidate evidence.',
                    'attempt_history': history or None,
                    'attempt_history_available': bool(history),
                    'attempt_history_complete': complete_history})
        if len(extraction_jobs) > 2000:
            fail('LIMIT_EXCEEDED', 'Narrow the time range before requesting extraction tasks.')
        # Review heads can refer to an older assertion revision. Select the
        # latest assessment of the current revision only, and admit it only
        # when *all* of that revision's evidence is in this visible source
        # cohort. Otherwise a shared ID could reveal a private instance's
        # newer assessment through the aggregate counts.
        confidence = {'unassessed': 0, 'below_0_5': 0, 'from_0_5_to_0_8': 0,
                      'from_0_8_to_1': 0}
        review_status = {}
        for aid in sorted(all_candidates):
            head = store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',
                                    (scope_id, aid)).fetchone()
            if head is None:
                continue
            evidence = {(r['source_id'], r['source_revision']) for r in store.db.execute('''
                SELECT source_id,source_revision FROM assertion_evidence
                WHERE scope_id=? AND assertion_id=? AND assertion_revision=?''',
                (scope_id, aid, head['current_revision']))}
            if not evidence or not evidence <= visible_source_versions:
                continue
            review = store.db.execute('''SELECT status,confidence FROM review_revisions
                WHERE scope_id=? AND assertion_id=? AND assertion_revision=?
                ORDER BY revision DESC LIMIT 1''',
                (scope_id, aid, head['current_revision'])).fetchone()
            status = review['status'] if review else 'unassessed'
            review_status[status] = review_status.get(status, 0) + 1
            score = review['confidence'] if review else None
            if score is None:
                confidence['unassessed'] += 1
            elif score < .5:
                confidence['below_0_5'] += 1
            elif score < .8:
                confidence['from_0_5_to_0_8'] += 1
            else:
                confidence['from_0_8_to_1'] += 1
        changes.sort(key=lambda row: (row['at'], row['cache_id'], row['source_revision']))
        trend = None
        comparison = None
        if previous_start is not None:
            days = {}
            for change in changes:
                day = datetime.fromtimestamp(change['at'], timezone.utc).date().isoformat()
                bucket = days.setdefault(day, {'file_events': 0, 'source_versions': set()})
                bucket['file_events'] += 1
                bucket['source_versions'].add((change['source_id'], change['source_revision']))
            trend = [{'day_utc': day, 'file_events': value['file_events'],
                      'distinct_source_versions': len(value['source_versions'])}
                     for day, value in sorted(days.items())]
            comparison = {'previous_start': previous_start, 'previous_end': start,
                          'previous_file_events': len(previous_file_events),
                          'previous_distinct_source_versions': len(previous_versions),
                          'file_event_count_delta': len(changes) - len(previous_file_events),
                          'source_version_count_delta': len(linked) - len(previous_versions)}
        from .observability_sync import snapshot as sync_snapshot
        projections = sync_snapshot(store,scope_id,{item['cache_id'] for item in items},allowed_instances,
                                    instance_id=instance_id,start=start,end=end,
                                    unbound_cache_ids={item['cache_id'] for item in items if item['cache_id'] not in owners},
                                    admin=bool(principal['admin']))
        from .observability_quality import promotion_snapshot, confidence_trend, recall_coverage
        promotion = promotion_snapshot(store,scope_id,visible_source_versions,start=start,end=end)
        from .core import PlatformError
        # A bounded metric may be unavailable without disabling independent
        # panels or causing recording/feedback to fail.
        def bounded_metric(method, *args, fallback, **kwargs):
            try:
                return method(*args, **kwargs)
            except PlatformError as error:
                if error.code != 'LIMIT_EXCEEDED':
                    raise
                return fallback
        review_trend = bounded_metric(confidence_trend,store,scope_id,all_candidates,visible_source_versions,
            start=start,end=end,fallback=None)
        review_trend_unavailable = bool(start is not None and end is not None and review_trend is None)
        coverage = bounded_metric(recall_coverage,store,session,scope_id,all_candidates,visible_source_versions,
            start=start,end=end,fallback={'as_of':None,'layers':None,
                'unavailable_reason':'Knowledge cohort exceeds the recall metric budget.'})
        from .observability_graph import snapshot as graph_snapshot
        graph_candidates = all_candidates
        graph = bounded_metric(graph_snapshot,store,scope_id,graph_candidates,visible_source_versions,
            start=start,end=end,fallback={'unavailable':'too_much_graph_history'})
        observations = None
        if include_recall_observations:
            from .core import PlatformError
            from .recall_observations import snapshot as observation_snapshot
            try:
                observations = observation_snapshot(store,session,scope_id,graph_candidates,visible_source_versions,
                    allowed_instances,instance_id=instance_id,start=start,end=end)
            except PlatformError as error:
                if error.code != 'LIMIT_EXCEEDED':
                    raise
                observations = {'unavailable': 'too_many_observations'}
        from .observability_lineage import file_activity, extraction_funnel, candidate_states
        from .observability_operations import snapshot as operations_snapshot
        operations = operations_snapshot(store, session, scope_id, admin=bool(principal['admin']),
                                         instance_id=instance_id, start=start, end=end)
        return {'scope_id': scope_id, 'instance_id': instance_id, 'operations': operations,
                'file_activity': file_activity(items, changes),
                'extraction_funnel': extraction_funnel(extraction_jobs, linked),
                'candidate_states': candidate_states(store, scope_id, assertion_ids),
                'projections': projections, 'promotion': promotion, 'recall_coverage': coverage,
                'graph_changes': graph, 'recall_observations': observations,
                'review_trend_utc': review_trend,
                'review_trend_unavailable': review_trend_unavailable,
                'review_trend_definition': 'Daily UTC cutoff of all currently visible retained assertion and review versions, including candidates whose sources did not change during the selected period. Every retained candidate revision must remain visible now. Evidence links have no attachment timestamp, so historical evidence membership and historical instance ownership cannot be reconstructed; current bindings only fence the present view.',
                'available_instances': sorted(allowed_instances),
                'period': {'start': start, 'end': end},
                'attribution_note': 'Instance bindings are current projections, not historical operation attribution.',
                'summary': {'l1_files': len(items), 'source_change_events': len(changes),
                            'distinct_source_versions': len(linked), 'distinct_l2_candidates': len(assertion_ids),
                            'extraction_jobs': len(extraction_jobs),
                            'extraction_claim_candidates': len(job_candidates)},
                'source_trend_utc': trend, 'source_period_comparison': comparison,
                'files': items, 'source_changes': changes, 'l2_candidate_ids': sorted(assertion_ids),
                'extraction_jobs': extraction_jobs,
                'extraction_note': 'Per-attempt events begin with schema 101; older jobs have no reconstructed history.',
                'current_review': {'cohort_count': sum(confidence.values()),
                                   'confidence_buckets': confidence, 'status_counts': review_status,
                                   'definition': 'Current L2 revision within the complete authorized source cohort; latest review of that revision only. Bounds: [0,.5), [.5,.8), [.8,1]. Independent of source-event time filters; daily trend uses historical revision and review cutoffs.'}}
