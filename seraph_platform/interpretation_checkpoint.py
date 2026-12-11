"""Bounded immutable interpretation inventory for compensation checkpoints.

Only metadata and digests leave this helper. This is not a writer waiver or
permission to restore a snapshot, edit anchors or approve historical knowledge.
"""
from .core import fail,digest,encode
from .assertion_interpretation import AssertionInterpretation
from .interpretation_retention import _objects,_native_schema


def capture(store,scope,assertion_ids):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Capture interpretation guards in an authorized managed snapshot.')
    if type(assertion_ids) is not list or len(assertion_ids)>1000 or any(not isinstance(v,str) or not v for v in assertion_ids) or len(set(assertion_ids))!=len(assertion_ids):
        fail('SPLIT_PLAN_LIMIT','Use a complete distinct bounded assertion inventory.')
    expected=_native_schema()
    if _objects(store.db)!=expected:fail('MAPPING_INTEGRITY','Interpretation protection requires the exact reviewed native schema.')
    selected=encode(sorted(assertion_ids))
    columns=('scope_id','assertion_id','field','stored_entity_id','retained_entity_id','body_fingerprint','basis_digest','principal_id','operation_id')
    sizes='+'.join('length(CAST('+name+' AS BLOB))' for name in columns)
    count,metadata_bytes=store.db.execute('''SELECT count(*),coalesce(sum(row_bytes),0) FROM
        (SELECT '''+sizes+''' AS row_bytes FROM assertion_interpretations WHERE scope_id=?
        AND assertion_id IN (SELECT value FROM json_each(?)) LIMIT 2001)''',(scope,selected)).fetchone()
    if count>2000 or metadata_bytes>8*1024*1024:
        fail('SPLIT_PLAN_LIMIT','Complete interpretation metadata exceeds its row/byte budget.')
    rows=store.db.execute('''SELECT i.*,length(CAST(r.body_json AS BLOB)) body_bytes,
        s.id stored_exists,t.id retained_exists,CASE WHEN p.workspace_id=c.workspace_id THEN 1 ELSE 0 END actor_valid
        FROM assertion_interpretations i LEFT JOIN assertion_revisions r ON r.scope_id=i.scope_id AND r.assertion_id=i.assertion_id AND r.revision=i.assertion_revision
        LEFT JOIN entities s ON s.scope_id=i.scope_id AND s.id=i.stored_entity_id
        LEFT JOIN entities t ON t.scope_id=i.scope_id AND t.id=i.retained_entity_id
        LEFT JOIN principals p ON p.id=i.principal_id LEFT JOIN scopes c ON c.id=i.scope_id
        WHERE i.scope_id=? AND i.assertion_id IN (SELECT value FROM json_each(?))
        ORDER BY i.assertion_id,i.assertion_revision,i.field LIMIT 2001''',(scope,selected)).fetchall()
    if len(rows)>2000:fail('SPLIT_PLAN_LIMIT','Complete interpretation protection exceeds its row budget.')
    versions={}
    for row in rows:
        if row['body_bytes'] is None or not row['stored_exists'] or not row['retained_exists'] or not row['actor_valid']:
            fail('MAPPING_INTEGRITY','Interpretation protection has an invalid parent, endpoint or actor.')
        versions[(row['assertion_id'],row['assertion_revision'])]=row['body_bytes']
    if sum(versions.values())>800000:fail('SPLIT_PLAN_LIMIT','Complete interpretation protection exceeds its shared body budget.')
    api=AssertionInterpretation(store);meanings={};anchors={}
    for row in rows:
        pair=(row['assertion_id'],row['assertion_revision'])
        if pair not in meanings:meanings[pair]=api._interpret_in_snapshot(scope,*pair)
        meaning=meanings[pair];endpoint=meaning['endpoints'].get(row['field'])
        if (not endpoint or not endpoint['pinned'] or endpoint['stored_entity_id']!=row['stored_entity_id']
                or endpoint['interpreted_entity_id']!=row['retained_entity_id'] or meaning['body_fingerprint']!=row['body_fingerprint']):
            fail('MAPPING_INTEGRITY','Interpretation protection differs from its immutable body or endpoint.')
        anchors.setdefault(pair,[]).append(digest({key:row[key] for key in ('scope_id','assertion_id','assertion_revision','field',
            'stored_entity_id','retained_entity_id','body_fingerprint','basis_digest','principal_id','operation_id')}))
    revisions=[dict(assertion_id=key,revision=version,body_fingerprint=meanings[(key,version)]['body_fingerprint'],
        meaning_digest=digest(meanings[(key,version)]),anchors_digest=digest(anchors[(key,version)])) for key,version in sorted(versions)]
    return dict(schema='seraph.interpretation-checkpoint/1',scope_id=scope,rows_checked=len(rows),revisions=revisions,
        inventory_digest=digest(revisions),policy_fingerprint=digest(expected),history_rewritten=False,authorization_granted=False)
