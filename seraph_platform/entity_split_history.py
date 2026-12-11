"""Complete bounded historical endpoint semantics under an alias projection.

Metadata only. No knowledge revisions, approval changes or identity execution.
"""
import json
from .core import fail, digest
from .entity_redirects import EntityRedirects
from .entity_split_support import _unique_pairs

MAX_REVISIONS = 1000
MAX_BODY_BYTES = 800000


def historical_identity_impact(store, session, scope, projection):
    if not store.db.in_transaction or not store.db.execute('PRAGMA query_only').fetchone()[0]:
        fail('SPLIT_PREVIEW_CONTEXT', 'Inspect historical identity impact in a read-only snapshot.')
    store._admin(session)
    store._authorize(session, scope, 'read')
    members = {row['entity_id'] for row in projection['members']}
    complete = projection['projected_groups'] is not None
    owners = {} if not complete else {key: group['canonical_entity_id']
        for group in projection['projected_groups'] for key in group['member_ids']}
    if complete and set(owners) != members:
        fail('MAPPING_INTEGRITY', 'Historical projection requires every member owner.')
    if store.db.execute("""SELECT 1 FROM assertion_revisions r LEFT JOIN assertions a ON a.id=r.assertion_id AND a.scope_id=r.scope_id
        WHERE r.scope_id=? AND (a.id IS NULL OR NOT json_valid(r.body_json)
        OR json_type(CASE WHEN json_valid(r.body_json) THEN r.body_json ELSE '{}' END)!='object') LIMIT 1""", (scope,)).fetchone():
        fail('MAPPING_INTEGRITY', 'Historical knowledge inventory is incomplete or malformed.')
    encoded = json.dumps(sorted(members))
    rows = store.db.execute("""SELECT r.assertion_id,r.revision,a.current_revision,
        c.accepted_revision,c.revision AS acceptance_head_revision,c.status AS acceptance_status,
        length(CAST(r.body_json AS BLOB)) AS body_bytes,
        EXISTS(SELECT 1 FROM acceptance_history h WHERE h.scope_id=r.scope_id AND h.assertion_id=r.assertion_id
          AND h.accepted_revision=r.revision AND h.status='accepted') AS ever_accepted
        FROM assertion_revisions r JOIN assertions a ON a.id=r.assertion_id AND a.scope_id=r.scope_id
        LEFT JOIN acceptances c ON c.assertion_id=r.assertion_id AND c.scope_id=r.scope_id
        WHERE r.scope_id=? AND (json_extract(r.body_json,'$.subject_id') IN (SELECT value FROM json_each(?))
          OR json_extract(r.body_json,'$.object_entity_id') IN (SELECT value FROM json_each(?))
          OR EXISTS(SELECT 1 FROM assertion_interpretations i WHERE i.scope_id=r.scope_id AND i.assertion_id=r.assertion_id
            AND i.assertion_revision=r.revision AND i.retained_entity_id IN (SELECT value FROM json_each(?))))
        ORDER BY r.assertion_id,r.revision LIMIT ?""", (scope, encoded, encoded, encoded, MAX_REVISIONS+1)).fetchall()
    if len(rows) > MAX_REVISIONS or sum(row['body_bytes'] for row in rows) > MAX_BODY_BYTES:
        fail('SPLIT_PLAN_LIMIT', 'Complete historical knowledge impact exceeds its shared budget.')
    resolver, cache, impacts = EntityRedirects(store), {}, []
    for row in rows:
        raw = store.db.execute('SELECT body_json FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',
                               (scope, row['assertion_id'], row['revision'])).fetchone()[0]
        try:
            body = json.loads(raw, object_pairs_hook=_unique_pairs)
        except (ValueError, TypeError, RecursionError):
            fail('MAPPING_INTEGRITY', 'Historical structured knowledge is invalid.')
        from .assertion_interpretation import AssertionInterpretation
        interpretation = AssertionInterpretation(store)._read(session, scope, row['assertion_id'], row['revision'], resolution_cache=cache)
        roles = []
        for field in ('subject_id', 'object_entity_id'):
            if field not in body:
                continue
            key = body[field]
            if not isinstance(key, str):
                fail('MAPPING_INTEGRITY', 'Historical endpoint must be an exact entity ID.')
            if key not in cache:
                cache[key] = resolver._resolve_in_snapshot(scope, key)['canonical_id']
            endpoint = interpretation['endpoints'][field]
            before = endpoint['interpreted_entity_id']
            if not endpoint['pinned'] and key not in members and before in members:
                fail('MAPPING_INTEGRITY', 'A historical endpoint escaped its complete identity component.')
            after = (before if endpoint['pinned'] else owners.get(key, before)) if complete else None
            roles.append(dict(field=field, stored_entity_id=key, before_canonical_id=before,
                              after_canonical_id=after, canonical_changes=None if not complete else before != after,
                              interpretation_pinned=endpoint['pinned']))
        changed = None if not complete else any(role['canonical_changes'] for role in roles)
        accepted = row['revision'] == row['accepted_revision'] and row['acceptance_status'] == 'accepted'
        if accepted and not row['ever_accepted']:
            fail('MAPPING_INTEGRITY', 'Accepted knowledge lacks its immutable acceptance history.')
        impacts.append(dict(assertion_id=row['assertion_id'], revision=row['revision'],
            current=row['revision'] == row['current_revision'], currently_accepted=accepted,
            ever_accepted=bool(row['ever_accepted']), acceptance_head_revision=row['acceptance_head_revision'],
            acceptance_head_status=row['acceptance_status'], body_fingerprint=digest(body), endpoints=roles,
            canonical_interpretation_changes=changed, accepted_interpretation_requires_review=None if not complete else accepted and changed))
    changed = None if not complete else sum(row['canonical_interpretation_changes'] for row in impacts)
    accepted_changed = None if not complete else sum(row['accepted_interpretation_requires_review'] for row in impacts)
    ever_accepted_changed = None if not complete else sum(row['ever_accepted'] and row['canonical_interpretation_changes'] for row in impacts)
    historical_changed = None if not complete else sum(not row['current'] and row['canonical_interpretation_changes'] for row in impacts)
    blockers = [] if complete else ['SPLIT_IDENTITY_DISPOSITION_REQUIRED']
    if changed:
        blockers.append('SPLIT_KNOWLEDGE_IDENTITY_REVIEW_REQUIRED')
    if accepted_changed:
        blockers.append('SPLIT_ACCEPTED_IDENTITY_REVIEW_REQUIRED')
    result = dict(schema='seraph.entity-split-historical-impact/1', scope_id=scope,
        projection_inventory_digest=projection['inventory_digest'], projection_complete=complete,
        revisions=impacts, related_revisions=len(impacts), changed_revisions=changed,
        historical_changed_revisions=historical_changed, ever_accepted_changed_revisions=ever_accepted_changed,
        accepted_changed_revisions=accepted_changed, blockers=blockers, scan_complete=True,
        source_eligibility_checked=False, knowledge_semantics_reviewed=False,
        original_bodies_changed=False, acceptances_changed=False, authorization_granted=False)
    result['impact_digest'] = digest(result)
    return result
