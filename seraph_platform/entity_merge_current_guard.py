"""One exact current-head census shared by forward migration and compensation."""
from .core import fail,encode


def capture(store,scope,members):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('ENTITY_REDIRECT_CONTEXT','Capture current identity guards in a managed authorized snapshot.')
    keys=list(members)
    if len(keys)>1024 or any(not isinstance(key,str) or not key for key in keys):
        fail('MAPPING_INTEGRITY','Current identity guards require a complete bounded member inventory.')
    selected=encode(sorted(set(keys)))
    rows=store.db.execute('''SELECT a.id,a.current_revision FROM assertions a
        JOIN assertion_revisions r ON r.assertion_id=a.id AND r.revision=a.current_revision AND r.scope_id=a.scope_id
        WHERE a.scope_id=? AND (json_extract(r.body_json,'$.subject_id') IN (SELECT value FROM json_each(?))
            OR json_extract(r.body_json,'$.object_entity_id') IN (SELECT value FROM json_each(?))
            OR EXISTS(SELECT 1 FROM assertion_interpretations i WHERE i.scope_id=a.scope_id AND i.assertion_id=a.id
                AND i.retained_entity_id IN (SELECT value FROM json_each(?))))
        ORDER BY a.id LIMIT 1001''',(scope,selected,selected,selected)).fetchall()
    if len(rows)>1000:fail('MERGE_PREVIEW_LIMIT','Complete current identity guards exceed their assertion budget.')
    return [dict(assertion_id=row[0],revision=row[1]) for row in rows]
