"""Cohort metrics from retained revisions; never infer missing observations."""
from .core import fail


def visible_candidate_ids(store, scope_id, candidate_ids, source_versions):
    """Only disclose stable IDs when every retained revision is wholly visible.

    A candidate touched by one visible source can still have private evidence
    from another instance. Its ID and even its presence are private then.
    """
    if len(candidate_ids) > 5000:
        fail('LIMIT_EXCEEDED', 'Narrow the knowledge cohort.')
    visible = set()
    for aid in candidate_ids:
        revisions = store.db.execute('''SELECT revision FROM assertion_revisions
            WHERE scope_id=? AND assertion_id=? ORDER BY revision LIMIT 501''',
            (scope_id, aid)).fetchall()
        if not revisions or len(revisions) > 500:
            if len(revisions) > 500:
                fail('LIMIT_EXCEEDED', 'Too many knowledge revisions for this cohort.')
            continue
        for revision in revisions:
            evidence = {(row['source_id'], row['source_revision']) for row in store.db.execute('''
                SELECT source_id,source_revision FROM assertion_evidence
                WHERE scope_id=? AND assertion_id=? AND assertion_revision=?''',
                (scope_id, aid, revision['revision']))}
            if not evidence or not evidence <= source_versions:
                break
        else:
            visible.add(aid)
    return visible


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
    if len(candidates) > 5000:
        fail('LIMIT_EXCEEDED','Narrow the knowledge cohort.')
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
