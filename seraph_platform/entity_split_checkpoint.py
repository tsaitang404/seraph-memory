"""Bounded post-split metadata checkpoint for future guarded compensation.

No historical snapshot restore and no compensation authorization. Capture is
valid in an authorized managed writer or reader transaction.
"""
import json
from .core import fail, digest
from .entity_redirects import EntityRedirects
from .entity_merge_preview import EntityMergePreview
from .evidence_inheritance import EvidenceInheritance
from .review import KnowledgeReview
from .trust import EvidenceTrust
from .assertion_identity import _aliases
from .assertion_interpretation import AssertionInterpretation
from .interpretation_checkpoint import capture as capture_interpretations

MAX_ASSERTIONS = 1000
MAX_EDGES = 10000
MAX_LINEAGE_VISITS = 10000


def capture_split_checkpoint(store, session, scope, *, entity_ids, support_reviews, endpoint_reviews=None, preserve_notes=False):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('SPLIT_EXECUTION_CONTEXT', 'Capture protection in a managed authorized transaction.')
    store._admin(session)
    store._authorize(session, scope, 'read')
    if not 1 <= len(entity_ids) <= 1024 or len(set(entity_ids)) != len(entity_ids):
        fail('SPLIT_PLAN_LIMIT', 'Use a complete distinct bounded entity inventory.')
    encoded = json.dumps(sorted(entity_ids))
    trust, resolver, keys = EvidenceTrust(store), EntityRedirects(store), EntityMergePreview(store)
    entities = []
    for entity_id in sorted(entity_ids):
        entity = store.get_entity(session, scope, entity_id)
        key_rows, _, invalid = keys._keys(scope, entity_id)
        if invalid:
            fail('IDENTITY_REVIEW_REQUIRED', 'Invalid identity keys require separate review.')
        resolution = resolver._resolve_in_snapshot(scope, entity_id)
        entities.append(dict(entity_id=entity_id, revision=entity['current_revision'],
                             key_digest=digest(key_rows), identity=trust._identity_state(session, scope, entity_id),
                             resolution=resolution, component_members=sorted(_aliases(store, scope, resolution['canonical_id']))))
    if store.db.execute('''SELECT 1 FROM assertions a LEFT JOIN assertion_revisions r ON r.assertion_id=a.id AND r.scope_id=a.scope_id AND r.revision=a.current_revision
        WHERE a.scope_id=? AND (r.assertion_id IS NULL OR NOT json_valid(r.body_json)
        OR json_type(CASE WHEN json_valid(r.body_json) THEN r.body_json ELSE '{}' END)!='object') LIMIT 1''',(scope,)).fetchone():
        fail('MAPPING_INTEGRITY','Current assertion protection inventory is incomplete or malformed.')
    rows = store.db.execute("""SELECT a.id,a.current_revision,length(CAST(r.body_json AS BLOB)) AS body_bytes FROM assertions a
        JOIN assertion_revisions r ON r.assertion_id=a.id AND r.scope_id=a.scope_id AND r.revision=a.current_revision
        WHERE a.scope_id=? AND (json_extract(r.body_json,'$.subject_id') IN (SELECT value FROM json_each(?))
        OR json_extract(r.body_json,'$.object_entity_id') IN (SELECT value FROM json_each(?))
        OR EXISTS(SELECT 1 FROM assertion_interpretations i WHERE i.scope_id=a.scope_id AND i.assertion_id=a.id
            AND (i.stored_entity_id IN (SELECT value FROM json_each(?)) OR i.retained_entity_id IN (SELECT value FROM json_each(?)))))
        ORDER BY a.id LIMIT ?""", (scope, encoded, encoded, encoded,encoded,MAX_ASSERTIONS+1)).fetchall()
    if len(rows) > MAX_ASSERTIONS or sum(r['body_bytes'] for r in rows) > 800000:
        fail('SPLIT_PLAN_LIMIT', 'Complete split protection exceeds its assertion budget.')
    assertions, edge_count = [], 0
    interpretation_guard=capture_interpretations(store,scope,[row['id'] for row in rows])
    source_guards = {}
    dependency_guards, visits = {}, 0
    def protect_source(sid):
        nonlocal visits
        if sid in source_guards:
            return
        state = trust.source_get(session, scope, sid)
        dependencies = set()
        trust.lineage(scope, sid, state['current_source_revision'], _head_dependencies=dependencies)
        visits += len(dependencies)
        if visits > MAX_LINEAGE_VISITS:
            fail('SPLIT_PLAN_LIMIT', 'Complete split protection exceeds its shared provenance budget.')
        for parent in sorted(dependencies):
            row = store.db.execute('''SELECT s.current_revision,h.revision AS attestation_revision
                FROM sources s LEFT JOIN source_attestation_heads h ON h.source_id=s.id AND h.scope_id=s.scope_id
                WHERE s.id=? AND s.scope_id=?''', (parent, scope)).fetchone()
            if row is None:
                fail('MAPPING_INTEGRITY', 'Protected provenance source is unavailable.')
            dependency_guards[parent] = dict(row)
        source_guards[sid] = digest(state)
    inheritance = EvidenceInheritance(store)
    for row in rows:
        key, version = row['id'], row['current_revision']
        body_json = store.db.execute('SELECT body_json FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',
                                     (scope, key, version)).fetchone()[0]
        plan = inheritance.plan(session, scope, assertion_id=key, from_revision=version)
        edge_count += len(plan['edges'])
        if edge_count > MAX_EDGES:
            fail('SPLIT_PLAN_LIMIT', 'Complete split protection exceeds its shared evidence budget.')
        for edge in plan['edges']:
            sid = edge['source_id']
            protect_source(sid)
        accepted = store.db.execute('SELECT accepted_revision,revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',
                                    (scope, key)).fetchone()
        assertions.append(dict(assertion_id=key, revision=version,
            body_fingerprint=digest(json.loads(body_json)), evidence_plan_digest=plan['plan_digest'],
            interpretation=AssertionInterpretation(store)._interpret_in_snapshot(scope,key,version),
            review=KnowledgeReview(store).get(session, scope, key, assertion_revision=version),
            acceptance=None if accepted is None else dict(accepted)))
    for ref in support_reviews:
        protect_source(ref['decision_source_id'])
    for ref in endpoint_reviews or []:
        protect_source(ref['source_id'])
    maps = store.db.execute('SELECT id,revision FROM trilium_sync_maps WHERE scope_id=? AND entity_id IN (SELECT value FROM json_each(?)) ORDER BY id LIMIT 129',
                            (scope, encoded)).fetchall()
    if maps and not preserve_notes:
        fail('SPLIT_REVIEW_REQUIRED', 'Mapped notes require explicit preservation and suspension.')
    from .entity_split_notes import capture_preserved_notes
    preserved = capture_preserved_notes(store,session,scope,set(entity_ids)) if preserve_notes else []
    result = dict(schema='seraph.entity-split-checkpoint/2', scope_id=scope,interpretation_checkpoint=interpretation_guard,
                  entities=entities, related_assertions=assertions, source_state_digests=source_guards,
                  provenance_head_guards=dependency_guards, lineage_visits=visits,
                  mapped_notes=preserved, edges_inspected=edge_count, compensation_authorized=False)
    result['fingerprint'] = digest(result)
    return result
