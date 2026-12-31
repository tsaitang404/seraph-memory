"""Cohort metrics from retained revisions; never infer missing observations."""
import json
from datetime import datetime, timezone
from .core import fail

MAX_VISIBLE_CANDIDATES = 5000
MAX_HISTORY_CANDIDATES = 500


def confidence_trend(store, scope_id, candidate_ids, source_versions, *, start, end):
    """Daily as-of review buckets for a fully visible, selected source cohort.

    Historical reviews are matched to the assertion revision that existed at
    each cutoff. Days before the first retained revision are not observations.
    """
    if start is None or end is None:
        return None
    now = store.clock()
    stop = min(end, now)
    if stop <= start:
        return []
    ids = visible_candidate_ids(store, scope_id, candidate_ids, source_versions)
    if len(ids) > MAX_HISTORY_CANDIDATES:
        fail('LIMIT_EXCEEDED', 'Narrow the source cohort for confidence trend.')
    histories = []
    for aid in sorted(ids):
        revisions = store.db.execute('''SELECT revision,recorded_at FROM assertion_revisions
            WHERE scope_id=? AND assertion_id=? ORDER BY revision LIMIT 501''', (scope_id, aid)).fetchall()
        reviews = store.db.execute('''SELECT assertion_revision,revision,created_at,confidence
            FROM review_revisions WHERE scope_id=? AND assertion_id=?
            ORDER BY created_at,revision LIMIT 501''', (scope_id, aid)).fetchall()
        if len(revisions) > 500 or len(reviews) > 500:
            fail('LIMIT_EXCEEDED', 'Too much knowledge history for confidence trend.')
        histories.append((revisions, reviews))
    day = int(start // 86400)
    buckets = []
    while day * 86400 < stop:
        cutoff = min((day + 1) * 86400, stop)
        # The selected interval is half-open. At a live cutoff, include events
        # observed exactly now, but never include the end of a past interval.
        inclusive = cutoff == now and end > now
        def observed(at):
            return at <= cutoff if inclusive else at < cutoff
        counts = {'unassessed': 0, 'below_0_5': 0,
                  'from_0_5_to_0_8': 0, 'from_0_8_to_1': 0}
        for revisions, reviews in histories:
            current = next((row['revision'] for row in reversed(revisions)
                            if observed(row['recorded_at'])), None)
            if current is None:
                continue
            review = next((row for row in reversed(reviews)
                           if row['assertion_revision'] == current and observed(row['created_at'])), None)
            score = review['confidence'] if review else None
            key = ('unassessed' if score is None else 'below_0_5' if score < .5
                   else 'from_0_5_to_0_8' if score < .8 else 'from_0_8_to_1')
            counts[key] += 1
        buckets.append({'day_utc': datetime.fromtimestamp(day * 86400, timezone.utc).date().isoformat(),
                        'as_of': cutoff, 'cohort_count': sum(counts.values()),
                        'confidence_buckets': counts})
        day += 1
    return buckets


def visible_candidate_ids(store, scope_id, candidate_ids, source_versions):
    """Only disclose stable IDs when every retained revision is wholly visible.

    A candidate touched by one visible source can still have private evidence
    from another instance. Its ID and even its presence are private then.
    """
    # Hidden evidence is excluded inside the query, before any visible-result
    # budget. Otherwise a private revision/history size could disable a panel.
    rows = store.db.execute('''WITH permitted(source_id,revision) AS (
            SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]') FROM json_each(?))
        SELECT a.id FROM assertions a WHERE a.scope_id=? AND a.id IN (SELECT value FROM json_each(?))
        AND EXISTS (SELECT 1 FROM assertion_revisions r WHERE r.scope_id=a.scope_id AND r.assertion_id=a.id)
        AND NOT EXISTS (SELECT 1 FROM assertion_revisions r
            WHERE r.scope_id=a.scope_id AND r.assertion_id=a.id AND (
                NOT EXISTS (SELECT 1 FROM assertion_evidence e WHERE e.scope_id=r.scope_id
                    AND e.assertion_id=r.assertion_id AND e.assertion_revision=r.revision)
                OR EXISTS (SELECT 1 FROM assertion_evidence e WHERE e.scope_id=r.scope_id
                    AND e.assertion_id=r.assertion_id AND e.assertion_revision=r.revision
                    AND NOT EXISTS (SELECT 1 FROM permitted p WHERE p.source_id=e.source_id
                        AND p.revision=e.source_revision))))
        ORDER BY a.id LIMIT ?''',
        (json.dumps(sorted(source_versions)), scope_id, json.dumps(sorted(candidate_ids)),
         MAX_VISIBLE_CANDIDATES + 1)).fetchall()
    if len(rows) > MAX_VISIBLE_CANDIDATES:
        fail('LIMIT_EXCEEDED', 'Narrow the knowledge cohort.')
    visible = set()
    for row in rows:
        aid = row['id']
        if store.db.execute('''SELECT 1 FROM assertion_revisions
                WHERE scope_id=? AND assertion_id=? LIMIT 1 OFFSET 500''', (scope_id, aid)).fetchone():
            fail('LIMIT_EXCEEDED', 'Too many knowledge revisions for this cohort.')
        visible.add(aid)
    return visible


def _excluded_recall_reason(store, retrieval, scope_id, layer, aid, revision):
    """Assign one proven gate in native evaluation order, or leave it unknown.

    Reasons are mutually exclusive counts, not a claim that later gates pass.
    Active evidence matters: a retained edge may have been withdrawn.
    """
    if layer == 'L2':
        acceptance = store.db.execute('SELECT status FROM acceptances WHERE scope_id=? AND assertion_id=?',
                                      (scope_id, aid)).fetchone()
        if acceptance and acceptance['status'] in ('retracted', 'disputed'):
            return 'acceptance_status'
    review = store.db.execute('''SELECT status FROM review_revisions
        WHERE scope_id=? AND assertion_id=? AND assertion_revision=?
        ORDER BY revision DESC LIMIT 1''', (scope_id, aid, revision)).fetchone()
    if review and review['status'] in ('rejected', 'needs_review'):
        return 'review_status'
    edges = store.db.execute('''SELECT v.source_id,v.source_revision,s.current_revision
        FROM active_assertion_evidence v JOIN sources s ON s.id=v.source_id AND s.scope_id=v.scope_id
        WHERE v.scope_id=? AND v.assertion_id=? AND v.assertion_revision=?''',
        (scope_id, aid, revision)).fetchall()
    if not any(retrieval._source_eligible(scope_id, edge['source_id'], edge['source_revision'],
                                         edge['current_revision']) for edge in edges):
        return 'source_unavailable'
    return 'other_native_gate'

def recall_coverage(store, session, scope_id, candidate_ids, source_versions, *, start=None, end=None):
    """Current native recall admission within wholly visible knowledge.

    A historical source window cannot reconstruct the old trust, temporal,
    endpoint and promotion gates, so never label a live read as an as-of rate.
    """
    if start is not None or end is not None:
        return {'as_of': None, 'layers': None,
                'unavailable_reason': 'Historical recall admission is not recorded for the selected period.'}
    from .retrieval import Retrieval
    ids = visible_candidate_ids(store, scope_id, candidate_ids, source_versions)
    if len(ids) > MAX_HISTORY_CANDIDATES:
        fail('LIMIT_EXCEEDED', 'Narrow the source cohort for recall coverage.')
    retrieval = Retrieval(store)
    layers = {}
    for layer in ('L2', 'L3'):
        total = 0
        eligible = []
        reasons = {key: 0 for key in ('acceptance_status', 'review_status',
                                       'source_unavailable', 'other_native_gate', 'coalesced_alias')}
        for aid in sorted(ids):
            if layer == 'L2':
                row = store.db.execute('SELECT current_revision AS revision FROM assertions '
                                       'WHERE scope_id=? AND id=?', (scope_id, aid)).fetchone()
            else:
                row = store.db.execute("SELECT accepted_revision AS revision FROM acceptances "
                                       "WHERE scope_id=? AND assertion_id=? AND status='accepted'",
                                       (scope_id, aid)).fetchone()
            if row is None:
                continue
            evidence = {(r['source_id'], r['source_revision']) for r in store.db.execute('''
                SELECT source_id,source_revision FROM assertion_evidence
                WHERE scope_id=? AND assertion_id=? AND assertion_revision=?''',
                (scope_id, aid, row['revision']))}
            if not evidence or not evidence <= source_versions:
                continue
            total += 1
            native = retrieval._eligible(session, scope_id, layer, None, _assertion_id=aid)
            if native:
                eligible.extend(native)
            else:
                reasons[_excluded_recall_reason(store, retrieval, scope_id, layer,
                                                aid, row['revision'])] += 1
        if layer == 'L2':
            from .coalescence_routing import CoalescenceRouting
            # Route once across the complete visible eligible cohort. A hidden
            # or ineligible canonical record cannot suppress a visible alias.
            if not store.db.execute('PRAGMA query_only').fetchone()[0] and store.db.execute(
                    'SELECT 1 FROM coalescence_adoptions WHERE scope_id=? LIMIT 1', (scope_id,)).fetchone():
                return {'as_of': None, 'layers': None,
                        'unavailable_reason': 'Native routing requires an independent read-only snapshot.'}
            routed = CoalescenceRouting(store).filter_l2(session, scope_id, eligible)
            reasons['coalesced_alias'] = len(eligible) - len(routed)
            eligible = routed
        admitted = len(eligible)
        layers[layer] = {'numerator': admitted, 'denominator': total,
                         'value': admitted / total if total else None,
                         'excluded': total - admitted, 'excluded_reasons': reasons}
    return {'as_of': store.clock(), 'layers': layers,
            'unavailable_reason': None,
            'definition': 'At the current read snapshot, native query-independent recall admission divided by fully visible knowledge in each layer. L2 admission applies native coalescence routing only against eligible visible representatives; retained aliases stay in the knowledge denominator and suppressed aliases have a separate exclusion bucket. Exclusion buckets assign the first demonstrable status, review or active-source gate; other native gates include time, privacy, endpoint and promotion checks. Buckets are disjoint, but later overlapping causes are not inferred. No query relevance score is included.'}

def promotion_snapshot(store,scope_id,source_versions,*,start=None,end=None):
    now = store.clock()
    as_of = min(now,end) if end is not None else now
    end_exclusive = end is not None and end <= now
    def before(at):
        return at < as_of if end_exclusive else at <= as_of

    candidates = set()
    for sid, rev in source_versions:
        candidates.update(r[0] for r in store.db.execute("""SELECT DISTINCT assertion_id
            FROM assertion_evidence WHERE scope_id=? AND source_id=? AND source_revision=?""",(scope_id,sid,rev)))
    # An ID remains shared across its entire retained history. A historical
    # cutoff cannot reveal it once any retained revision has private evidence.
    candidates = visible_candidate_ids(store, scope_id, candidates, source_versions)
    items = []
    for aid in sorted(candidates):
        revisions = store.db.execute("""SELECT revision,recorded_at FROM assertion_revisions
            WHERE scope_id=? AND assertion_id=? ORDER BY revision LIMIT 501""",(scope_id,aid)).fetchall()
        if len(revisions) > 500:
            fail('LIMIT_EXCEEDED','Too many knowledge revisions for this cohort.')
        eligible_revisions = [r for r in revisions if before(r['recorded_at'])]
        if not eligible_revisions or eligible_revisions[0]['revision'] != 1:
            continue
        first = eligible_revisions[0]['recorded_at']
        if start is not None and first < start:
            continue
        # Every retained version at this point must have a wholly visible
        # evidence set. A shared ID must not reveal another instance's history.
        visible = True
        for revision in eligible_revisions:
            evidence = {(r[0],r[1]) for r in store.db.execute("""SELECT source_id,source_revision
                FROM assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=?""",
                (scope_id,aid,revision['revision']))}
            if not evidence or not evidence <= source_versions:
                visible = False
                break
        if not visible:
            continue
        latest = eligible_revisions[-1]['revision']
        history = store.db.execute("""SELECT revision,accepted_revision,status,recorded_at
            FROM acceptance_history WHERE scope_id=? AND assertion_id=? ORDER BY revision LIMIT 501""",
            (scope_id,aid)).fetchall()
        if len(history) > 500:
            fail('LIMIT_EXCEEDED','Too much acceptance history for one candidate.')
        accepted = [r for r in history if r['status']=='accepted' and before(r['recorded_at'])]
        event = accepted[0] if accepted else None
        method = None
        elapsed = None
        if event is not None:
            automatic = store.db.execute("""SELECT 1 FROM promotion_records WHERE scope_id=? AND assertion_id=?
                AND acceptance_revision=? AND assertion_revision=? AND action='accepted'""",
                (scope_id,aid,event['revision'],event['accepted_revision'])).fetchone()
            method = 'automatic' if automatic else 'direct_or_legacy'
            elapsed = event['recorded_at']-first
            if elapsed < 0:
                elapsed = None
        review = store.db.execute("""SELECT status,created_at FROM review_revisions
            WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC""",
            (scope_id,aid,latest)).fetchall()
        review = next((r for r in review if before(r['created_at'])),None)
        items.append({'assertion_id':aid,'revision_at_point':latest,'first_l2_at':first,
                      'ever_promoted':bool(event),'first_promotion_at':event['recorded_at'] if event else None,
                      'first_promotion_method':method,'duration_seconds':elapsed,
                      'pending_review':event is None and (review is None or review['status'] in ('needs_review','unassessed'))})
    numerator = sum(r['ever_promoted'] for r in items)
    denominator = len(items)
    return {'as_of':as_of,'end_exclusive':end_exclusive,
            'numerator':numerator,'denominator':denominator,
            'value':numerator/denominator if denominator else None,
            'pending_review':sum(r['pending_review'] for r in items),
            'first_promotion_methods':{key:sum(r['first_promotion_method']==key for r in items)
                                       for key in ('automatic','direct_or_legacy')},
            'items':items,
            'definition':'Distinct candidates first entering L2 in [start,end), ever accepted by the statistic point, including subsequently disputed or retracted candidates. Evidence of every retained revision at that point must be visible. No source-change timestamp substitutes for L2 creation. Automatic classification requires a matching native promotion record; other acceptance is direct or historical, not proven human authorship.'}
