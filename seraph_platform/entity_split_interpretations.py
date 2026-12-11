"""Bounded current fixed-source obligations omitted by literal route inventory."""
from .core import fail,encode,digest
from .assertion_interpretation import AssertionInterpretation


def retained_source_obligations(store,session,scope,members):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('SPLIT_PREVIEW_CONTEXT','Inspect fixed-source obligations in a managed snapshot.')
    store._admin(session);store._authorize(session,scope,'read')
    keys=encode(sorted(members))
    rows=store.db.execute('''SELECT DISTINCT i.assertion_id,i.assertion_revision,length(CAST(r.body_json AS BLOB)) body_bytes
        FROM assertion_interpretations i JOIN assertions a ON a.id=i.assertion_id AND a.scope_id=i.scope_id
        AND a.current_revision=i.assertion_revision JOIN assertion_revisions r ON r.scope_id=i.scope_id
        AND r.assertion_id=i.assertion_id AND r.revision=i.assertion_revision
        WHERE i.scope_id=? AND i.retained_entity_id IN (SELECT value FROM json_each(?))
        AND i.stored_entity_id NOT IN (SELECT value FROM json_each(?))
        ORDER BY i.assertion_id LIMIT 1001''',(scope,keys,keys)).fetchall()
    if len(rows)>1000 or sum(r['body_bytes'] for r in rows)>800000:
        fail('SPLIT_PLAN_LIMIT','Complete fixed-source obligations exceed their row/body budget.')
    api=AssertionInterpretation(store);items=[];used=0
    for row in rows:
        record=store.get_assertion(session,scope,row['assertion_id'],row['assertion_revision'])
        if record.get('content_suppressed'):
            fail('SOURCE_USE_BLOCKED','Stopped fixed-source knowledge requires separate review.')
        meaning=api._interpret_in_snapshot(scope,row['assertion_id'],row['assertion_revision'])
        endpoints={f:v for f,v in meaning['endpoints'].items() if v['pinned'] and v['interpreted_entity_id'] in members and v['stored_entity_id'] not in members}
        if not endpoints:fail('MAPPING_INTEGRITY','Fixed-source inventory differs from native endpoint meaning.')
        item=dict(assertion_id=row['assertion_id'],assertion_revision=row['assertion_revision'],
            retained_endpoints=endpoints,before_meaning_digest=digest(meaning),action='explicit_fixed_endpoint_assignment_required')
        used+=len(encode(item).encode())
        items.append(item)
        if used>524288:
            fail('SPLIT_PLAN_LIMIT','Complete fixed-source metadata exceeds its shared budget.')
    return dict(schema='seraph.split-retained-source-obligations/1',complete=True,items=items,
        assignment_complete=not items,interpretations_rewritten=False,execution_authorized=False)
