"""Metadata-only file activity and source-to-candidate drilldown.

Inputs are the already fenced dashboard cohort. Do not broaden authorization by
looking up task reports or following a candidate into another source cohort.
"""
from collections import Counter


def file_activity(files, changes):
    created = {r['cache_id'] for r in changes if r['change'] == 'created'}
    modified = {r['cache_id'] for r in changes if r['change'] == 'modified'}
    deltas = [r['delta_characters'] for r in changes if r['delta_characters'] is not None]
    return dict(created_files=len(created), modified_files=len(modified),
        changed_files=len(created | modified), source_version_events=len(changes),
        retained_files=len(files), removed_files=None, removal_history_available=False,
        size_increase_characters=sum(max(0, n) for n in deltas),
        size_decrease_characters=sum(max(0, -n) for n in deltas),
        unknown_size_deltas=sum(r['delta_characters'] is None for r in changes),
        unattributed_operation_events=len(changes),
        definition='Retained source content versions in [start,end). Created means source revision 1; modified means a later source revision. Distinct file counts can overlap when a file is created and modified in the same period. Size increases/decreases are positive/negative length deltas, not edit distance; missing predecessors have unknown deltas. Policy-only cache revisions and projection deliveries are excluded. Removal history is unavailable; current retained files are not historical end stock. Current bindings only select visibility; all source operations lack proven instance attribution.')


def extraction_funnel(jobs, versions):
    grouped = {key: [] for key in versions}
    for job in jobs:
        grouped[(job['source_id'], job['source_revision'])].append(job)
    rows = []
    for (sid, rev), tasks in sorted(grouped.items()):
        rows.append(dict(source_id=sid, source_revision=rev,
            job_ids=[r['job_id'] for r in tasks],
            job_state_counts=dict(Counter(r['state'] for r in tasks)),
            candidate_ids=sorted({aid for r in tasks for aid in r['candidate_ids']}),
            empty_successful_jobs=sum(r['outcome'] == 'empty' for r in tasks)))
    events = [event for job in jobs for event in job['attempt_history'] or []]
    durations = [event['duration_seconds'] for event in events if event.get('duration_seconds') is not None]
    return dict(source_versions=len(rows), triggered_versions=sum(bool(r['job_ids']) for r in rows),
        untriggered_versions=sum(not r['job_ids'] for r in rows), jobs=len(jobs),
        job_state_counts=dict(Counter(r['state'] for r in jobs)),
        distinct_candidates=len({aid for r in jobs for aid in r['candidate_ids']}),
        empty_successful_jobs=sum(r['outcome'] == 'empty' for r in jobs),
        observed_retry_claims=sum(e['event'] == 'claim' and e['attempt'] > 1 for e in events),
        attempts_with_measured_duration=len(durations),
        measured_duration_seconds=sum(durations) if durations else None,
        jobs_with_incomplete_history=sum(not r['attempt_history_complete'] for r in jobs),
        versions=rows,
        definition='Selected source versions are the denominator; tasks link by exact source ID/revision. Current task states are measured now, not reconstructed at the source-period end. Multiple tasks or retries never multiply source versions or stable candidate IDs. Empty means a succeeded retained report explicitly has empty ingested/review/routes arrays and no extraction claims. Other zero-visible-candidate results remain unclassified. Retry claims and durations use observed events only; measured seconds are partial, not total latency. Raw report counts are unavailable because they may reference hidden knowledge.')


def candidate_states(store, scope, ids):
    """Known local prerequisites only; never inspect hidden conflict counterparts.

    A current candidate's visible sources do not grant visibility into all the
    structural conflicts a full native promotion check may inspect. Report only
    direct current-version gates, without claiming automatic execution readiness.
    """
    from .promotion import Promotion
    from .automation import AutomationPolicy
    import json
    rules = Promotion(store)._policy(scope)['values']
    verification = AutomationPolicy(store)._read(scope)['values']
    threshold = max(rules['min_confidence'], verification['verify_below'] if verification['auto_verify'] else 0)
    result = []
    for aid in sorted(ids):
        head = store.db.execute('''SELECT a.current_revision,r.body_json FROM assertions a
            JOIN assertion_revisions r ON r.assertion_id=a.id AND r.scope_id=a.scope_id AND r.revision=a.current_revision
            WHERE a.scope_id=? AND a.id=?''', (scope, aid)).fetchone()
        if head is None:
            continue
        review = store.db.execute('''SELECT status,confidence FROM review_revisions
            WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1''',
            (scope, aid, head['current_revision'])).fetchone()
        acceptance = store.db.execute('SELECT status,accepted_revision FROM acceptances WHERE scope_id=? AND assertion_id=?',
                                      (scope, aid)).fetchone()
        status = review['status'] if review else 'unassessed'
        confidence = review['confidence'] if review else None
        reasons = []
        if not rules['enabled']:
            reasons.append('PROMOTION_DISABLED')
        if status != 'verified':
            reasons.append('REVIEW_REQUIRED')
        if confidence is None or confidence < threshold:
            reasons.append('CONFIDENCE_BELOW_THRESHOLD')
        if rules['require_structured'] and not json.loads(head['body_json']).get('subject_id'):
            reasons.append('STRUCTURE_REQUIRED')
        result.append(dict(assertion_id=aid, current_revision=head['current_revision'],
            review_status=status, confidence=confidence,
            acceptance_status=acceptance['status'] if acceptance else 'not_accepted',
            accepted_revision=acceptance['accepted_revision'] if acceptance else None,
            known_promotion_blockers=reasons, promotion_checks_complete=False,
            as_of=store.clock()))
    return result
