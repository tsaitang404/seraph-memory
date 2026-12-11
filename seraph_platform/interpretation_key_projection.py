"""Complete, bounded retained revision keys for a proposed identity merge.

Old registered keys keep their existing owners. These additional keys are
revision witnesses, not instructions to move keys or rewrite retained IDs.
"""
from .core import fail,digest
from .assertion_interpretation import AssertionInterpretation


def retained_key_owners(store,scope,members,destination,limit):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Project retained keys in an authorized managed snapshot.')
    # Check every retained revision in this scope, including malformed parents:
    # an inner join or raw-endpoint-only query could silently omit a reservation.
    rows=store.db.execute('''SELECT i.assertion_id,i.assertion_revision,
        length(CAST(r.body_json AS BLOB)) body_bytes
        FROM (SELECT DISTINCT assertion_id,assertion_revision FROM assertion_interpretations WHERE scope_id=?) i
        LEFT JOIN assertion_revisions r ON r.scope_id=? AND r.assertion_id=i.assertion_id AND r.revision=i.assertion_revision
        ORDER BY i.assertion_id,i.assertion_revision LIMIT ?''',(scope,scope,limit+1)).fetchall()
    if len(rows)>limit or sum(r['body_bytes'] or 0 for r in rows)>800000:
        fail('MERGE_PREVIEW_LIMIT','Complete retained key inventory exceeds its shared revision/body budget.')
    if any(r['body_bytes'] is None for r in rows):
        fail('MAPPING_INTEGRITY','Retained identity has no original revision.')
    api=AssertionInterpretation(store);owners={};witnesses=[];cache={};affected=0
    for row in rows:
        aid,version=row['assertion_id'],row['assertion_revision']
        body=api._body(scope,aid,version)
        meaning=api._interpret_in_snapshot(scope,aid,version,resolution_cache=cache)
        endpoints=meaning['endpoints']
        anchors={r[0] for r in store.db.execute('''SELECT field FROM assertion_interpretations
            WHERE scope_id=? AND assertion_id=? AND assertion_revision=?''',(scope,aid,version))}
        if anchors!={field for field,value in endpoints.items() if value['pinned']}:
            fail('MAPPING_INTEGRITY','Retained key has an invalid endpoint inventory.')
        # Validate all rows before filtering. Fixed IDs are used literally,
        # including fixed IDs that themselves have become redirect aliases.
        projected=dict(body)
        for field,endpoint in endpoints.items():
            value=endpoint['interpreted_entity_id']
            projected[field]=destination if not endpoint['pinned'] and value in members else value
        _,key=store._body(scope,projected)
        if not any(body.get(field) in members or endpoint['interpreted_entity_id'] in members
                   for field,endpoint in endpoints.items()):continue
        affected+=1;owners.setdefault(key,set()).add(aid)
        witnesses.append(dict(assertion_id=aid,revision=version,body_fingerprint=meaning['body_fingerprint'],
            projected_key_fingerprint=digest(key),retained_fields=sorted(anchors)))
    return owners,dict(schema='seraph.retained-key-projection/1',complete=True,
        checked_revisions=len(rows),affected_revisions=affected,projected_keys=len(owners),
        fingerprint=digest(witnesses),retained_ids_resolved_again=False,
        registered_keys_moved=False,writer_ready=False)
