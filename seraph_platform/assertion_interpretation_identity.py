"""Internal write/read-snapshot uniqueness for revision-bound endpoints.

Callers already authorize their operation's scope. No public tool or additional
read grant is introduced for write-only ingestion clients.
"""
from .core import fail, encode
from .assertion_interpretation import AssertionInterpretation

MAX_BODY_BYTES = 800000


def revision_identity(store, scope, assertion_id, version, body, *, canonical_unpinned=False):
    api = AssertionInterpretation(store)
    meaning = api._interpret_in_snapshot(scope, assertion_id, version)
    from .core import digest
    if meaning['body_fingerprint'] != digest(body):
        fail('MAPPING_INTEGRITY', 'Identity body differs from its immutable interpretation.')
    projected = dict(body)
    for field, endpoint in meaning['endpoints'].items():
        if endpoint['pinned'] or canonical_unpinned:
            projected[field] = endpoint['interpreted_entity_id']
    return store._body(scope, projected)


def interpreted_owners(store, scope, body, key, *, limit):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT', 'Check uniqueness in a managed authorized snapshot.')
    if 'subject_id' not in body or not store.db.execute(
            'SELECT 1 FROM assertion_interpretations WHERE scope_id=? LIMIT 1', (scope,)).fetchone():
        return set(), 0
    # Do not hide damaged/orphaned interpretation revisions behind an INNER JOIN.
    if store.db.execute('''SELECT 1 FROM assertion_interpretations i LEFT JOIN assertion_revisions r
        ON r.scope_id=i.scope_id AND r.assertion_id=i.assertion_id AND r.revision=i.assertion_revision
        WHERE i.scope_id=? AND (r.assertion_id IS NULL
            OR (CASE WHEN json_valid(r.body_json) THEN json_type(r.body_json) END) IS NOT 'object') LIMIT 1''', (scope,)).fetchone():
        fail('MAPPING_INTEGRITY', 'Reserved interpretation has no valid immutable revision.')
    from .assertion_identity import _aliases
    aliases = encode(_aliases(store, scope, body['subject_id']))
    # This is a complete superset of semantic owners, not a nearest-neighbor
    # candidate list: retained subjects stay literal; unpinned subjects follow
    # the complete native alias component. Deduplicate two endpoint anchors.
    rows = store.db.execute('''SELECT r.assertion_id,r.revision,length(CAST(r.body_json AS BLOB)) body_bytes
        FROM assertion_revisions r JOIN (
            SELECT DISTINCT assertion_id,assertion_revision FROM assertion_interpretations WHERE scope_id=?
        ) i ON i.assertion_id=r.assertion_id AND i.assertion_revision=r.revision
        LEFT JOIN assertion_interpretations s ON s.scope_id=r.scope_id AND s.assertion_id=r.assertion_id
            AND s.assertion_revision=r.revision AND s.field='subject_id'
        WHERE r.scope_id=? AND json_extract(r.body_json,'$.predicate')=?
            AND (s.retained_entity_id=? OR (s.field IS NULL
                AND json_extract(r.body_json,'$.subject_id') IN (SELECT value FROM json_each(?))))
        ORDER BY r.assertion_id,r.revision LIMIT ?''',
        (scope, scope, body['predicate'], body['subject_id'], aliases, limit+1)).fetchall()
    if len(rows) > limit or sum(r['body_bytes'] for r in rows) > MAX_BODY_BYTES:
        fail('ASSERTION_IDENTITY_LIMIT', 'Complete reserved interpretation check exceeds its shared budget.')
    owners = set()
    api = AssertionInterpretation(store)
    for row in rows:
        original = api._body(scope, row['assertion_id'], row['revision'])
        _, projected_key = revision_identity(store, scope, row['assertion_id'], row['revision'], original, canonical_unpinned=True)
        if projected_key == key:
            owners.add(row['assertion_id'])
    return owners, len(rows)
